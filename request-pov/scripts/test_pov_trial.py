#!/usr/bin/env python3
"""Tests for the two-reviewer trial log. Nothing here touches the real user config."""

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

    def add(self, **overrides: str) -> tuple[int, str, str]:
        options = {
            "type": "engineering", "caller": "anthropic", "a": GEMINI, "b": ASTRA,
            "better": "a", "unique-a": "2", "unique-b": "1", "false-a": "0",
            "false-b": "1", "changed": "a",
        }
        options.update({key.replace("_", "-"): value for key, value in overrides.items()})
        return self.run_trial("add", *[x for k, v in options.items() for x in (f"--{k}", v)])

    def add_id(self, **overrides: str) -> str:
        status, stdout, stderr = self.add(**overrides)
        self.assertEqual(0, status, stderr)
        return stdout.split()[1].rstrip(".")

    def lines(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def test_add_logs_only_fixed_fields_in_an_owner_only_file(self) -> None:
        self.add_id()
        entry = self.lines()[0]
        self.assertEqual(
            {"id", "ts", "by", "caller", "a", "b", "type", "better", "changed",
             "unique_a", "unique_b", "false_a", "false_b"},
            set(entry),
        )
        self.assertEqual("agent", entry["by"])
        self.assertEqual(0o600, self.path.stat().st_mode & 0o777)

    def test_free_text_is_rejected_everywhere(self) -> None:
        for field in ("type", "caller", "a", "b", "better", "unique_a", "false_b", "changed"):
            with self.subTest(field=field):
                status, _stdout, _stderr = self.add(**{field: "the client asked about refunds"})
                self.assertEqual(2, status)
        self.assertFalse(self.path.exists())

    def test_same_model_twice_is_rejected(self) -> None:
        status, _stdout, stderr = self.add(b=GEMINI)
        self.assertEqual(2, status)
        self.assertIn("nothing to compare", stderr)
        self.assertFalse(self.path.exists())

    def test_reminder_starts_at_the_target_and_stays(self) -> None:
        with mock.patch.object(pov_trial, "REVIEW_AT", 3):
            outputs = [self.add()[1] for _ in range(4)]
        self.assertIn("Trial: 2 of 3", outputs[1])
        self.assertNotIn("review due", outputs[1])
        self.assertIn("review due: 3 questions", outputs[2])
        self.assertIn("review due: 4 questions", outputs[3])

    def test_revision_replaces_the_verdict_without_adding_a_question(self) -> None:
        entry_id = self.add_id()
        status, _stdout, stderr = self.run_trial("revise", entry_id, "--false-a", "3")
        self.assertEqual(0, status, stderr)
        latest, _skipped = pov_trial.load()
        self.assertEqual(1, len(latest))
        self.assertEqual(3, latest[entry_id]["false_a"])
        self.assertEqual("a", latest[entry_id]["better"])
        self.assertEqual(2, len(self.lines()), "the earlier verdict stays on record")

    def test_the_users_verdict_wins_over_later_agent_revisions(self) -> None:
        entry_id = self.add_id()
        self.assertEqual(0, self.run_trial("revise", entry_id, "--by-user", "--better", "b")[0])
        status, _stdout, stderr = self.run_trial("revise", entry_id, "--better", "a")
        self.assertEqual(2, status)
        self.assertIn("only --by-user", stderr)
        self.assertEqual("b", pov_trial.load()[0][entry_id]["better"])

    def test_revise_needs_a_known_id_and_a_change(self) -> None:
        entry_id = self.add_id()
        self.assertEqual(2, self.run_trial("revise", "deadbeef", "--better", "b")[0])
        self.assertEqual(2, self.run_trial("revise", entry_id)[0])
        self.assertEqual(1, len(self.lines()))

    def test_summary_credits_the_model_whichever_side_it_was_on(self) -> None:
        self.add_id()
        self.add_id(a=ASTRA, b=GEMINI, better="b", unique_a="0", unique_b="4",
                    false_a="2", false_b="0", changed="both", type="ux")
        _status, stdout, _stderr = self.run_trial("summary")
        overall = stdout.split("  engineering (1)")[0]
        self.assertIn(f"{GEMINI} vs {ASTRA}: 2 question(s)", overall)
        self.assertIn(
            f"{GEMINI}: better 2, points only it raised 6, false claims 0, changed the advice 2",
            overall,
        )
        self.assertIn(
            f"{ASTRA}: better 0, points only it raised 1, false claims 3, changed the advice 1",
            overall,
        )
        self.assertIn("  ux (1)", stdout)
        self.assertNotIn("  product", stdout)

    def test_summary_keeps_different_pairs_apart(self) -> None:
        self.add_id()
        self.add_id(caller="openai", b=OPUS, better="tie")
        _status, stdout, _stderr = self.run_trial("summary")
        self.assertIn(f"{GEMINI} vs {ASTRA}: 1 question(s)", stdout)
        self.assertIn(f"{OPUS} vs {GEMINI}: 1 question(s)", stdout)

    def test_damaged_lines_are_counted_and_skipped(self) -> None:
        self.add_id()
        good = self.lines()[0]
        bad = [
            "{not json", "[]", json.dumps({"id": "x"}),
            json.dumps({**good, "id": "y", "unique_a": True}),
            json.dumps({**good, "id": "z", "better": ["a"]}),
        ]
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(bad) + "\n")
        status, stdout, _stderr = self.run_trial("summary")
        self.assertEqual(0, status)
        self.assertIn("Trial: 1 of 50", stdout)
        self.assertIn("Skipped 5 unreadable", stdout)

    def test_archive_sets_the_log_aside_and_restarts_the_count(self) -> None:
        self.add_id()
        self.assertEqual(0, self.run_trial("archive")[0])
        self.assertFalse(self.path.exists())
        self.assertEqual(1, len(list(self.folder.glob("trial-*.jsonl"))))
        self.assertIn("Trial: 1 of 50", self.add()[1])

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
