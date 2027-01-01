#!/usr/bin/env python3
"""Tally which outside reviewer was most useful, one line per question.

The latency history says how long a model took and what it cost. It cannot say whether
the reply was any good, so nothing in it can settle which reviewer to keep. This does.

Every value is a model slug, a number, or one of a few fixed words. Nothing asks for the
question or the replies, and there is no free-text field on purpose.

The log is append-only. `add` writes a question's first verdict and `revise` writes only
what changed, so revisions made at the same moment in two sessions both survive. Each
revision names the reviewers it covers, and is ignored if another one joined meanwhile.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from request_pov import DEFAULT_MODELS, MODEL_PREFIX_LINEAGES, history_path

TRIAL_FILENAME = "trial.jsonl"
REVIEW_AT = 50
TYPES = ("engineering", "ux", "product", "tooling")
COUNTS = ("unique", "false")
VERDICT_FIELDS = ("type", "scores", "better", "changed")
CALLERS = (*sorted(DEFAULT_MODELS), "unknown")
NONE = "none"
KEEP = "-"
ENTRY_ID = re.compile(r"[0-9a-f]{8}")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
SLUG = re.compile(r"(~?[a-z0-9-]+)/[a-z0-9][a-z0-9._:-]{0,60}")


class TrialError(Exception):
    """A problem to report in one line, without a traceback."""


def trial_path() -> Path:
    return history_path().with_name(TRIAL_FILENAME)


def is_slug(value: Any) -> bool:
    match = SLUG.fullmatch(value) if isinstance(value, str) else None
    return match is not None and match[1] in MODEL_PREFIX_LINEAGES


def model_slug(value: str) -> str:
    slug = value.strip().lower()
    if not is_slug(slug):
        raise argparse.ArgumentTypeError(
            "use the resolved model, such as google/gemini-4-carbon"
        )
    return slug


def small_count(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,2}", value):
        raise argparse.ArgumentTypeError("use a whole number from 0 to 99")
    return int(value)


def model_or_none(value: str) -> str:
    return NONE if value.strip().lower() == NONE else model_slug(value)


class Reviewer(argparse.Action):
    """Read `--reviewer MODEL UNIQUE FALSE`, checking each of the three values."""

    def __call__(self, parser: Any, namespace: Any, values: Any, option_string: Any = None) -> None:
        try:
            counts = [None if value == KEEP else small_count(value) for value in values[1:]]
            row = (model_slug(values[0]), *counts)
        except argparse.ArgumentTypeError as exc:
            raise argparse.ArgumentError(self, str(exc)) from None
        setattr(namespace, self.dest, [*(getattr(namespace, self.dest) or []), row])


def is_count(value: Any) -> bool:
    return type(value) is int and 0 <= value <= 99


def are_scores(value: Any, asked: Iterable[str]) -> bool:
    """Scores map each model to [points only it raised, claims found false].

    For a model already asked, None leaves that count as it was.
    """
    return isinstance(value, dict) and all(
        is_slug(model)
        and isinstance(pair, list)
        and len(pair) == 2
        and all(is_count(count) or (count is None and model in asked) for count in pair)
        for model, pair in value.items()
    )


def are_models(value: Any, known: Iterable[str]) -> bool:
    """A list of distinct models that were asked. An empty list means none of them."""
    return (
        isinstance(value, list)
        and all(isinstance(model, str) and model in known for model in value)
        and len(set(value)) == len(value)
    )


def apply_line(questions: dict[str, dict[str, Any]], line: Any) -> bool:
    """Fold one log line into the questions. Return False when it is not usable."""
    if not isinstance(line, dict) or line.get("by") not in ("agent", "user"):
        return False
    key, stamp = line.get("id"), line.get("ts")
    if not (isinstance(key, str) and ENTRY_ID.fullmatch(key)):
        return False
    if not (isinstance(stamp, str) and TIMESTAMP.fullmatch(stamp)):
        return False
    first = "caller" in line
    question = questions.get(key)
    if first == (question is not None):
        return False  # A repeated first verdict, or a revision of nothing.
    changes = {name: line[name] for name in VERDICT_FIELDS if name in line}
    extra = {"caller"} if first else {"lineup"}
    if not changes or set(line) != {"id", "ts", "by", *changes, *extra}:
        return False
    if first and (set(changes) != set(VERDICT_FIELDS) or line["caller"] not in CALLERS):
        return False
    scores = changes.get("scores", {})
    asked = {} if first else question["scores"]
    if not are_scores(scores, asked):
        return False
    known = {*asked, *scores}  # A revision may add a reviewer who was asked later.
    if (
        len(known) < 2
        or changes.get("type", TYPES[0]) not in TYPES
        or not are_models(changes.get("better", []), known)
        or not are_models(changes.get("changed", []), known)
        or (known != {*asked} and not {"better", "changed"} <= set(changes))
        or (not first and line["lineup"] != sorted(known))
    ):
        return False
    if first:
        questions[key] = {**line, "settled": set(), "agent_better": line["better"]}
        return True
    if known != {*asked}:
        kept = still_settled(question, known)
        question["reopened"] = question.get("reopened", set()) | (question["settled"] - kept)
        question["settled"] = kept
        question["agent_better"] = None  # Nobody has judged this line-up yet.
    for part, value in parts_of(changes).items():
        if line["by"] == "user":
            question["settled"].add(part)
        elif part in question["settled"]:
            continue  # The user settled this one, whichever line landed last.
        elif part == "better":
            question["agent_better"] = value
        model, _space, count = part.partition(" ")
        if count:
            question["scores"].setdefault(model, [0, 0])[COUNTS.index(count)] = value
        else:
            question[part] = value
    return True


def still_settled(question: dict[str, Any], scores: Iterable[str]) -> set[str]:
    """A new reviewer reopens everything that was judged by comparing the earlier ones."""
    if {*scores} <= {*question["scores"]}:
        return question["settled"]
    return {part for part in question["settled"] if part == "type" or part.endswith(" false")}


def parts_of(changes: dict[str, Any]) -> dict[str, Any]:
    """Split a verdict into the parts that settle separately, such as `openai/x false`."""
    parts = {name: value for name, value in changes.items() if name != "scores"}
    for model, pair in changes.get("scores", {}).items():
        parts.update({f"{model} {n}": value for n, value in zip(COUNTS, pair) if value is not None})
    return parts


def load() -> tuple[dict[str, dict[str, Any]], int]:
    """Return each question's current verdict, and how many lines were unusable."""
    path = trial_path()
    questions: dict[str, dict[str, Any]] = {}
    skipped = 0
    if not path.exists():
        return questions, skipped
    for text in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not text.strip():
            continue
        try:
            line = json.loads(text)
        except (ValueError, RecursionError):
            line = None
        skipped += not apply_line(questions, line)
    return questions, skipped


