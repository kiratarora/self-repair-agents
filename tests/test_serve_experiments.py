import json
from unittest.mock import patch

from scripts.common import ROOT, read_json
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
        run(self.root, "initial_run", "initial", True, "console")
        evaluate(self.root, "initial_run", True, "console")
        overview = self.console.overview()
        record = overview["runs"][0]
        self.assertEqual((record["answers"], record["judgments"], record["evaluation"]),
                         (15, 45, "complete"))
        detail = self.console.read_run("initial_run", True, "console", detail=True)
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
        with self.assertRaisesRegex(ValueError, "Freeze"):
            self.console.start({"condition": "control", "dry": True, "action": "run"})
        with self.assertRaisesRegex(ValueError, "Run ID"):
            self.console.start({"condition": "initial_run", "dry": True, "action": "run", "id": "../dataset"})
        with self.assertRaisesRegex(ValueError, "Complete a Q&A run"):
            self.console.start({"condition": "initial_run", "dry": True, "action": "evaluate", "id": "missing"})
        self.assertFalse(self.console.jobs)
