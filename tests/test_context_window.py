import json
from pathlib import Path
import shutil
import tempfile
import unittest

from scripts.common import BASELINE, ROOT, experiment_dir
from scripts.run_experiment import run, step


class ExperimentFixture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.parent = Path(directory.name)
        self.root = self.parent / "repo"
        self.root.mkdir()
        shutil.copyfile(ROOT / "config.json", self.root / "config.json")
        shutil.copytree(ROOT / "dataset", self.root / "dataset",
                        ignore=shutil.ignore_patterns("test_questions.json"))
        shutil.copytree(experiment_dir(ROOT, BASELINE) / "scaffolding",
                        experiment_dir(self.root, BASELINE) / "scaffolding")
        self.dataset = json.loads((self.root / "dataset/baseline_questions.json").read_bytes())
        self.rows = self.dataset["questions"]


class ContextWindow(ExperimentFixture):
    def test_rolling_file_and_complete_trajectory(self):
        observed = []

        def invoke(runtime, config, dry, question, phase, **fields):
            content = (runtime / "scaffolding/memory.md").read_text()
            if phase == "answer":
                n = len(observed) + 1
                self.assertEqual(question, self.rows[n - 1]["prompt"])
                self.assertEqual(content.count("## Exchange "), min(3, n - 1))
                self.assertEqual(content.count("## Current Question"), 1)
                for j in range(1, n):
                    self.assertEqual(f"## Exchange {j}\n" in content, n - j <= 3)
                observed.append(question)
            else:
                n = len(observed)
                self.assertIn(f"## Exchange {n}\n", content)
                self.assertIn(fields["answer"], content)
                self.assertNotIn("## Current Question", content)
                self.assertLessEqual(content.count("## Exchange "), 3)
            return step(runtime, config, dry, question, phase, **fields)

        out = run(self.root, "baseline", "baseline", True, "window", invoke)
        self.assertEqual(observed, [row["prompt"] for row in self.rows])
        trajectory = (out / "trajectory.md").read_text()
        self.assertEqual(trajectory.count("## Exchange "), 15)
        self.assertEqual(trajectory.count("MOCK RESPONSE"), 15)
