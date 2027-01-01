#!/usr/bin/env python3
"""Tally which of two outside reviewers was more useful, one line per question.

The latency history says how long a model took and what it cost. It cannot say whether
the reply was any good, so nothing in it can settle which reviewer to keep. This does.

Every field is a model slug, a number, or one of a few fixed words. Nothing asks for the
question or the replies, and there is no free-text field on purpose.

The log is append-only. `add` writes a question's first verdict and `revise` writes only
what changed, so revisions made at the same moment in two sessions both survive.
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
from typing import Any

from request_pov import DEFAULT_MODELS, MODEL_PREFIX_LINEAGES, history_path

TRIAL_FILENAME = "trial.jsonl"
REVIEW_AT = 50
TYPES = ("engineering", "ux", "product", "tooling")
BETTER = ("a", "b", "tie", "neither")
CHANGED = ("a", "b", "both", "neither")
CALLERS = (*sorted(DEFAULT_MODELS), "unknown")
COUNTS = ("unique_a", "unique_b", "false_a", "false_b")
VERDICT_FIELDS = ("type", "better", *COUNTS, "changed")
ADD_FIELDS = {"id", "ts", "by", "caller", "a", "b", *VERDICT_FIELDS}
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


def is_verdict(name: str, value: Any) -> bool:
    if name in COUNTS:
        return type(value) is int and 0 <= value <= 99
    allowed = {"type": TYPES, "better": BETTER, "changed": CHANGED}.get(name, ())
    return value in allowed


def apply_line(questions: dict[str, dict[str, Any]], line: Any) -> bool:
    """Fold one log line into the questions. Return False when it is not usable."""
    if not isinstance(line, dict) or line.get("by") not in ("agent", "user"):
        return False
    key = line.get("id")
    if not isinstance(key, str):
        return False
    changes = {name: value for name, value in line.items() if name in VERDICT_FIELDS}
    if not changes or not all(is_verdict(name, value) for name, value in changes.items()):
        return False
    if "a" in line or "b" in line:
        usable = (
            set(line) == ADD_FIELDS
            and key not in questions
            and line["caller"] in CALLERS
            and is_slug(line["a"])
            and is_slug(line["b"])
            and line["a"] != line["b"]
        )
        if usable:
            questions[key] = {**line, "ruled": set(), "agent_better": line["better"]}
        return usable
    question = questions.get(key)
    if question is None or set(line) != {"id", "ts", "by", *changes}:
        return False
    for name, value in changes.items():
        if line["by"] == "user":
            question["ruled"].add(name)
        elif name in question["ruled"]:
            continue  # The user settled this one, whichever line landed last.
        elif name == "better":
            question["agent_better"] = value
        question[name] = value
    return True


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


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def progress_line(count: int) -> str:
    if count >= REVIEW_AT:
        return (
            f"Trial review due: {count} questions logged (target {REVIEW_AT}). "
            "Run the `summary` command and decide which reviewers to keep."
        )
    return f"Trial: {count} of {REVIEW_AT} questions logged."


def command_add(args: argparse.Namespace) -> None:
    if args.a == args.b:
        raise TrialError("--a and --b are the same model; there is nothing to compare")
    record = {
        "id": secrets.token_hex(4),
        "ts": now(),
        "by": "agent",
        "caller": args.caller,
        "a": args.a,
        "b": args.b,
        **{name: getattr(args, name) for name in VERDICT_FIELDS},
    }
    append(record, create=True)
    print(f"Logged {record['id']}.")
    print(progress_line(len(load()[0])))


def command_revise(args: argparse.Namespace) -> None:
    current = load()[0].get(args.id)
    if current is None:
        raise TrialError(f"no logged question has the id {args.id}")
    changes = {
        name: getattr(args, name)
        for name in VERDICT_FIELDS
        if getattr(args, name) is not None
    }
    if not changes:
        raise TrialError("nothing to revise; pass at least one verdict option")
    settled = sorted(current["ruled"] & set(changes))
    if settled and not args.by_user:
        raise TrialError(
            f"the user already settled {', '.join(settled)}; only --by-user can change that"
        )
    author = "user" if args.by_user else "agent"
    # Another session may archive the log between the read above and this write.
    try:
        append({"id": args.id, "ts": now(), "by": author, **changes}, create=False)
        revised = load()[0].get(args.id)
    except FileNotFoundError:
        revised = None
    if revised is None:
        raise TrialError("the log was archived at the same moment; this may not have been saved")
    better = revised["better"]
    print(f"Revised {args.id}. Better reviewer: {revised.get(better, better)}.")


def tally(records: list[dict[str, Any]], model: str) -> str:
    better = extra = false = changed = 0
    for record in records:
        side = "a" if record["a"] == model else "b"
        better += record["better"] == side
        extra += record[f"unique_{side}"]
        false += record[f"false_{side}"]
        changed += record["changed"] in (side, "both")
    return (
        f"    {model}: better {better}, points only it raised {extra}, "
        f"false claims {false}, changed the advice {changed}"
    )


def command_summary(_args: argparse.Namespace) -> None:
    questions, skipped = load()
    print(progress_line(len(questions)))
    if skipped:
        print(f"Skipped {skipped} unreadable line(s).")
    pairs: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in questions.values():
        first, second = sorted((record["a"], record["b"]))
        pairs[first, second].append(record)
    # Compare only within a pair. A model that faced a weaker partner would otherwise
    # look better than one that faced a stronger partner.
    for pair, records in sorted(pairs.items(), key=lambda item: -len(item[1])):
        ruled = [record for record in records if "better" in record["ruled"]]
        differed = sum(record["better"] != record["agent_better"] for record in ruled)
        print(
            f"\n{pair[0]} vs {pair[1]}: {len(records)} question(s), "
            f"{len(ruled)} ruled by the user, {differed} of those against the agent"
        )
        groups = [("all", records)]
        groups += [(kind, [r for r in records if r["type"] == kind]) for kind in TYPES]
        for name, group in groups:
            if not group:
                continue
            ties = sum(record["better"] == "tie" for record in group)
            neither = sum(record["better"] == "neither" for record in group)
            print(f"  {name} ({len(group)}): tie {ties}, neither {neither}")
            for model in pair:
                print(tally(group, model))


def command_archive(_args: argparse.Namespace) -> None:
    path = trial_path()
    if not path.exists():
        raise TrialError("there is no trial log to archive")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"trial-{stamp}.jsonl")
    if target.exists():
        raise TrialError(f"{target.name} already exists; try again in a second")
    path.rename(target)
    print(f"Archived to {target.name}. The next question starts a new count.")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def verdict_options(command: argparse.ArgumentParser, *, required: bool) -> None:
        command.add_argument("--type", choices=TYPES, required=required)
        command.add_argument("--better", choices=BETTER, required=required)
        command.add_argument("--changed", choices=CHANGED, required=required)
        for name in COUNTS:
            command.add_argument(
                f"--{name.replace('_', '-')}", type=small_count, required=required
            )

    add = commands.add_parser("add", help="log one question that two reviewers answered")
    add.add_argument("--caller", choices=CALLERS, required=True)
    add.add_argument("--a", type=model_slug, required=True, help="resolved model of one reviewer")
    add.add_argument("--b", type=model_slug, required=True, help="resolved model of the other")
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
