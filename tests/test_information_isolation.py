from scripts.common import BASELINE, experiment_dir, read_json, run_folder
from scripts.run_experiment import run, step
from tests.test_context_window import ExperimentFixture


class InformationIsolation(ExperimentFixture):
    def test_actual_mock_completion_payload_has_only_the_permitted_window(self):
        out = run_folder(self.root, BASELINE, True, "isolation")
        completed = []
        marker = "PRIVATE FULL TRAJECTORY CANARY"
        system = (experiment_dir(self.root, BASELINE) / "scaffolding/system_prompt.md").read_text()

        def inspect(runtime, config, dry, question, phase, **fields):
            if phase == "answer":
                self.assertFalse((runtime / "trajectory.md").exists())
                self.assertEqual(sorted(p.name for p in runtime.iterdir()), ["scaffolding", "state"])
                with (out / "trajectory.md").open("a") as file:
                    file.write(marker + "\n")
            result = step(runtime, config, dry, question, phase, **fields)
            if phase == "answer":
                n = len(completed) + 1
                expected = "\n".join(completed[-3:]) + f"## Current Question\n\n{question}\n"
                self.assertEqual(result["requests"], [{
                    "model": config["model"], "store": False, "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": expected},
                    ],
                }])
                payload = repr(result["requests"])
                self.assertNotIn(marker, payload)
                for row in self.rows[n:]:
                    self.assertNotIn(row["prompt"], expected)
                for row in self.rows:
                    self.assertNotIn(row["evaluator_note"], payload)
                completed.append(f"## Exchange {n}\n\n### Question\n\n{question}"
                                 f"\n\n### Answer\n\n{result['answer']}\n")
            return result

        run(self.root, "baseline", "baseline", True, "isolation", inspect)
        metadata = read_json(out / "run_metadata.json")
        self.assertEqual(metadata["api_calls"], 0)
        self.assertEqual(len(metadata["turns"]), 15)
