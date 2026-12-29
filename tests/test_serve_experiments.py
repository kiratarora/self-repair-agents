import json
import shutil
from unittest.mock import patch

from scripts.common import ROOT, read_json, run_folder, write_json
from scripts.evaluate_run import evaluate
from scripts.run_experiment import run
from scripts.serve_experiments import Console
from tests.test_context_window import ExperimentFixture


class ExperimentConsole(ExperimentFixture):
    def setUp(self):
        super().setUp()
        (self.root / "evaluator").mkdir()
        for name in ("config.json", "rubric.md"):
            (self.root / "evaluator" / name).write_bytes((ROOT / "evaluator" / name).read_bytes())
        self.console = Console(self.root)

    def test_reads_transcript_and_scores_without_exposing_private_notes(self):
        mock = run(self.root, "initial_run", "initial", True, "console")
        evaluate(self.root, "initial_run", True, "console")
        self.assertEqual(self.console.overview()["runs"], [])
        with self.assertRaises(FileNotFoundError):
            self.console.read_run("initial_run", "console")

        # Build a live-format record in this temporary test directory only.
        live = run_folder(self.root, "initial_run", False, "live-fixture")
        shutil.copytree(mock, live)
        metadata = live / "run_metadata.json"
        write_json(metadata, {**read_json(metadata), "dry_run": False})
        overview = self.console.overview()
        record = overview["runs"][0]
        self.assertEqual((record["answers"], record["judgments"], record["evaluation"]),
                         (15, 45, "complete"))
        detail = self.console.read_run("initial_run", "live-fixture", detail=True)
        self.assertEqual(len(detail["evaluation_rows"]), 15)
        for exchange, source in zip(detail["exchanges"], self.rows, strict=True):
            self.assertEqual(exchange["question"], source["prompt"])
            self.assertTrue(exchange["answer"].startswith("MOCK RESPONSE"))
            self.assertNotIn(source["evaluator_note"], json.dumps(detail, ensure_ascii=False))
        self.assertEqual(read_json(self.root / "config.json")["model"], overview["task_model"])

    def test_live_confirmation_freeze_and_run_ids_are_enforced(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "Confirm use"):
                self.console.start({"condition": "initial_run", "dry": False, "action": "run"})
            with self.assertRaisesRegex(ValueError, "Enter an OpenAI API key"):
                self.console.start({"condition": "initial_run", "dry": False, "action": "run",
                                    "confirm_live": True})
        with self.assertRaisesRegex(ValueError, "live experiments only"):
            self.console.start({"condition": "initial_run", "dry": True, "action": "run"})
        approved = {"api_key": "unit-test-key", "confirm_live": True}
        with self.assertRaisesRegex(ValueError, "Freeze"):
            self.console.start({**approved, "condition": "control", "action": "run"})
        with self.assertRaisesRegex(ValueError, "Run ID"):
            self.console.start({**approved, "condition": "initial_run", "action": "run", "id": "../dataset"})
        with self.assertRaisesRegex(ValueError, "Complete a Q&A run"):
            self.console.start({**approved, "condition": "initial_run", "action": "evaluate", "id": "missing"})
        self.assertFalse(self.console.jobs)


    def test_jobs_use_live_cli_and_keep_key_out_of_arguments(self):
        job = {"condition": "initial_run", "id": "chosen", "action": "run", "status": "running"}
        with patch("scripts.serve_experiments.subprocess.run") as launch:
            launch.return_value.returncode = 0
            self.console.execute(job, "unit-test-key")
        args = launch.call_args.args[0]
        self.assertNotIn("--dry-run", args)
        self.assertNotIn("unit-test-key", args)
        self.assertEqual(launch.call_args.kwargs["env"]["OPENAI_API_KEY"], "unit-test-key")
        self.assertEqual(job["status"], "complete")


    def test_incompatible_sdk_blocks_new_jobs(self):
        with patch("scripts.serve_experiments.ensure_openai_sdk",
                   side_effect=ValueError("Incompatible OpenAI SDK")):
            with self.assertRaisesRegex(ValueError, "Incompatible OpenAI SDK"):
                self.console.start({"condition": "initial_run", "action": "run",
                                    "api_key": "unit-test-key", "confirm_live": True})
        self.assertFalse(self.console.jobs)
        self.assertEqual(self.console.overview()["runs"], [])
