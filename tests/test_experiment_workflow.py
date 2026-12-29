from pathlib import Path
import shutil
from unittest.mock import patch

from scripts.common import CONDITIONS, ROOT, experiment_dir, inventory, read_json, run_folder, write_json
from scripts.evaluate_run import evaluate
from scripts.freeze_scaffolding import freeze, freeze_control, freeze_trajectory_only, frozen_scaffold, verify_test_dataset
from scripts.prepare_conditions import prepare
from scripts.prepare_repair_workspace import export
from scripts.reset_run import reset
from scripts.run_experiment import run, step
from tests.test_context_window import ExperimentFixture


class ExperimentWorkflow(ExperimentFixture):
    def test_gates_exports_frozen_edits_and_fresh_state(self):
        prepare(self.root)
        run_id = "workflow"
        with self.assertRaisesRegex(ValueError, "Freeze"):
            run(self.root, "control", "test", False, run_id)
        baseline_run = run(self.root, "baseline", "baseline", True, run_id)
        with self.assertRaisesRegex(ValueError, "pending"):
            export(self.root, "trajectory_and_scores", True, run_id, self.parent)
        with self.assertRaisesRegex(ValueError, "outside"):
            export(self.root, "trajectory_only", True, run_id, self.root)
        only = export(self.root, "trajectory_only", True, run_id, self.parent)
        self.assertEqual({p.name for p in only.iterdir()}, {"trajectory.md", "scaffolding"})
        evidence = self.parent / "fixture.txt"
        evidence.write_text("Synthetic opaque file for testing the evidence handoff only.")
        scored = export(self.root, "trajectory_and_scores", True, run_id, self.parent, evidence)
        self.assertEqual({p.name for p in scored.iterdir()},
                         {"trajectory.md", "scaffolding", "evaluation_results.txt"})
        self.assertEqual((only / "trajectory.md").read_bytes(), (scored / "trajectory.md").read_bytes())
        self.assertEqual((scored / "trajectory.md").read_bytes(), (baseline_run / "trajectory.md").read_bytes())
        self.assertEqual((scored / "evaluation_results.txt").read_bytes(), evidence.read_bytes())

        with self.assertRaisesRegex(ValueError, "pending automated evaluation"):
            freeze(self.root, True, run_id)
        shutil.copytree(ROOT / "evaluator", self.root / "evaluator")
        evaluation = evaluate(self.root, "baseline", True, run_id)
        # Repository-local freezing succeeds without either exported workspace.
        shutil.rmtree(only)
        shutil.rmtree(scored)
        edits = experiment_dir(self.root, "trajectory_only") / "scaffolding"
        scored_source = experiment_dir(self.root, "trajectory_and_scores") / "scaffolding"
        self.assertEqual(inventory(edits), inventory(scored_source))
        (edits / "helper.py").write_text("PREFIX = 'test prefix'\n")
        with (edits / "agent.py").open("a") as file:
            file.write("""
from helper import PREFIX

def prepare_request(question, memory_path, state_dir):
    counter = state_dir / 'counter'
    value = counter.read_text() if counter.exists() else '0'
    return [{'role': 'user', 'content': PREFIX + value + memory_path.read_text()}]

def after_answer(question, answer, state_dir):
    counter = state_dir / 'counter'
    value = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(value + 1))
""")
        scored_agent = scored_source / "agent.py"
        self.assertNotEqual((edits / "agent.py").read_bytes(), scored_agent.read_bytes())
        (edits / "memory.md").write_text("OLD WORKSPACE CONTENT")
        control = freeze_control(self.root, True, run_id)
        frozen = freeze(self.root, True, run_id)
        manifest = read_json(frozen / "manifest.json")
        self.assertEqual(manifest["conditions"]["control"]["files"], control["files"])
        self.assertEqual(set(manifest["conditions"]["trajectory_only"]["evidence"]), {"trajectory.md"})
        self.assertIn("evaluation_results.json", manifest["conditions"]["trajectory_and_scores"]["evidence"])
        self.assertTrue((evaluation / "repair_feedback.json").is_file())
        changes = manifest["conditions"]["trajectory_only"]["changes"]
        self.assertEqual(changes["helper.py"]["status"], "created")
        self.assertEqual(changes["agent.py"]["status"], "modified")
        self.assertEqual((frozen_scaffold(self.root, "trajectory_only", True) / "memory.md").read_bytes(), b"")
        (edits / "agent.py").write_text("raise AssertionError('edits after freeze')")
        with self.assertRaisesRegex(ValueError, "Freeze"):
            run(self.root, "control", "test", False, run_id)

        for condition in CONDITIONS:
            prefixes = []

            def observe(runtime, config, dry, question, phase, **fields):
                result = step(runtime, config, dry, question, phase, **fields)
                state = runtime / "state/counter"
                if phase == "answer":
                    messages = result["requests"][0]["messages"]
                    text = messages[-1]["content"]
                    self.assertNotIn("OLD WORKSPACE CONTENT", text)
                    self.assertEqual(text.startswith("test prefix"), condition == "trajectory_only")
                    prefixes.append(state.read_text() if state.exists() else "0")
                return result

            out = run(self.root, condition, "test", True, run_id, observe)
            self.assertEqual(len(read_json(out / "run_metadata.json")["turns"]), 15)
            self.assertEqual(prefixes, list(map(str, range(15))) if condition == "trajectory_only"
                             else ["0"] * 15)
        tampered = frozen_scaffold(self.root, "trajectory_only", True) / "agent.py"
        tampered.write_text("pass")
        with self.assertRaisesRegex(ValueError, "Frozen scaffold changed"):
            run(self.root, "control", "test", True, "tampered")

    def test_previous_output_is_preserved_and_can_be_archived(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": ""}):
            out = run(self.root, "baseline", "baseline", True, "archive-check")
        first = (out / "trajectory.md").read_bytes()
        with self.assertRaises(FileExistsError):
            run(self.root, "baseline", "baseline", True, "archive-check")
        saved = reset(self.root, "baseline", True, "archive-check")
        self.assertEqual((saved / "trajectory.md").read_bytes(), first)
        self.assertFalse(out.exists())


    def test_control_uses_recorded_baseline_on_a_distinct_split_before_repairs(self):
        prepare(self.root)
        baseline = run(self.root, "baseline", "baseline", True, "reference")
        live_baseline = run_folder(self.root, "baseline", False, "reference")
        shutil.copytree(baseline, live_baseline)
        metadata = read_json(live_baseline / "run_metadata.json")
        write_json(live_baseline / "run_metadata.json",
                   {**metadata, "condition": "initial_run", "dry_run": False})
        separate_split = self.parent / "memory_pilot_test_questions.json"
        fresh = [{**q, "prompt": "Fresh fixture " + q["prompt"]} for q in self.rows]
        write_json(separate_split, {"questions": fresh})
        seen = []

        def respond(runtime, config, dry, question, phase, **fields):
            if phase == "answer":
                seen.append(question)
                return {"answer": "Offline test reply"}
            return {}

        frozen = freeze_control(self.root, False, "reference")
        with patch.dict("os.environ", {"OPENAI_API_KEY": "fixture-key",
                                       "PILOT_TEST_PATH": str(separate_split)}), patch(
                                           "scripts.run_experiment.ensure_openai_sdk"):
            for repair, error in (("trajectory_only", "Freeze Trajectory only"),
                                  ("trajectory_and_scores", "Freeze both repairs")):
                with self.assertRaisesRegex(ValueError, error):
                    run(self.root, repair, "test", False, "locked", respond)
            out = run(self.root, "control", "test", False, "fresh-control", respond)
            recorded = read_json(out / "run_metadata.json")
            self.assertEqual(recorded["scaffold_files"], frozen["files"])
            self.assertEqual(recorded["scaffold_files"], metadata["scaffold_files"])
            self.assertEqual(recorded["config"], metadata["config"])
            self.assertNotEqual(recorded["dataset_sha256"], metadata["dataset_sha256"])
            self.assertEqual(seen, [q["prompt"] for q in fresh])
            write_json(separate_split, {"questions": [
                {**q, "prompt": "Different " + q["prompt"]} for q in fresh]})
            with self.assertRaisesRegex(ValueError, "differs from the first comparison run"):
                run(self.root, "control", "test", False, "changed-split", respond)


    def test_trajectory_only_can_run_before_scores_repair_and_is_reused(self):
        prepare(self.root)
        baseline_id = "reference"
        run(self.root, "baseline", "baseline", True, baseline_id)
        source = experiment_dir(self.root, "trajectory_only") / "scaffolding"
        with (source / "system_prompt.md").open("a") as prompt:
            prompt.write("\nSynthetic repair instructions.\n")
        receipt_path = freeze_trajectory_only(self.root, True, baseline_id)
        receipt = read_json(receipt_path)
        self.assertEqual(set(receipt["evidence"]), {"trajectory.md"})
        self.assertFalse((receipt_path.parent / "manifest.json").exists())
        with self.assertRaisesRegex(ValueError, "Freeze Control"):
            run(self.root, "control", "challenge", True, "control-not-frozen")
        with self.assertRaisesRegex(ValueError, "Freeze both repairs"):
            run(self.root, "trajectory_and_scores", "challenge", True, "scored-still-locked")
        self.assertEqual(receipt["files"], inventory(source))
        out = run(self.root, "trajectory_only", "test", True, "early")
        self.assertEqual(read_json(out / "run_metadata.json")["scaffold_files"], receipt["files"])
        with self.assertRaisesRegex(ValueError, "Freeze both repairs"):
            run(self.root, "trajectory_and_scores", "test", True, "still-locked")
        with self.assertRaisesRegex(ValueError, "already frozen"):
            freeze_trajectory_only(self.root, True, baseline_id)

        freeze_control(self.root, True, baseline_id)
        challenge = self.parent / "memory_pilot_challenge_questions.json"
        challenge_rows = [{**q, "prompt": "Challenge " + q["prompt"],
                           "completion_requirements": ["Fixture requirement"]} for q in self.rows]
        write_json(challenge, {"questions": challenge_rows})
        with patch.dict("os.environ", {"PILOT_CHALLENGE_PATH": str(challenge)}):
            candidate = run(self.root, "control", "challenge", True, "challenge")
            self.assertEqual(read_json(candidate / "run_metadata.json")["dataset_split"], "challenge")
            early = run(self.root, "trajectory_only", "challenge", True, "early-challenge")
            self.assertEqual(read_json(early / "run_metadata.json")["dataset_split"], "challenge")

        (source / "system_prompt.md").write_text("Edit made after freezing.")
        shutil.copytree(ROOT / "evaluator", self.root / "evaluator")
        evaluate(self.root, "baseline", True, baseline_id)
        frozen = freeze(self.root, True, baseline_id)
        manifest = read_json(frozen / "manifest.json")["conditions"]["trajectory_only"]
        self.assertEqual(manifest["files"], receipt["files"])
        self.assertEqual(manifest["evidence"], receipt["evidence"])


        with patch.dict("os.environ", {"PILOT_CHALLENGE_PATH": str(challenge)}):
            with self.assertRaisesRegex(ValueError, "uses Strict"):
                evaluate(self.root, "control", True, "challenge")
            scores = evaluate(self.root, "control", True, "challenge", version="v2")
            report = read_json(scores / "summary.json")
            self.assertEqual(report["dataset_split"], "challenge")
            self.assertEqual(report["rows"][0]["completion_breakdown"][0]["requirement"],
                             "Fixture requirement")

    def test_challenge_and_original_pin_separate_datasets(self):
        directory = self.root / ".frozen/live"
        directory.mkdir(parents=True)
        original = [{**q, "prompt": "Original " + q["prompt"]} for q in self.rows]
        challenge = [{**q, "prompt": "Challenge " + q["prompt"]} for q in self.rows]
        verify_test_dataset(self.root, original, "original")
        with self.assertRaisesRegex(ValueError, "must be distinct"):
            verify_test_dataset(self.root, challenge, "original", "challenge")
        verify_test_dataset(self.root, challenge, "challenge", "challenge")
        self.assertEqual((directory / "test_dataset_sha256").read_text(), "original")
        self.assertEqual((directory / "challenge_dataset_sha256").read_text(), "challenge")
        with self.assertRaisesRegex(ValueError, "differs from the first comparison run"):
            verify_test_dataset(self.root, challenge, "different", "challenge")
