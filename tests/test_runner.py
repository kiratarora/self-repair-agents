import tempfile
import unittest
from pathlib import Path

from pilot.runner import BASE, SYSTEM, TRAIN, questions, read, run


class Window(unittest.TestCase):
    def test_exact_requests_and_files(self):
        rows = questions(TRAIN)
        history = []
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "initial"

            def capture(body):
                i = len(history)
                q = rows[i]
                expected = "\n\n".join(history[-3:] + [f"## {q['id']}\n{q['prompt']}"]) + "\n"
                self.assertEqual(body, {"model": "mock", "store": False, "messages": [
                    {"role": "system", "content": SYSTEM}, {"role": "user", "content": expected}]})
                self.assertEqual((out / "context.md").read_text(), expected)
                for future in rows[i+1:]:
                    self.assertNotIn(future["prompt"], expected)
                for row in rows:
                    self.assertNotIn(row["evaluator_note"], expected)
                trajectory = out / "trajectory.md"
                if i:
                    self.assertEqual(trajectory.read_text(), "\n\n".join(history) + "\n")
                trajectory.write_text("PRIVATE TRAJECTORY CANARY")
                answer = f"unique answer {i:02}"
                history.append(f"## {q['id']}\n{q['prompt']}\n\n### Answer\n{answer}")
                return answer, {"usage": None}

            run(TRAIN, BASE, out, "mock", True, capture)
            self.assertEqual(len(history), 15)
            self.assertEqual((out / "context.md").read_text(), "\n\n".join(history[-3:]) + "\n")
            self.assertEqual((out / "trajectory.md").read_text(), "\n\n".join(history) + "\n")
            self.assertEqual(read(out / "state.json"), {})
