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
        return [json.loads(line) for line in self.path.read_text().splitlines() if line]

    def append_raw(self, text: str) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(text)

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
        status, _stdout, _stderr = self.add(a="some-client/asked-about-refunds")
        self.assertEqual(2, status, "only a supported vendor's models are accepted")
        self.assertEqual(2, self.add(unique_a="100")[0], "what add accepts must also load")
        self.assertFalse(self.path.exists())

    def test_a_requested_alias_is_accepted_when_no_model_was_returned(self) -> None:
        self.add_id(b="~anthropic/claude-opus-latest", caller="openai")
        self.assertEqual("~anthropic/claude-opus-latest", self.lines()[0]["b"])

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
        self.assertIn("already settled better", stderr)
        self.assertEqual("b", pov_trial.load()[0][entry_id]["better"])
        self.assertEqual(0, self.run_trial("revise", entry_id, "--by-user", "--better", "tie")[0])
        self.assertEqual("tie", pov_trial.load()[0][entry_id]["better"])

    def test_an_agent_can_still_correct_a_count_the_user_did_not_settle(self) -> None:
        entry_id = self.add_id()
        self.run_trial("revise", entry_id, "--by-user", "--better", "b")
        status, _stdout, stderr = self.run_trial("revise", entry_id, "--false-a", "5")
        self.assertEqual(0, status, stderr)
        question = pov_trial.load()[0][entry_id]
        self.assertEqual(("b", 5), (question["better"], question["false_a"]))

    def test_summary_says_how_often_the_user_and_the_agent_differed(self) -> None:
        agreed, overruled, revised, counted = (self.add_id() for _ in range(4))
        self.run_trial("revise", counted, "--by-user", "--false-a", "3")
        self.run_trial("revise", agreed, "--by-user", "--better", "a")
        self.run_trial("revise", overruled, "--by-user", "--better", "b")
        self.run_trial("revise", revised, "--better", "tie")
        self.run_trial("revise", revised, "--by-user", "--better", "tie")
        self.assertIn(
            "4 question(s), 3 ruled by the user, 1 of those against the agent",
            self.run_trial("summary")[1],
        )

    def test_revisions_made_at_the_same_moment_all_survive(self) -> None:
        entry_id = self.add_id()
        before = pov_trial.load()
        # Each session read the log before any of the others wrote to it.
        with mock.patch.object(pov_trial, "load", return_value=before):
            self.run_trial("revise", entry_id, "--by-user", "--better", "b")
            self.run_trial("revise", entry_id, "--better", "tie", "--false-a", "4")
            self.run_trial("revise", entry_id, "--unique-b", "7")
        question = pov_trial.load()[0][entry_id]
        self.assertEqual(
            ("b", 4, 7), (question["better"], question["false_a"], question["unique_b"])
        )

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
                        "revise", entry_id, "--by-user", "--better", "b"
                    )
                self.assertEqual((2, ""), (status, stdout))
                self.assertIn("archived at the same moment", stderr)
                self.assertEqual(restarted, self.path.exists())

    def test_an_entry_cut_short_is_not_reported_as_saved(self) -> None:
        entry_id = self.add_id()
        real_write = os.write

        def half_write(handle: int, data: bytes) -> int:
            return real_write(handle, data[: len(data) // 2])

        with mock.patch.object(pov_trial.os, "write", half_write):
            for status, stdout, stderr in (
                self.add(), self.run_trial("revise", entry_id, "--by-user", "--better", "b"),
            ):
                self.assertEqual((2, ""), (status, stdout))
                self.assertIn("cut short", stderr)
        self.assertIn("Trial: 2 of 50", self.add()[1])
        self.assertEqual("a", pov_trial.load()[0][entry_id]["better"])

    def test_an_existing_log_is_made_owner_only_again(self) -> None:
        self.add_id()
        self.path.chmod(0o644)
        self.add_id()
        self.assertEqual(0o600, self.path.stat().st_mode & 0o777)

    def test_revise_names_the_model_that_now_wins(self) -> None:
        entry_id = self.add_id()
        for better, name in (("b", ASTRA), ("tie", "tie")):
            stdout = self.run_trial("revise", entry_id, "--by-user", "--better", better)[1]
            self.assertIn(f"Better reviewer: {name}.", stdout)

    def test_an_unknown_host_can_log(self) -> None:
        self.add_id(caller="unknown")
        self.assertEqual((1, 0), (len(pov_trial.load()[0]), pov_trial.load()[1]))

    def test_simultaneous_sessions_lose_nothing(self) -> None:
        script = str(Path(pov_trial.__file__).resolve())
        command = [
            sys.executable, script, "add", "--type", "ux", "--caller", "anthropic",
            "--a", GEMINI, "--b", ASTRA, "--better", "tie", "--changed", "neither",
            "--unique-a", "0", "--unique-b", "0", "--false-a", "0", "--false-b", "0",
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
        self.add_id(caller="openai", b=OPUS, better="neither")
        _status, stdout, _stderr = self.run_trial("summary")
        self.assertIn(f"{GEMINI} vs {ASTRA}: 1 question(s)", stdout)
        self.assertIn(f"{OPUS} vs {GEMINI}: 2 question(s), 0 ruled by the user", stdout)
        self.assertIn("  all (2): tie 1, neither 1", stdout)

    def test_damaged_lines_are_counted_and_skipped(self) -> None:
        self.add_id()
        good = self.lines()[0]
        bad = [
            "{not json",
            "[]",
            "[" * 100_000,
            json.dumps(good),
            json.dumps({"id": "x"}),
            json.dumps({"id": "x", "by": "agent", "ts": "", "better": "a"}),
            json.dumps({"id": good["id"], "by": "agent", "ts": "", "better": "b", "note": "x"}),
            *(
                json.dumps({**good, "id": "y", **change})
                for change in (
                    {"unique_a": True}, {"unique_a": -1}, {"unique_a": 100},
                    {"better": ["a"]}, {"by": "someone"}, {"caller": "someone"}, {"caller": ["openai"]}, {"caller": {}},
                    {"b": "some-client/asked-about-refunds"},
                    {"a": "some-client/asked-about-refunds"}, {"a": good["b"]},
                    {"note": "the client asked about refunds"},
                )
            ),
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
