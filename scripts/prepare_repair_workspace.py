"""Export one condition's scaffold and its permitted evidence."""
import argparse
import os
from pathlib import Path
import shutil
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common import (BASELINE, REPAIRS, ROOT, canonical_condition, copy_scaffold, experiment_dir, inventory, read_json,
                            run_arguments, run_cli, run_folder, sha, write_json)


def baseline_evidence(root, dry_run, run_id):
    folder = run_folder(root, BASELINE, dry_run, run_id)
    metadata = read_json(folder / "run_metadata.json")
    if (metadata["status"] != "complete" or metadata["dry_run"] != dry_run
            or canonical_condition(metadata["condition"]) != BASELINE):
        raise ValueError("Complete the corresponding baseline run first")
    if sha((root / "dataset/baseline_questions.json").read_bytes()) != metadata["dataset_sha256"]:
        raise ValueError("Baseline dataset differs from the completed run")
    baseline = inventory(experiment_dir(root, BASELINE) / "scaffolding")
    if metadata["scaffold_files"] != baseline:
        raise ValueError("Baseline scaffold differs from the completed run")
    trajectory = folder / "trajectory.md"
    if metadata.get("trajectory_sha256") != sha(trajectory.read_bytes()):
        raise ValueError("Trajectory differs from the completed run")
    return trajectory, metadata


def workspace_path(root, condition, dry_run, workspace_parent):
    suffix = "_mock" if dry_run else ""
    path = workspace_parent.resolve() / f"repair_workspace_{condition}{suffix}"
    if path.is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError("A repair workspace must be outside the repository")
    held_out = Path(os.environ.get("PILOT_TEST_PATH") or root.parent /
                    "memory_pilot_test_questions.json").expanduser().resolve()
    if held_out.is_relative_to(path):
        raise ValueError("Move the held-out dataset outside the repair workspace")
    return path


def repair_evidence(root, condition, dry_run, trajectory, metadata, evaluation_file=None):
    if condition not in REPAIRS:
        raise ValueError("Only repair conditions receive repair evidence")
    files = {"trajectory.md": trajectory.read_bytes()}
    if condition == REPAIRS[1]:
        if evaluation_file is None:
            evaluation = trajectory.parent / "evaluation"
            report = evaluation / "judgments.json"
            evaluation_file = evaluation / "repair_feedback.json"
            if not report.is_file() or not evaluation_file.is_file():
                raise ValueError("Scored workspace pending automated evaluation")
            if (read_json(report)["status"] != "complete"
                    or read_json(evaluation_file)["trajectory_sha256"] != metadata["trajectory_sha256"]
                    or read_json(evaluation_file)["mock"] != dry_run):
                raise ValueError("Scored workspace requires matching, complete evaluation feedback")
        if not evaluation_file.is_file():
            raise ValueError("Evaluation file does not exist")
        evidence = evaluation_file.read_bytes()
        if not evidence.strip():
            raise ValueError("Evaluation file is empty")
        initial = read_json(root / "dataset/baseline_questions.json")["questions"]
        if any(row["evaluator_note"].encode() in evidence for row in initial):
            raise ValueError("Evaluation file contains private evaluator notes")
        # The evaluation format is undefined. Reject raw copies of the known
        # question schema while leaving review of other formats to the operator.
        try:
            possible_dataset = read_json(evaluation_file)
        except (ValueError, UnicodeError):
            possible_dataset = None
        if isinstance(possible_dataset, dict) and "questions" in possible_dataset:
            rows = possible_dataset["questions"]
            if isinstance(rows, list) and any(isinstance(row, dict) and
                                              "evaluator_note" in row for row in rows):
                raise ValueError("Supply evaluation results without private dataset records")
        files["evaluation_results" + evaluation_file.suffix] = evidence
    elif evaluation_file is not None:
        raise ValueError("The trajectory-only workspace accepts no evaluation file")
    return files


def export(root, condition, dry_run, run_id, workspace_parent, evaluation_file=None):
    trajectory, metadata = baseline_evidence(root, dry_run, run_id)
    evidence = repair_evidence(root, condition, dry_run, trajectory, metadata, evaluation_file)
    source = experiment_dir(root, condition) / "scaffolding"
    if inventory(source) != metadata["scaffold_files"]:
        raise ValueError("Repair workspace must start from the original scaffold")
    target = workspace_path(root, condition, dry_run, workspace_parent)
    target.mkdir(parents=False, exist_ok=False)
    try:
        copy_scaffold(source, target / "scaffolding")
        (target / "scaffolding/memory.md").write_bytes(b"")
        for name, contents in evidence.items():
            (target / name).write_bytes(contents)
        receipt = {name: sha(contents) for name, contents in evidence.items()}
        record = experiment_dir(root, condition) / "outputs" / ("mock" if dry_run else "live") / "exports" / run_id
        record.mkdir(parents=True, exist_ok=True)
        write_json(record / "evidence.json", receipt)
    except Exception:
        shutil.rmtree(target)
        raise
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", choices=REPAIRS, required=True)
    parser.add_argument("--workspace-parent", type=Path, default=ROOT.parent)
    parser.add_argument("--evaluation-file", type=Path)
    run_arguments(parser)
    args = parser.parse_args()
    print(export(ROOT, args.condition, args.dry_run, args.run_id, args.workspace_parent,
                 args.evaluation_file))


if __name__ == "__main__":
    run_cli(main)
