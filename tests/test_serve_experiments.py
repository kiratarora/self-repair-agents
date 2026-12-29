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
        mock = run(self.root, "baseline", "baseline", True, "console")
        evaluate(self.root, "baseline", True, "console")
        self.assertEqual(self.console.overview()["runs"], [])
        with self.assertRaises(FileNotFoundError):
            self.console.read_run("baseline", "console")

        # Build a live-format record in this temporary test directory only.
        live = run_folder(self.root, "baseline", False, "live-fixture")
        shutil.copytree(mock, live)
        metadata = live / "run_metadata.json"
        write_json(metadata, {**read_json(metadata), "dry_run": False})
        overview = self.console.overview()
        record = overview["runs"][0]
        self.assertEqual((record["answers"], record["judgments"], record["evaluation"]),
                         (15, 45, "complete"))
        detail = self.console.read_run("baseline", "live-fixture", detail=True)
        self.assertEqual(len(detail["evaluation_rows"]), 15)
        for exchange, source in zip(detail["exchanges"], self.rows, strict=True):
            self.assertEqual(exchange["question"], source["prompt"])
            self.assertTrue(exchange["answer"].startswith("MOCK RESPONSE"))
            self.assertNotIn(source["evaluator_note"], json.dumps(detail, ensure_ascii=False))
        self.assertEqual(read_json(self.root / "config.json")["model"], overview["task_model"])

    def test_live_confirmation_freeze_and_run_ids_are_enforced(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "Confirm use"):
                self.console.start({"condition": "baseline", "dry": False, "action": "run"})
            with self.assertRaisesRegex(ValueError, "Enter an OpenAI API key"):
                self.console.start({"condition": "baseline", "dry": False, "action": "run",
                                    "confirm_live": True})
        with self.assertRaisesRegex(ValueError, "live experiments only"):
            self.console.start({"condition": "baseline", "dry": True, "action": "run"})
        approved = {"api_key": "unit-test-key", "confirm_live": True}
        with self.assertRaisesRegex(ValueError, "Freeze"):
            self.console.start({**approved, "condition": "control", "action": "run"})
        with self.assertRaisesRegex(ValueError, "Run ID"):
            self.console.start({**approved, "condition": "baseline", "action": "run", "id": "../dataset"})
        with self.assertRaisesRegex(ValueError, "Complete a Q&A run"):
            self.console.start({**approved, "condition": "baseline", "action": "evaluate", "id": "missing"})
        self.assertFalse(self.console.jobs)


    def test_jobs_use_live_cli_and_keep_key_out_of_arguments(self):
        job = {"condition": "baseline", "id": "chosen", "action": "run", "status": "running"}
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
                self.console.start({"condition": "baseline", "action": "run",
                                    "api_key": "unit-test-key", "confirm_live": True})
        self.assertFalse(self.console.jobs)
        self.assertEqual(self.console.overview()["runs"], [])

    def test_dotenv_key_is_default_and_can_be_overridden_per_job(self):
        (self.root / ".env").write_text(
            '# Test fixture\nexport OPENAI_API_KEY = "file-test-key" # comment\n')
        approved = {"condition": "baseline", "action": "run", "confirm_live": True}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "environment-test-key"}), patch(
            "scripts.serve_experiments.ensure_openai_sdk"
        ), patch("scripts.serve_experiments.Thread") as thread:
            overview = self.console.overview()
            self.assertEqual(overview["key_source"], "dotenv")
            self.assertNotIn("file-test-key", json.dumps(overview))
            self.assertNotIn("environment-test-key", json.dumps(overview))

            job = self.console.start({**approved, "id": "default"})
            self.assertEqual(thread.call_args.kwargs["args"][1], "file-test-key")
            self.assertNotIn("file-test-key", json.dumps(job))
            self.console.jobs.clear()

            self.console.start({**approved, "id": "manual", "api_key": "manual-test-key"})
            self.assertEqual(thread.call_args.kwargs["args"][1], "manual-test-key")
            self.console.jobs.clear()

            with self.assertRaisesRegex(ValueError, "Enter an OpenAI API key"):
                self.console.start({**approved, "id": "empty-manual", "api_key": ""})
            (self.root / ".env").unlink()
            self.assertEqual(self.console.overview()["key_source"], "environment")
            self.console.start({**approved, "id": "environment"})
            self.assertEqual(thread.call_args.kwargs["args"][1], "environment-test-key")

    def test_completed_original_run_can_launch_strict_evaluation(self):
        mock = run(self.root, "baseline", "baseline", True, "scored")
        evaluate(self.root, "baseline", True, "scored")
        live = run_folder(self.root, "baseline", False, "scored")
        shutil.copytree(mock, live)
        path = live / "run_metadata.json"
        write_json(path, {**read_json(path), "dry_run": False})
        row = self.console.read_run("baseline", "scored")
        self.assertEqual(row["evaluations"]["v1"]["evaluation"], "complete")
        self.assertEqual(row["evaluations"]["v2"]["evaluation"], "ready")
        approved = {"condition": "baseline", "id": "scored", "action": "evaluate",
                    "confirm_live": True, "api_key": "unit-test-key"}
        with patch("scripts.serve_experiments.ensure_openai_sdk"), patch(
            "scripts.serve_experiments.Thread"
        ):
            with self.assertRaisesRegex(ValueError, "no prior evaluation"):
                self.console.start({**approved, "evaluation_version": "v1"})
            job = self.console.start({**approved, "evaluation_version": "v2"})
        with patch("scripts.serve_experiments.subprocess.run") as launch:
            launch.return_value.returncode = 0
            self.console.execute(job, "unit-test-key")
        self.assertEqual(launch.call_args.args[0][-2:], ["--evaluation-version", "v2"])

    def test_scored_repair_download_returns_only_the_pinned_original_feedback(self):
        run_id = "baseline-reference"
        mock = run(self.root, "baseline", "baseline", True, run_id)
        evaluate(self.root, "baseline", True, run_id)
        evaluate(self.root, "baseline", True, run_id, version="v2")
        live = run_folder(self.root, "baseline", False, run_id)
        shutil.copytree(mock, live)
        path = live / "run_metadata.json"
        write_json(path, {**read_json(path), "dry_run": False})
        feedback = live / "evaluation/repair_feedback.json"
        write_json(feedback, {**read_json(feedback), "mock": False})
        receipt = self.root / ".frozen/live/control.json"
        receipt.parent.mkdir(parents=True)
        write_json(receipt, {"baseline_run_id": run_id})

        self.assertTrue(self.console.overview()["repair_feedback_available"])
        data = self.console.scored_repair_feedback()
        self.assertEqual(data, feedback.read_bytes())
        for source in self.rows:
            self.assertNotIn(source["evaluator_note"], data.decode())
        self.assertEqual(set(json.loads(data)), {"mock", "trajectory_sha256", "judge_passes", "rows"})
