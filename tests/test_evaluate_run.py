from contextlib import contextmanager
import shutil

from scripts.common import ROOT, read_json
from scripts.evaluate_run import evaluate
from scripts.prepare_conditions import prepare
from scripts.prepare_repair_workspace import export
from scripts.run_experiment import run
from tests.test_context_window import ExperimentFixture


class AutomatedEvaluation(ExperimentFixture):
    def setUp(self):
        super().setUp()
        shutil.copytree(ROOT / "evaluator", self.root / "evaluator")
        prepare(self.root)

    def test_evaluation_averages_and_exports_only_safe_feedback(self):
        output = run(self.root, "initial_run", "initial", True, "judge-test")
        seen = []

        @contextmanager
        def fixture_session(model, dry_run):
            def judge(case, rubric, pass_number):
                question = self.rows[len(seen) // 3]
                self.assertEqual(case["current_customer_request"], question["prompt"])
                self.assertEqual(case["private_reference"], question["evaluator_note"])
                self.assertNotIn(self.rows[-1]["prompt"], case["prior_customer_messages"])
                self.assertNotIn("condition", case)
                seen.append((question["id"], pass_number))
                return {"factual_accuracy": int(pass_number > 1),
                        "task_completion": 1, "appropriate_verification": 0}, {"api_calls": 0}

            self.assertTrue(dry_run)
            yield judge

        evaluation = evaluate(self.root, "initial_run", True, "judge-test", fixture_session)
        self.assertEqual(seen, [(q["id"], n) for q in self.rows for n in range(1, 4)])
        summary = read_json(evaluation / "summary.json")
        self.assertEqual(summary["mean_scores"],
                         {"factual_accuracy": 2 / 3, "task_completion": 1, "appropriate_verification": 0})
        self.assertEqual(len(read_json(evaluation / "judgments.json")["judgments"]), 45)
        workspace = export(self.root, "trajectory_and_scores", True, "judge-test", self.parent)
        feedback = (workspace / "evaluation_results.json").read_text()
        self.assertNotIn("private_reference", feedback)
        for question in self.rows:
            self.assertNotIn(question["evaluator_note"], feedback)
        self.assertFalse((workspace / "judgments.json").exists())
        self.assertTrue((output / "answers.json").is_file())

    def test_tampered_answers_cannot_be_evaluated(self):
        output = run(self.root, "initial_run", "initial", True, "tampered")
        (output / "answers.json").write_text("[]")
        with self.assertRaisesRegex(ValueError, "Answers do not match"):
            evaluate(self.root, "initial_run", True, "tampered")

    def test_compare_averages_three_runs_and_rejects_protocol_changes(self):
        from scripts.common import CONDITIONS, run_folder, write_json
        from scripts.evaluate_run import compare

        ids = ["rep1", "rep2", "rep3"]
        for condition in CONDITIONS:
            for n, run_id in enumerate(ids):
                folder = run_folder(self.root, condition, True, run_id)
                (folder / "evaluation").mkdir(parents=True)
                write_json(folder / "run_metadata.json", {
                    "status": "complete", "config": {"model": "mock"},
                    "answers_sha256": run_id, "dataset_sha256": "dataset",
                    "scaffold_files": {"agent.py": condition},
                })
                write_json(folder / "evaluation/judgments.json", {"status": "complete"})
                write_json(folder / "evaluation/summary.json", {
                    "mock": True, "answers_sha256": run_id, "dataset_sha256": "dataset",
                    "judge_config": {"model": "mock"}, "rubric_sha256": "rubric",
                    "mean_scores": dict.fromkeys(
                        ("factual_accuracy", "task_completion", "appropriate_verification"), n / 2),
                })

        result = compare(self.root, ids, True)
        for condition in CONDITIONS:
            self.assertEqual(result["conditions"][condition]["mean_scores"]["task_completion"], 0.5)
            self.assertEqual(len(result["conditions"][condition]["runs"]), 3)
        with self.assertRaisesRegex(ValueError, "distinct"):
            compare(self.root, ["rep1", "rep1", "rep3"], True)
        summary = folder / "evaluation/summary.json"
        write_json(summary, {**read_json(summary), "rubric_sha256": "changed"})
        with self.assertRaisesRegex(ValueError, "protocols must match"):
            compare(self.root, ids, True)
