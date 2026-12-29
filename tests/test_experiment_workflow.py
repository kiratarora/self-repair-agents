from pathlib import Path
from unittest.mock import patch

from scripts.common import CONDITIONS, inventory, read_json
from scripts.freeze_scaffolding import freeze, frozen_scaffold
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
        initial = run(self.root, "initial_run", "initial", True, run_id)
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
        self.assertEqual((scored / "trajectory.md").read_bytes(), (initial / "trajectory.md").read_bytes())
        self.assertEqual((scored / "evaluation_results.txt").read_bytes(), evidence.read_bytes())

        edits = only / "scaffolding"
        self.assertEqual(inventory(edits), inventory(scored / "scaffolding"))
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
        scored_agent = scored / "scaffolding/agent.py"
        self.assertNotEqual((edits / "agent.py").read_bytes(), scored_agent.read_bytes())
        (edits / "memory.md").write_text("OLD WORKSPACE CONTENT")
        frozen = freeze(self.root, True, run_id, self.parent)
        manifest = read_json(frozen / "manifest.json")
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
            out = run(self.root, "initial_run", "initial", True, "archive-check")
        first = (out / "trajectory.md").read_bytes()
        with self.assertRaises(FileExistsError):
            run(self.root, "initial_run", "initial", True, "archive-check")
        saved = reset(self.root, "initial_run", True, "archive-check")
        self.assertEqual((saved / "trajectory.md").read_bytes(), first)
        self.assertFalse(out.exists())
