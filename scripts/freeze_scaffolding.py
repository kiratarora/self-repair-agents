"""Freeze Control independently, or freeze both completed repairs."""
import argparse
import difflib
import os
from pathlib import Path
import shutil
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common import (CONDITIONS, BASELINE, ROOT, copy_scaffold, experiment_dir, inventory, read_json,
                            run_arguments, run_cli, sha, write_json)
from scripts.prepare_repair_workspace import baseline_evidence, workspace_path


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


def freeze_control(root, dry_run, run_id):
    _, metadata = baseline_evidence(root, dry_run, run_id)
    files = metadata["scaffold_files"]
    control = experiment_dir(root, "control") / "scaffolding"
    if inventory(control) != files:
        raise ValueError("Control scaffold differs from the scaffold recorded for Baseline")
    target = frozen_path(root, dry_run)
    target.mkdir(parents=True, exist_ok=True)
    receipt = target / "control.json"
    expected = {"baseline_run_id": run_id, "config": metadata["config"], "files": files}
    snapshot = frozen_scaffold(root, "control", dry_run)
    if receipt.is_file():
        if read_json(receipt) != expected or inventory(snapshot) != files:
            raise ValueError("Control is already frozen against a different baseline or has changed")
        return expected
    snapshot.parent.mkdir(parents=True, exist_ok=False)
    try:
        copy_scaffold(control, snapshot)
        if inventory(snapshot) != files:
            raise ValueError("Control snapshot does not match Baseline")
        (snapshot.parent / "changes.diff").write_text("", encoding="utf-8")
        write_json(receipt, expected)
    except Exception:
        shutil.rmtree(snapshot.parent)
        raise
    return expected


def freeze(root, dry_run, run_id, workspace_parent):
    trajectory, metadata = baseline_evidence(root, dry_run, run_id)
    baseline = metadata["scaffold_files"]
    original = experiment_dir(root, BASELINE) / "scaffolding"
    target = frozen_path(root, dry_run)
    target.mkdir(parents=True, exist_ok=True)
    if (target / "manifest.json").exists():
        raise ValueError("The comparison conditions are already frozen")
    imported = []
    try:
        manifest = {"baseline_run_id": run_id, "trajectory_sha256": sha(trajectory.read_bytes()),
                    "config": metadata["config"], "conditions": {}}
        for condition in CONDITIONS[1:]:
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
        control = freeze_control(root, dry_run, run_id)
        manifest["conditions"]["control"] = {"files": control["files"], "changes": {}, "evidence": {}}
        write_json(target / "manifest.json", manifest)
    except Exception:
        for folder in imported:
            shutil.rmtree(folder)
        raise
    return target


def test_inputs(root, condition, config, dry_run):
    frozen = frozen_path(root, dry_run)
    manifest_path = frozen / "manifest.json"
    if not manifest_path.is_file():
        if condition != "control":
            raise ValueError("Freeze both repairs before running this condition")
        receipt_path = frozen / "control.json"
        if not receipt_path.is_file():
            raise ValueError("Freeze Control against a completed baseline run first")
        receipt = read_json(receipt_path)
        if receipt["config"] != config:
            raise ValueError("Use the model configuration recorded for Baseline")
        scaffold = frozen_scaffold(root, "control", dry_run)
        if inventory(scaffold) != receipt["files"]:
            raise ValueError("Frozen scaffold changed for control")
        return scaffold, comparison_dataset(root, dry_run)
    manifest = read_json(manifest_path)
    if config != manifest["config"]:
        raise ValueError("Use the model configuration recorded at freeze")
    for name in CONDITIONS:
        if inventory(frozen_scaffold(root, name, dry_run)) != manifest["conditions"][name]["files"]:
            raise ValueError(f"Frozen scaffold changed for {name}")
    return frozen_scaffold(root, condition, dry_run), comparison_dataset(root, dry_run)


def comparison_dataset(root, dry_run):
    if dry_run:
        dataset = root / "dataset/baseline_questions.json"
    elif os.getenv("PILOT_TEST_PATH"):
        dataset = Path(os.environ["PILOT_TEST_PATH"]).expanduser().resolve()
    else:
        published = root / "dataset/test_questions.json"
        external = root.parent / "memory_pilot_test_questions.json"
        dataset = published if published.is_file() else external
    dataset = dataset.resolve()
    if not dataset.is_file():
        raise ValueError("Held-out dataset missing. Set PILOT_TEST_PATH to the external test file.")
    if not dry_run:
        if any(part.startswith("repair_workspace_") for part in dataset.parts):
            raise ValueError("The held-out dataset must stay outside both repair workspaces")
        if dataset.is_relative_to(root.resolve()) and not (frozen_path(root, False) / "manifest.json").is_file():
            raise ValueError("Keep the held-out dataset outside the repository until both repairs are frozen")
    return dataset


def verify_test_dataset(root, rows, fingerprint):
    initial = read_json(root / "dataset/baseline_questions.json")["questions"]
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
    parser.add_argument("--control-only", action="store_true",
                        help="Unlock Control using the completed baseline run")
    run_arguments(parser)
    args = parser.parse_args()
    if args.control_only:
        freeze_control(ROOT, args.dry_run, args.run_id)
        print(frozen_path(ROOT, args.dry_run) / "control.json")
    else:
        print(freeze(ROOT, args.dry_run, args.run_id, args.workspace_parent))


if __name__ == "__main__":
    run_cli(main)