def append(record: dict[str, Any], *, create: bool) -> None:
    """Append one line. A single O_APPEND write keeps concurrent sessions from mixing.

    The newline goes first so that a line cut short by a crash cannot swallow this one.
    """
    path = trial_path()
    flags = os.O_WRONLY | os.O_APPEND
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        flags |= os.O_CREAT
    line = ("\n" + json.dumps(record, sort_keys=True)).encode("utf-8")
    handle = os.open(path, flags, 0o600)
    try:
        if hasattr(os, "fchmod"):  # The mode above applies only to a new file.
            os.fchmod(handle, 0o600)
        complete = os.write(handle, line) == len(line)
    finally:
        os.close(handle)
    if not complete:
        raise TrialError("the entry was cut short, so it was not saved; is the disk full?")


def save(record: dict[str, Any], *, create: bool) -> dict[str, dict[str, Any]]:
    """Append one line, then read the log back. Another session may archive it in between."""
    try:
        append(record, create=create)
        questions = load()[0]
    except FileNotFoundError:
        questions = {}
    if record["id"] not in questions:
        raise TrialError("the log was archived at the same moment; this may not have been saved")
    return questions


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def progress_line(count: int) -> str:
    if count >= REVIEW_AT:
        return (
            f"Trial review due: {count} questions logged (target {REVIEW_AT}). "
            "Run the `summary` command and decide which reviewers to keep."
        )
    return f"Trial: {count} of {REVIEW_AT} questions logged."


def verdict(args: argparse.Namespace, asked: Iterable[str] = ()) -> dict[str, Any]:
    """Collect the verdict options given, checked against the models that were asked."""
    found: dict[str, Any] = {}
    if args.type is not None:
        found["type"] = args.type
    if args.reviewer:
        found["scores"] = {model: [unique, false] for model, unique, false in args.reviewer}
        if len(found["scores"]) < len(args.reviewer):
            raise TrialError("the same model is listed twice")
        if not are_scores(found["scores"], asked):
            raise TrialError(f"'{KEEP}' keeps a count already logged; a new reviewer needs both")
    for name in ("better", "changed"):
        models = getattr(args, name)
        if models is not None:
            found[name] = [model for model in dict.fromkeys(models) if model != NONE]
            if found[name] and NONE in models:
                raise TrialError(f"'{NONE}' cannot be combined with a model in --{name}")
    named = {*found.get("better", []), *found.get("changed", [])}
    unknown = named - {*asked, *found.get("scores", {})}
    if unknown:
        raise TrialError(f"not asked on this question: {', '.join(sorted(unknown))}")
    if {*found.get("scores", {})} - {*asked} and not {"better", "changed"} <= {*found}:
        raise TrialError("a new reviewer needs a new verdict; give --better and --changed too")
    return found


def command_add(args: argparse.Namespace) -> None:
    found = verdict(args)
    if len(found["scores"]) < 2:
        raise TrialError("give --reviewer at least twice; one reviewer leaves nothing to compare")
    entry_id = secrets.token_hex(4)
    first = {"id": entry_id, "ts": now(), "by": "agent", "caller": args.caller}
    questions = save({**first, **found}, create=True)
    print(f"Logged {entry_id}.")
    print(progress_line(len(questions)))


