#!/usr/bin/env python3
"""Tests for the reviewer trial log. Nothing here touches the real user config."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pov_trial  # noqa: E402

GEMINI = "google/gemini-4-carbon"
ASTRA = "openai/gpt-6.3-astra"
OPUS = "anthropic/claude-opus-5.6"
GROK = "x-ai/grok-4.6"


class TrialTests(unittest.TestCase):
    def setUp(self) -> None:
        config_home = tempfile.TemporaryDirectory()
        self.addCleanup(config_home.cleanup)
        self.folder = Path(config_home.name) / "request-pov"
        self.path = self.folder / "trial.jsonl"
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": config_home.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_trial(self, *argv: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                status = pov_trial.main(list(argv))
            except SystemExit as exc:
                status = int(exc.code or 0)
        return status, stdout.getvalue(), stderr.getvalue()

    def add(self, *reviewers: tuple[str, str, str], **options: str) -> tuple[int, str, str]:
        """Log a question. By default Gemini beat Astra; `better="a b"` passes two models."""
        reviewers = reviewers or ((GEMINI, "2", "0"), (ASTRA, "1", "1"))
        given = {"type": "engineering", "caller": "anthropic", "better": GEMINI, "changed": GEMINI}
        given.update(options)
        argv = [x for row in reviewers for x in ("--reviewer", *row)]
        for name, value in given.items():
            argv += [f"--{name}", *value.split()]
        return self.run_trial("add", *argv)

    def add_id(self, *reviewers: tuple[str, str, str], **options: str) -> str:
        status, stdout, stderr = self.add(*reviewers, **options)
        self.assertEqual(0, status, stderr)
        return stdout.split()[1].rstrip(".")

    def lines(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.path.read_text().splitlines() if line]

    def append_raw(self, text: str) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(text)

    def first_read_returns(self, stale: object) -> object:
        """Act like a session that read the log before another session wrote to it."""
        real_load, answers = pov_trial.load, [stale]
        return mock.patch.object(
            pov_trial, "load", side_effect=lambda: answers.pop() if answers else real_load()
        )

    def question(self, entry_id: str) -> dict[str, object]:
        return pov_trial.load()[0][entry_id]

    def test_add_logs_only_fixed_fields_in_an_owner_only_file(self) -> None:
        self.add_id()
        entry = self.lines()[0]
        self.assertEqual(
            {"id", "ts", "by", "caller", "type", "scores", "better", "changed"}, set(entry)
        )
        self.assertEqual({GEMINI: [2, 0], ASTRA: [1, 1]}, entry["scores"])
        self.assertEqual("agent", entry["by"])
        self.assertEqual(0o600, self.path.stat().st_mode & 0o777)

    def test_free_text_is_rejected_everywhere(self) -> None:
        for field in ("type", "caller", "better", "changed"):
            with self.subTest(field=field):
                self.assertEqual(2, self.add(**{field: "the client asked about refunds"})[0])
        other = (ASTRA, "1", "1")
        for row in (
            ("the client asked", "0", "0"), ("some-client/asked-about-refunds", "0", "0"),
            (f"{GEMINI} the client asked", "0", "0"), (GEMINI, "0", "-"),
            (GEMINI, "two", "0"), (GEMINI, "0", "-1"), (GEMINI, "100", "0"),
        ):
            with self.subTest(row=row):
                status, _stdout, stderr = self.add(row, other, better=ASTRA, changed="none")
                self.assertEqual(2, status)
                self.assertNotIn("Traceback", stderr)
        self.assertFalse(self.path.exists())

    def test_a_requested_alias_is_accepted_when_no_model_was_returned(self) -> None:
        alias = "~anthropic/claude-opus-latest"
        self.add_id((GEMINI, "0", "0"), (alias, "1", "0"), better=alias, caller="openai")
        self.assertIn(alias, self.lines()[0]["scores"])

    def test_at_least_two_different_models_are_needed(self) -> None:
        self.assertIn("at least twice", self.add((GEMINI, "1", "0"))[2])
        self.assertIn("listed twice", self.add((GEMINI, "1", "0"), (GEMINI, "2", "0"))[2])
        self.assertFalse(self.path.exists())

    def test_a_verdict_can_only_name_models_that_were_asked(self) -> None:
        self.assertIn(f"not asked on this question: {OPUS}", self.add(better=OPUS)[2])
        self.assertIn(f"not asked on this question: {OPUS}", self.add(changed=OPUS)[2])
        self.assertIn("cannot be combined", self.add(better=f"none {GEMINI}")[2])
        self.assertFalse(self.path.exists())
        entry_id = self.add_id()
        for option in (["--better", OPUS], ["--changed", OPUS], ["--reviewer", OPUS, "1", "-"]):
            with self.subTest(option=option):
                self.assertEqual(2, self.run_trial("revise", entry_id, *option)[0])
        self.assertEqual(1, len(self.lines()))

    def test_a_tie_can_be_given_either_way_and_repeats_count_once(self) -> None:
        for extra in (["--better", GEMINI, ASTRA], ["--better", GEMINI, "--better", ASTRA],
                      ["--better", GEMINI, ASTRA, GEMINI]):
            with self.subTest(extra=extra):
                entry_id = self.add_id()
                self.assertEqual(0, self.run_trial("revise", entry_id, *extra)[0])
                self.assertEqual([GEMINI, ASTRA], self.question(entry_id)["better"])
        self.run_trial("revise", entry_id, "--changed", ASTRA, "--changed", GEMINI)
        self.assertEqual([ASTRA, GEMINI], self.question(entry_id)["changed"])

    def test_every_verdict_option_is_required_for_a_new_entry(self) -> None:
        full = ["--type", "ux", "--caller", "openai", "--reviewer", GEMINI, "0", "0",
                "--reviewer", OPUS, "0", "0", "--better", "none", "--changed", "none"]
        for start, size in ((0, 2), (2, 2), (4, 8), (12, 2), (14, 2)):
            with self.subTest(missing=full[start]):
                self.assertEqual(2, self.run_trial("add", *full[:start], *full[start + size:])[0])
        self.assertFalse(self.path.exists())

    def test_a_reviewer_added_later_joins_the_same_question(self) -> None:
        entry_id = self.add_id()
        status, stdout, stderr = self.run_trial(
            "revise", entry_id, "--reviewer", GROK, "3", "0", "--reviewer", GEMINI, "1", "-",
            "--better", GROK, "--changed", "none",
        )
        self.assertEqual(0, status, stderr)
        self.assertIn(f"{GROK}: points only it raised 3, false claims 0", stdout)
        self.assertNotIn("ask them again", stdout)
        self.assertEqual(
            {GEMINI: [1, 0], ASTRA: [1, 1], GROK: [3, 0]}, self.question(entry_id)["scores"]
        )
        summary = self.run_trial("summary")[1]
        self.assertIn("Trial: 1 of 50 questions", summary)
        self.assertIn(f"{GEMINI} vs {ASTRA} vs {GROK}: 1 question(s)", summary)

    def test_a_reviewer_cannot_join_without_a_new_verdict(self) -> None:
        entry_id = self.add_id()
        joins = ("revise", entry_id, "--reviewer", GROK, "3", "0")
        for extra in ((), ("--better", GROK), ("--changed", GROK)):
            with self.subTest(extra=extra):
                status, _stdout, stderr = self.run_trial(*joins, *extra)
                self.assertEqual(2, status)
                self.assertIn("a new reviewer needs a new verdict", stderr)
        self.assertEqual(1, len(self.lines()))

    def test_a_reviewer_who_joins_reopens_what_the_user_settled_by_comparing(self) -> None:
        entry_id = self.add_id()
        self.run_trial("revise", entry_id, "--by-user", "--better", ASTRA, "--changed", ASTRA,
                       "--type", "ux", "--reviewer", GEMINI, "2", "4")
        joins = ("revise", entry_id, "--reviewer", GROK, "3", "0", "--better", GROK,
                 "--changed", GROK)
        for extra, kept in (
            (("--type", "tooling"), "type"), (("--reviewer", GEMINI, "-", "0"), f"{GEMINI} false"),
        ):
            status, _stdout, stderr = self.run_trial(*joins, *extra)
            self.assertEqual(2, status)
            self.assertIn(f"already settled {kept};", stderr)
        status, stdout, stderr = self.run_trial(*joins, "--reviewer", GEMINI, "1", "-")
        self.assertEqual(0, status, stderr)
        self.assertIn(f"settled better, changed, {GEMINI} unique without the new", stdout)
        question = self.question(entry_id)
        self.assertEqual(
            ("ux", [GROK], [GROK], [1, 4]),
            (question["type"], question["better"], question["changed"], question["scores"][GEMINI]),
        )
        self.assertIn("1 question(s), 0 ruled by the user", self.run_trial("summary")[1])
        self.run_trial("revise", entry_id, "--by-user", "--better", ASTRA)
        self.assertIn(
            "1 question(s), 1 ruled by the user, 1 of those against the agent",
            self.run_trial("summary")[1],
        )

    def test_a_ruling_made_while_a_reviewer_joins_is_not_lost_silently(self) -> None:
        entry_id = self.add_id()
        before = pov_trial.load()
        self.run_trial("revise", entry_id, "--by-user", "--better", ASTRA)
        with self.first_read_returns(before):
            stdout = self.run_trial("revise", entry_id, "--reviewer", GROK, "3", "0", "--better",
                                    GROK, "--changed", "none")[1]
        self.assertIn("The user settled better without the new reviewer; ask them again", stdout)
        # The reminder is not repeated on other revisions, but lasts if one more reviewer joins.
        self.assertNotIn("ask them", self.run_trial("revise", entry_id, "--better", GEMINI)[1])
        stdout = self.run_trial("revise", entry_id, "--reviewer", OPUS, "1", "0", "--better",
                                OPUS, "--changed", "none")[1]
        self.assertIn("The user settled better without the new reviewer; ask them again", stdout)

    def test_a_revision_that_missed_a_new_reviewer_changes_nothing(self) -> None:
        for late in (
            ("--by-user", "--better", ASTRA), ("--better", ASTRA), ("--reviewer", GEMINI, "9", "-"),
            ("--reviewer", OPUS, "1", "0", "--better", OPUS, "--changed", OPUS),
        ):
            with self.subTest(late=late):
                entry_id = self.add_id()
                before = pov_trial.load()
                self.run_trial("revise", entry_id, "--reviewer", GROK, "3", "0", "--better", GROK,
                               "--changed", "none")
                joined = self.question(entry_id)
                with self.first_read_returns(before):
                    status, stdout, stderr = self.run_trial("revise", entry_id, *late)
                self.assertEqual((2, ""), (status, stdout))
                self.assertIn("another session added a reviewer", stderr)
                self.assertEqual(joined, self.question(entry_id))

    def test_the_user_can_rule_before_the_agent_judges_a_new_reviewer(self) -> None:
        entry_id = self.add_id()
        self.run_trial("revise", entry_id, "--by-user", "--better", ASTRA)
        status, stdout, stderr = self.run_trial(
            "revise", entry_id, "--by-user", "--reviewer", GROK, "3", "0", "--better", GROK,
            "--changed", "none",
        )
        self.assertEqual(0, status, stderr)
        self.assertNotIn("ask them again", stdout)
        self.assertIn(
            "1 question(s), 1 ruled by the user, 0 of those against the agent",
            self.run_trial("summary")[1],
        )

    def test_three_reviewers_are_scored_together(self) -> None:
        rows = ((GEMINI, "2", "0"), (ASTRA, "1", "1"), (GROK, "0", "3"))
        self.add_id(*rows, better=f"{GEMINI} {ASTRA}", changed=ASTRA)
        self.add_id(*rows, better=GROK, changed=f"{GROK} {GEMINI}")
        self.add_id(*rows, better="none", changed="none")
        self.add_id()
        _status, stdout, _stderr = self.run_trial("summary")
        three = stdout[stdout.index(f"{GEMINI} vs {ASTRA} vs {GROK}: 3"):].split("  engineering")[0]
        self.assertIn("all (3): none useful 1", three)
        for line in (
            f"{GEMINI}: most useful 0, tied for it 1, points only it raised 6, false claims 0, "
            "changed the advice 1",
            f"{ASTRA}: most useful 0, tied for it 1, points only it raised 3, false claims 3, "
            "changed the advice 1",
            f"{GROK}: most useful 1, tied for it 0, points only it raised 0, false claims 9, "
            "changed the advice 1",
        ):
            self.assertIn(line, three)
        self.assertIn(f"{GEMINI} vs {ASTRA}: 1 question(s)", stdout, "pairs stay separate")
        self.assertIn("Trial: 4 of 50", stdout, "every question counts once")

    def test_reminder_starts_at_the_target_and_stays(self) -> None:
        with mock.patch.object(pov_trial, "REVIEW_AT", 3):
            outputs = [self.add()[1] for _ in range(4)]
        self.assertIn("Trial: 2 of 3", outputs[1])
        self.assertNotIn("review due", outputs[1])
        self.assertIn("review due: 3 questions", outputs[2])
        self.assertIn("review due: 4 questions", outputs[3])

    def test_revision_replaces_the_verdict_without_adding_a_question(self) -> None:
        entry_id = self.add_id()
        status, _stdout, stderr = self.run_trial("revise", entry_id, "--reviewer", GEMINI, "-", "3")
        self.assertEqual(0, status, stderr)
        self.assertEqual(1, len(pov_trial.load()[0]))
        self.assertEqual({GEMINI: [2, 3], ASTRA: [1, 1]}, self.question(entry_id)["scores"])
        self.assertEqual([GEMINI], self.question(entry_id)["better"])
        self.assertEqual(2, len(self.lines()), "the earlier verdict stays on record")

    def test_the_users_verdict_wins_over_later_agent_revisions(self) -> None:
        entry_id = self.add_id()
        self.assertEqual(0, self.run_trial("revise", entry_id, "--by-user", "--better", ASTRA)[0])
        status, _stdout, stderr = self.run_trial("revise", entry_id, "--better", GEMINI)
        self.assertEqual(2, status)
        self.assertIn("already settled better", stderr)
        self.assertEqual([ASTRA], self.question(entry_id)["better"])
        self.assertEqual(0, self.run_trial("revise", entry_id, "--by-user", "--better", "none")[0])
        self.assertEqual([], self.question(entry_id)["better"])

    def test_a_late_agent_line_cannot_undo_anything_the_user_settled(self) -> None:
        entry_id = self.add_id()
        before = pov_trial.load()
        self.run_trial("revise", entry_id, "--by-user", "--type", "ux", "--changed", "none",
                       "--better", ASTRA, "--reviewer", GEMINI, "5", "-")
        with mock.patch.object(pov_trial, "load", return_value=before):
            self.run_trial("revise", entry_id, "--type", "tooling", "--changed", ASTRA,
                           "--better", GEMINI, "--reviewer", GEMINI, "0", "7")
        question = self.question(entry_id)
        self.assertEqual(
            ("ux", [], [ASTRA], [5, 7]),
            (question["type"], question["changed"], question["better"], question["scores"][GEMINI]),
        )

    def test_an_agent_can_still_correct_a_score_the_user_did_not_settle(self) -> None:
        entry_id = self.add_id()
        self.run_trial(
            "revise", entry_id, "--by-user", "--better", ASTRA, "--reviewer", ASTRA, "4", "0"
        )
        status, _stdout, stderr = self.run_trial("revise", entry_id, "--reviewer", GEMINI, "2", "5")
        self.assertEqual(0, status, stderr)
        status, _stdout, stderr = self.run_trial("revise", entry_id, "--reviewer", ASTRA, "0", "9")
        self.assertEqual(2, status)
        self.assertIn(f"already settled {ASTRA} false, {ASTRA} unique", stderr)
        self.assertEqual({GEMINI: [2, 5], ASTRA: [4, 0]}, self.question(entry_id)["scores"])

    def test_summary_says_how_often_the_user_and_the_agent_differed(self) -> None:
        agreed, overruled, revised, counted = (self.add_id() for _ in range(4))
        tie = self.add_id(better=f"{GEMINI} {ASTRA}")
        self.run_trial("revise", counted, "--by-user", "--reviewer", GEMINI, "2", "3")
        self.run_trial("revise", agreed, "--by-user", "--better", GEMINI)
        self.run_trial("revise", agreed, "--changed", "none")
        self.run_trial("revise", overruled, "--by-user", "--better", ASTRA)
        self.run_trial("revise", revised, "--better", "none")
        self.run_trial("revise", revised, "--by-user", "--better", "none")
        self.run_trial("revise", tie, "--by-user", "--better", ASTRA, GEMINI)
        self.assertIn(
            "5 question(s), 4 ruled by the user, 1 of those against the agent",
            self.run_trial("summary")[1],
        )

    def test_revisions_made_at_the_same_moment_all_survive(self) -> None:
        entry_id = self.add_id()
        before = pov_trial.load()
        # Each session read the log before any of the others wrote to it.
        with mock.patch.object(pov_trial, "load", return_value=before):
            self.run_trial("revise", entry_id, "--by-user", "--better", ASTRA)
            self.run_trial("revise", entry_id, "--better", "none", "--reviewer", GEMINI, "2", "4")
            self.run_trial("revise", entry_id, "--reviewer", ASTRA, "7", "-")
            self.run_trial("revise", entry_id, "--reviewer", ASTRA, "-", "2")
        question = self.question(entry_id)
        self.assertEqual([ASTRA], question["better"])
        self.assertEqual({GEMINI: [2, 4], ASTRA: [7, 2]}, question["scores"])

    def test_a_revision_that_loses_to_an_archive_is_reported(self) -> None:
        real_load = pov_trial.load
        for restarted in (False, True):
            with self.subTest(restarted=restarted):
                entry_id = self.add_id()
                calls = []

                def load_then_archive() -> object:
                    result = real_load()
                    if not calls:
                        calls.append(1)
                        self.path.rename(self.folder / f"trial-{restarted}.jsonl")
                        if restarted:
                            self.add_id()
                    return result

                with mock.patch.object(pov_trial, "load", side_effect=load_then_archive):
                    status, stdout, stderr = self.run_trial(
                        "revise", entry_id, "--by-user", "--better", ASTRA
                    )
                self.assertEqual((2, ""), (status, stdout))
                self.assertIn("archived at the same moment", stderr)
                self.assertEqual(restarted, self.path.exists())

    def test_a_new_entry_that_loses_to_an_archive_is_reported(self) -> None:
        real_write = os.write

        for restarted in (False, True):
            with self.subTest(restarted=restarted):
                self.add_id()

                def archive_then_write(handle: int, data: bytes) -> int:
                    self.path.rename(self.folder / f"trial-{restarted}.jsonl")
                    if restarted:
                        self.path.write_text("")
                    return real_write(handle, data)

                with mock.patch.object(pov_trial.os, "write", archive_then_write):
                    status, stdout, stderr = self.add()
                self.assertEqual((2, ""), (status, stdout))
                self.assertIn("archived at the same moment", stderr)

    def test_an_entry_cut_short_is_not_reported_as_saved(self) -> None:
        entry_id = self.add_id()
        real_write = os.write

        def half_write(handle: int, data: bytes) -> int:
            return real_write(handle, data[: len(data) // 2])

        with mock.patch.object(pov_trial.os, "write", half_write):
            for status, stdout, stderr in (
                self.add(), self.run_trial("revise", entry_id, "--by-user", "--better", ASTRA),
            ):
                self.assertEqual((2, ""), (status, stdout))
                self.assertIn("cut short", stderr)
        self.assertIn("Trial: 2 of 50", self.add()[1])
        self.assertEqual([GEMINI], self.question(entry_id)["better"])

    def test_an_existing_log_is_made_owner_only_again(self) -> None:
        self.add_id()
        self.path.chmod(0o644)
        self.add_id()
        self.assertEqual(0o600, self.path.stat().st_mode & 0o777)

    def test_revise_names_the_model_that_now_wins(self) -> None:
        entry_id = self.add_id()
        for better, name in (
            ((ASTRA,), ASTRA), ((GEMINI, ASTRA), f"{GEMINI} and {ASTRA}"), (("none",), "none"),
        ):
            stdout = self.run_trial("revise", entry_id, "--by-user", "--better", *better)[1]
            self.assertIn(f"Most useful: {name}.", stdout)

    def test_an_unknown_host_can_log(self) -> None:
        self.add_id(caller="unknown")
        self.assertEqual((1, 0), (len(pov_trial.load()[0]), pov_trial.load()[1]))

    def test_simultaneous_sessions_lose_nothing(self) -> None:
        script = str(Path(pov_trial.__file__).resolve())
        command = [
            sys.executable, script, "add", "--type", "ux", "--caller", "anthropic",
            "--reviewer", GEMINI, "0", "0", "--reviewer", ASTRA, "0", "0",
            "--better", "none", "--changed", "none",
        ]
        running = [
            subprocess.Popen(command, stdout=subprocess.DEVNULL, env=os.environ.copy())
            for _ in range(8)
        ]
        self.assertEqual([0] * 8, [process.wait(timeout=60) for process in running])
        questions, skipped = pov_trial.load()
        self.assertEqual((8, 0), (len(questions), skipped))

    def test_an_entry_after_a_line_cut_short_is_kept(self) -> None:
        self.add_id()
        self.append_raw('\n{"id": "cut sho')
        self.assertIn("Trial: 2 of 50", self.add()[1])
        self.assertEqual(1, pov_trial.load()[1])

    def test_revise_needs_a_known_id_and_a_change(self) -> None:
        entry_id = self.add_id()
        self.assertEqual(2, self.run_trial("revise", "deadbeef", "--better", ASTRA)[0])
        self.assertEqual(2, self.run_trial("revise", entry_id)[0])
        self.assertEqual(1, len(self.lines()))

    def test_summary_splits_by_type_and_ignores_the_order_models_were_listed(self) -> None:
        self.add_id()
        self.add_id((ASTRA, "0", "2"), (GEMINI, "4", "0"), type="ux")
        _status, stdout, _stderr = self.run_trial("summary")
        overall = stdout.split("  engineering (1)")[0]
        self.assertIn(f"{GEMINI} vs {ASTRA}: 2 question(s)", overall)
        self.assertIn(f"{GEMINI}: most useful 2, tied for it 0, points only it raised 6", overall)
        self.assertIn("  ux (1)", stdout)
        self.assertNotIn("  product", stdout)

    def test_damaged_lines_are_counted_and_skipped(self) -> None:
        self.add_id()
        good = self.lines()[0]
        pair, trio = sorted([GEMINI, ASTRA]), sorted([GEMINI, ASTRA, OPUS])
        revision = {"id": good["id"], "by": "agent", "ts": good["ts"], "lineup": pair}
        bad = [
            "{not json",
            "[]",
            "[" * 100_000,
            json.dumps(good),
            json.dumps({"id": "x"}),
            json.dumps({**revision, "id": "0" * 8, "better": [GEMINI]}),
            *(
                json.dumps({**revision, **change})
                for change in (
                    {}, {"better": [OPUS]}, {"scores": {OPUS: [1, None]}}, {"scores": []},
                    {"scores": {OPUS: [1, 0]}, "lineup": trio},
                    {"scores": {OPUS: [1, 0]}, "better": [OPUS], "lineup": trio},
                    {"scores": {OPUS: [1, 0]}, "changed": [OPUS], "lineup": trio},
                    {"scores": {OPUS: [1, 0]}, "better": [OPUS], "changed": []},
                    {"better": [GEMINI], "lineup": trio}, {"better": [GEMINI], "lineup": None},
                    {"better": [GEMINI], "ts": "the client asked"}, {"better": [GEMINI], "ts": 1},
                    {"better": [GEMINI], "ts": f"{good['ts']} the client asked"},
                    {"better": [GEMINI], "note": "the client asked about refunds"},
                )
            ),
            *(
                json.dumps({**good, "id": "1" * 8, **change})
                for change in (
                    {"scores": {GEMINI: [True, 0], ASTRA: [0, 0]}},
                    {"scores": {GEMINI: [-1, 0], ASTRA: [0, 0]}},
                    {"scores": {GEMINI: [100, 0], ASTRA: [0, 0]}},
                    {"scores": {GEMINI: [1], ASTRA: [0, 0]}},
                    {"scores": {GEMINI: [1, 0]}},
                    {"scores": {GEMINI: [1, 0], "some-client/asked-about-refunds": [0, 0]}},
                    {"better": GEMINI}, {"better": [[GEMINI]]}, {"better": [GEMINI, GEMINI]},
                    {"better": [OPUS]}, {"changed": {}}, {"type": ["ux"]}, {"by": "someone"},
                    {"caller": "someone"}, {"caller": ["openai"]}, {"caller": {}},
                    {"note": "the client asked about refunds"}, {"id": "the client asked"},
                    {"id": "3" * 8 + " the client asked"},
                    {"scores": {GEMINI: [1, None], ASTRA: [0, 0]}},
                )
            ),
            json.dumps({**{k: v for k, v in good.items() if k != "changed"}, "id": "2" * 8}),
            json.dumps({**good, "id": "4" * 8, "lineup": pair}),
            json.dumps({**{k: v for k, v in revision.items() if k != "lineup"}, "better": []}),
        ]
        self.append_raw("\n" + "\n".join(bad))
        status, stdout, _stderr = self.run_trial("summary")
        self.assertEqual(0, status)
        self.assertIn("Trial: 1 of 50", stdout)
        self.assertIn(f"Skipped {len(bad)} unreadable", stdout)

    def test_archive_sets_the_log_aside_and_restarts_the_count(self) -> None:
        self.add_id()
        before = self.path.read_text()
        self.assertEqual(0, self.run_trial("archive")[0])
        self.assertFalse(self.path.exists())
        self.assertEqual([before], [f.read_text() for f in self.folder.glob("trial-*.jsonl")])
        self.assertIn("Trial: 1 of 50", self.add()[1])

    def test_archives_in_the_same_second_keep_both_logs(self) -> None:
        with mock.patch.object(pov_trial, "datetime") as clock:
            clock.now.return_value.strftime.return_value = "20270101-000000"
            for _ in range(2):
                with mock.patch.object(pov_trial, "now", return_value="2027-01-01T00:00:00Z"):
                    self.add_id()
                self.assertEqual(0, self.run_trial("archive")[0])
        self.assertEqual(2, len(list(self.folder.glob("trial-*.jsonl"))))

    def test_empty_summary_and_archive(self) -> None:
        status, stdout, _stderr = self.run_trial("summary")
        self.assertEqual(0, status)
        self.assertIn("Trial: 0 of 50", stdout)
        self.assertEqual(2, self.run_trial("archive")[0])

    def test_unwritable_log_reports_one_line(self) -> None:
        self.folder.parent.mkdir(exist_ok=True)
        self.folder.write_text("a file where the folder should be")
        status, _stdout, stderr = self.add()
        self.assertEqual(1, status)
        self.assertEqual(1, len(stderr.strip().splitlines()))

    def test_runs_as_a_script_from_another_folder(self) -> None:
        script = Path(pov_trial.__file__).resolve()
        done = subprocess.run(
            [sys.executable, str(script), "summary"],
            cwd=self.folder.parent, capture_output=True, text=True, env=os.environ.copy(),
        )
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("Trial: 0 of 50", done.stdout)


if __name__ == "__main__":
    unittest.main()
