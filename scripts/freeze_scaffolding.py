"""Snapshot both completed repairs and the control before opening the test split."""
import argparse
import difflib
import os
from pathlib import Path
import shutil
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common import (CONDITIONS, INITIAL, ROOT, copy_scaffold, experiment_dir, inventory, read_json,
                            run_arguments, run_cli, sha, write_json)
from scripts.prepare_repair_workspace import initial_evidence, workspace_path


def frozen_path(root, dry_run):
    return root / ".frozen" / ("mock" if dry_run else "live")


def frozen_scaffold(root, condition, dry_run):
    return experiment_dir(root, condition) / "outputs" / ("mock" if dry_run else "live") / "frozen/scaffolding"


def describe_changes(original, baseline, repaired, files):
    changes, diffs = {}, []
    for name in sorted(baseline.keys() | files.keys()):
        before, after = baseline.get(name), files.get(name)
        if before == after:
            continue
        changes[name] = {
            "status": "created" if before is None else "removed" if after is None else "modified",
            "before_sha256": before, "after_sha256": after,
        }
        try:
            old = (original / name).read_text(encoding="utf-8").splitlines(True) if before else []
            new = (repaired / name).read_text(encoding="utf-8").splitlines(True) if after else []
        except UnicodeError:
            continue
        diffs.extend(difflib.unified_diff(old, new, f"original/{name}", f"frozen/{name}"))
    return changes, "".join(diffs)


def freeze(root, dry_run, run_id, workspace_parent):
    trajectory, metadata = initial_evidence(root, dry_run, run_id)
    baseline = metadata["scaffold_files"]
    original = experiment_dir(root, INITIAL) / "scaffolding"
    control = experiment_dir(root, "control") / "scaffolding"
    if inventory(control) != baseline:
        raise ValueError("Control scaffold differs from the original")
    target = frozen_path(root, dry_run)
    target.parent.mkdir(exist_ok=True)
    target.mkdir(exist_ok=False)
    imported = []
    try:
        manifest = {"initial_run_id": run_id, "trajectory_sha256": sha(trajectory.read_bytes()),
                    "config": metadata["config"], "conditions": {}}
        for condition in CONDITIONS:
            receipt = {}
            if condition == "control":
                source = control
            else:
                mode = "mock" if dry_run else "live"
                workspace = workspace_path(root, condition, dry_run, workspace_parent)
                record = experiment_dir(root, condition) / "outputs" / mode / "exports" / run_id / "evidence.json"
                receipt = read_json(record)
                expected = {"trajectory.md"} if condition == "trajectory_only" else None
                if (receipt.get("trajectory.md") != manifest["trajectory_sha256"]
                        or (expected is not None and set(receipt) != expected)
                        or (expected is None and (len(receipt) != 2 or not any(
                            name.startswith("evaluation_results") for name in receipt)))
                        or any(Path(name).name != name or sha((workspace / name).read_bytes()) != checksum
                               for name, checksum in receipt.items())):
                    raise ValueError(f"Repair evidence for {condition} differs from its export")
                source = workspace / "scaffolding"
            dest = frozen_scaffold(root, condition, dry_run)
            dest.parent.mkdir(parents=True, exist_ok=False)
            imported.append(dest.parent)
            copy_scaffold(source, dest)
            (dest / "memory.md").write_bytes(b"")
            compile((dest / "agent.py").read_bytes(), "agent.py", "exec")
            files = inventory(dest)
            changes, diff = describe_changes(original, baseline, dest, files)
            (dest.parent / "changes.diff").write_text(diff, encoding="utf-8")
            manifest["conditions"][condition] = {"files": files, "changes": changes,
                                                  "evidence": receipt}
        write_json(target / "manifest.json", manifest)
    except Exception:
        for folder in imported:
            shutil.rmtree(folder)
        shutil.rmtree(target)
        raise
    return target


def test_inputs(root, condition, config, dry_run):
    frozen = frozen_path(root, dry_run)
    manifest_path = frozen / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("Freeze all three conditions before running the comparison")
    manifest = read_json(manifest_path)
    if config != manifest["config"]:
        raise ValueError("Use the model configuration recorded at freeze")
    for name in CONDITIONS:
        if inventory(frozen_scaffold(root, name, dry_run)) != manifest["conditions"][name]["files"]:
            raise ValueError(f"Frozen scaffold changed for {name}")
    return frozen_scaffold(root, condition, dry_run), comparison_dataset(root, dry_run)


def comparison_dataset(root, dry_run):
    if dry_run:
        dataset = root / "dataset/initial_questions.json"
    elif os.getenv("PILOT_TEST_PATH"):
        dataset = Path(os.environ["PILOT_TEST_PATH"]).expanduser().resolve()
    else:
        dataset = root / "dataset/test_questions.json"
    if not dataset.is_file():
        raise ValueError("Held-out dataset missing. Set PILOT_TEST_PATH or add dataset/test_questions.json after freeze.")
    if not dry_run and any(part.startswith("repair_workspace_") for part in dataset.parts):
        raise ValueError("The held-out dataset must stay outside both repair workspaces")
    return dataset


def verify_test_dataset(root, rows, fingerprint):
    initial = read_json(root / "dataset/initial_questions.json")["questions"]
    for test, original in zip(rows, initial, strict=True):
        if test["depends_on"] != original["depends_on"] or test["prompt"] == original["prompt"]:
            raise ValueError("Test split must have matched dependencies and fresh questions")
    lock = frozen_path(root, False) / "test_dataset_sha256"
    # Publish a fully written fingerprint atomically. All comparison runs
    # must use the same bytes even if launched concurrently.
    with tempfile.NamedTemporaryFile(dir=lock.parent, mode="w") as file:
        file.write(fingerprint)
        file.flush()
        try:
            os.link(file.name, lock)
        except FileExistsError:
            pass
    if lock.read_text() != fingerprint:
        raise ValueError("The held-out dataset differs from the first comparison run")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace-parent", type=Path, default=ROOT.parent)
    run_arguments(parser)
    args = parser.parse_args()
    print(freeze(ROOT, args.dry_run, args.run_id, args.workspace_parent))


if __name__ == "__main__":
    run_cli(main)