def command_revise(args: argparse.Namespace) -> None:
    current = load()[0].get(args.id)
    if current is None:
        raise TrialError(f"no logged question has the id {args.id}")
    found = verdict(args, current["scores"])
    if not parts_of(found):
        raise TrialError("nothing to revise; pass at least one verdict option")
    settled = sorted(still_settled(current, found.get("scores", {})) & set(parts_of(found)))
    if settled and not args.by_user:
        raise TrialError(
            f"the user already settled {', '.join(settled)}; only --by-user can change that"
        )
    lineup = sorted({*current["scores"], *found.get("scores", {})})
    author = "user" if args.by_user else "agent"
    line = {"id": args.id, "ts": now(), "by": author, "lineup": lineup, **found}
    revised = save(line, create=False)[args.id]
    if sorted(revised["scores"]) != lineup:
        raise TrialError(
            "another session added a reviewer at the same moment, so this may not have been "
            f"saved; the reviewers are now {', '.join(sorted(revised['scores']))}"
        )
    print(f"Revised {args.id}. Most useful: {' and '.join(revised['better']) or NONE}.")
    for model, (unique, false) in sorted(revised["scores"].items()):
        print(f"  {model}: points only it raised {unique}, false claims {false}")
    if lineup != sorted(current["scores"]):
        # Read from the log, so that a ruling made since the first read is not missed.
        again = sorted(revised["reopened"] - revised["settled"])
        if again:
            print(f"The user settled {', '.join(again)} without the new reviewer; ask them again.")


def tally(records: list[dict[str, Any]], model: str) -> str:
    alone = sum(record["better"] == [model] for record in records)
    tied = sum(model in record["better"] for record in records) - alone
    unique = sum(record["scores"][model][0] for record in records)
    false = sum(record["scores"][model][1] for record in records)
    changed = sum(model in record["changed"] for record in records)
    return (
        f"    {model}: most useful {alone}, tied for it {tied}, points only it raised {unique}, "
        f"false claims {false}, changed the advice {changed}"
    )


def command_summary(_args: argparse.Namespace) -> None:
    questions, skipped = load()
    print(progress_line(len(questions)))
    if skipped:
        print(f"Skipped {skipped} unreadable line(s).")
    lineups: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for record in questions.values():
        lineups[tuple(sorted(record["scores"]))].append(record)
    # Compare only within a lineup. A model that faced weaker partners would otherwise
    # look better than one that faced stronger partners.
    for models, records in sorted(lineups.items(), key=lambda item: -len(item[1])):
        ruled = [record for record in records if "better" in record["settled"]]
        differed = sum(
            record["agent_better"] is not None
            and set(record["better"]) != set(record["agent_better"])
            for record in ruled
        )
        print(
            f"\n{' vs '.join(models)}: {len(records)} question(s), "
            f"{len(ruled)} ruled by the user, {differed} of those against the agent"
        )
        groups = [("all", records)]
        groups += [(kind, [r for r in records if r["type"] == kind]) for kind in TYPES]
        for name, group in groups:
            if group:
                print(f"  {name} ({len(group)}): none useful {sum(not r['better'] for r in group)}")
                for model in models:
                    print(tally(group, model))


def command_archive(_args: argparse.Namespace) -> None:
    path = trial_path()
    if not path.exists():
        raise TrialError("there is no trial log to archive")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    # The random part keeps two archives in the same second from replacing each other.
    target = path.with_name(f"trial-{stamp}-{secrets.token_hex(4)}.jsonl")
    path.rename(target)
    print(f"Archived to {target.name}. The next question starts a new count.")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def verdict_options(command: argparse.ArgumentParser, *, required: bool) -> None:
        command.add_argument("--type", choices=TYPES, required=required)
        command.add_argument(
            "--reviewer", nargs=3, action=Reviewer, required=required,
            metavar=("MODEL", "UNIQUE", "FALSE"),
            help=(
                "resolved model, valid points only it raised, and claims found false; repeat for "
                f"each reviewer. When revising, '{KEEP}' keeps a count"
            ),
        )
        command.add_argument(
            "--better", nargs="+", action="extend", type=model_or_none, required=required,
            metavar="MODEL",
            help=f"the most useful model, several if tied, or '{NONE}'",
        )
        command.add_argument(
            "--changed", nargs="+", action="extend", type=model_or_none, required=required,
            metavar="MODEL",
            help=f"each model whose reply changed the recommendation, or '{NONE}'",
        )

    add = commands.add_parser("add", help="log one question that several reviewers answered")
    add.add_argument("--caller", choices=CALLERS, required=True)
    verdict_options(add, required=True)
    add.set_defaults(run=command_add)

    revise = commands.add_parser("revise", help="correct a logged verdict")
    revise.add_argument("id")
    revise.add_argument("--by-user", action="store_true", help="the user made this call")
    verdict_options(revise, required=False)
    revise.set_defaults(run=command_revise)

    summary = commands.add_parser("summary", help="compare the reviewers so far")
    summary.set_defaults(run=command_summary)
    archive = commands.add_parser("archive", help="set this log aside and start a new count")
    archive.set_defaults(run=command_archive)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        args.run(args)
    except TrialError as exc:
        print(f"pov-trial: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"pov-trial: could not use the trial log ({exc.strerror})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
