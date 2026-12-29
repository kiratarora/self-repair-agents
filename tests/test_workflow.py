import tempfile
import unittest
from pathlib import Path

from pilot.__main__ import BRANCHES, freeze, fresh, prepare, review
from pilot.runner import BASE, TRAIN, read, run, write


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.initial = self.root / "initial"
        run(TRAIN, BASE, self.initial, "offline", True)
        self.work = self.root / "workspaces"

    def test_review_and_exports(self):
        review(self.initial, TRAIN)
        prepare(self.root)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), list(BRANCHES[:2]))
        only = self.work / "trajectory_only"
        self.assertEqual({str(p.relative_to(only)) for p in only.rglob("*") if p.is_file()},
                         {"scaffold/agent.py", "trajectory.md"})
        self.assertEqual((only / "trajectory.md").read_bytes(),
                         (self.initial / "trajectory.md").read_bytes())
        self.assertFalse((self.work / "control/trajectory.md").exists())
        with self.assertRaises(SystemExit):
            review(self.initial, TRAIN)
        with self.assertRaises(SystemExit):
            freeze(self.root)
        with self.assertRaises(SystemExit):
            fresh(self.root, True)

    def test_frozen_code_and_clean_state(self):
        # Exercise execution independently of the human review gate, with no ratings.
        prepare(self.root)
        folder = self.work / "trajectory_scores/scaffold"
        folder.mkdir(parents=True)
        edited = folder / "agent.py"
        edited.write_text("""def prepare(context, state):
    return str(state.get('counter', 0)) + context
def after_answer(question, answer, state):
    state['counter'] = state.get('counter', 0) + 1
""")
        write(folder / "state.json", {"counter": 500})
        inputs = []
        def capture(payload):
            inputs.append(payload["messages"][1]["content"])
            return "placeholder", {}
        run(TRAIN, edited, self.root / "probe", "offline", True, capture)
        self.assertTrue(inputs[0].startswith("0## Q01"))
        self.assertTrue(inputs[-1].startswith("14## Q12"))
        freeze(self.root)
        edited.write_text("raise RuntimeError")
        fresh(self.root, True)
        for name in BRANCHES:
            out = self.root / "fresh" / name
            self.assertEqual(len(read(out / "usage.json")), 15)
            self.assertEqual(read(out / "state.json"),
                             {"counter": 15} if name == "trajectory_scores" else {})
        (self.root / "frozen/control/agent.py").write_text("pass")
        with self.assertRaises(SystemExit):
            fresh(self.root, True)
