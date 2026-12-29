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

from scripts.common import (CONDITIONS, BASELINE, REPAIRS, ROOT, TEST_SPLITS, copy_scaffold, experiment_dir, inventory, read_json,
                            run_arguments, run_cli, sha, write_json)
from scripts.prepare_repair_workspace import baseline_evidence, repair_evidence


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


def evidence_hashes(root, condition, dry_run, trajectory, metadata):
    return {name: sha(contents) for name, contents in
            repair_evidence(root, condition, dry_run, trajectory, metadata).items()}


def snapshot_repair(root, condition, dry_run, metadata, evidence):
    source = experiment_dir(root, condition) / "scaffolding"
    original = experiment_dir(root, BASELINE) / "scaffolding"
    dest = frozen_scaffold(root, condition, dry_run)
    dest.parent.mkdir(parents=True, exist_ok=False)
    try:
        copy_scaffold(source, dest)
        (dest / "memory.md").write_bytes(b"")
        compile((dest / "agent.py").read_bytes(), "agent.py", "exec")
        files = inventory(dest)
        changes, diff = describe_changes(original, metadata["scaffold_files"], dest, files)
        (dest.parent / "changes.diff").write_text(diff, encoding="utf-8")
        return {"files": files, "changes": changes, "evidence": evidence}
    except Exception:
        shutil.rmtree(dest.parent)
        raise


def checked_snapshot(root, condition, dry_run, files):
    snapshot = frozen_scaffold(root, condition, dry_run)
    if inventory(snapshot) != files:
        raise ValueError(f"Frozen scaffold changed for {condition}")
    return snapshot


def freeze_trajectory_only(root, dry_run, run_id):
    trajectory, metadata = baseline_evidence(root, dry_run, run_id)
    target = frozen_path(root, dry_run)
    target.mkdir(parents=True, exist_ok=True)
    if (target / "manifest.json").exists():
        raise ValueError("The comparison conditions are already frozen")
    receipt_path = target / "trajectory_only.json"
    if receipt_path.exists():
        raise ValueError("Trajectory only is already frozen")
    control_path = target / "control.json"
    if control_path.is_file() and read_json(control_path)["baseline_run_id"] != run_id:
        raise ValueError("Use the same baseline run that was recorded for Control")

    condition = REPAIRS[0]
    evidence = evidence_hashes(root, condition, dry_run, trajectory, metadata)
    record = snapshot_repair(root, condition, dry_run, metadata, evidence)
    try:
        write_json(receipt_path, {**record, "baseline_run_id": run_id, "config": metadata["config"]})
    except Exception:
        shutil.rmtree(frozen_scaffold(root, condition, dry_run).parent)
        raise
    return receipt_path


def freeze(root, dry_run, run_id):
    trajectory, metadata = baseline_evidence(root, dry_run, run_id)
    target = frozen_path(root, dry_run)
    target.mkdir(parents=True, exist_ok=True)
    if (target / "manifest.json").exists():
        raise ValueError("The comparison conditions are already frozen")
    evidence = {condition: evidence_hashes(root, condition, dry_run, trajectory, metadata)
                for condition in REPAIRS}
    imported = []
    try:
        manifest = {"baseline_run_id": run_id, "trajectory_sha256": sha(trajectory.read_bytes()),
                    "config": metadata["config"], "conditions": {}}
        for condition in REPAIRS:
            receipt_path = target / f"{condition}.json"
            if receipt_path.is_file():
                receipt = read_json(receipt_path)
                if (receipt["baseline_run_id"] != run_id or receipt["config"] != metadata["config"]
                        or receipt["evidence"] != evidence[condition]):
                    raise ValueError(f"Existing {condition} snapshot was frozen against different evidence")
                checked_snapshot(root, condition, dry_run, receipt["files"])
                record = {key: receipt[key] for key in ("files", "changes", "evidence")}
            else:
                record = snapshot_repair(root, condition, dry_run, metadata, evidence[condition])
                imported.append(frozen_scaffold(root, condition, dry_run).parent)
            manifest["conditions"][condition] = record
        control = freeze_control(root, dry_run, run_id)
        manifest["conditions"]["control"] = {"files": control["files"], "changes": {}, "evidence": {}}
        write_json(target / "manifest.json", manifest)
    except Exception:
        for folder in imported:
            shutil.rmtree(folder)
        raise
    return target


def test_inputs(root, condition, config, dry_run, split="test"):
    frozen = frozen_path(root, dry_run)
    manifest_path = frozen / "manifest.json"
    if not manifest_path.is_file():
        if split == "challenge":
            raise ValueError("Freeze both repairs before opening the challenge dataset")
        if condition == REPAIRS[1]:
            raise ValueError("Freeze both repairs before running this condition")
        receipt_path = frozen / f"{condition}.json"
        if not receipt_path.is_file():
            label = "Control" if condition == "control" else "Trajectory only"
            raise ValueError(f"Freeze {label} against a completed baseline run first")
        receipt = read_json(receipt_path)
        if receipt["config"] != config:
            raise ValueError("Use the model configuration recorded at freeze")
        scaffold = checked_snapshot(root, condition, dry_run, receipt["files"])
        return scaffold, comparison_dataset(root, dry_run, split)
    manifest = read_json(manifest_path)
    if config != manifest["config"]:
        raise ValueError("Use the model configuration recorded at freeze")
    for name in CONDITIONS:
        checked_snapshot(root, name, dry_run, manifest["conditions"][name]["files"])
    return frozen_scaffold(root, condition, dry_run), comparison_dataset(root, dry_run, split)


def comparison_dataset(root, dry_run, split="test"):
    if split not in TEST_SPLITS:
        raise ValueError("Unknown held-out dataset")
    if split == "challenge":
        if not frozen_path(root, dry_run).joinpath("manifest.json").is_file():
            raise ValueError("Freeze both repairs before opening the challenge dataset")
        override = os.getenv("PILOT_CHALLENGE_PATH")
        published = root / "dataset/challenge_questions.json"
        external = root.parent / "memory_pilot_challenge_questions.json"
        dataset = Path(override).expanduser() if override else published if published.is_file() else external
    elif dry_run:
        dataset = root / "dataset/baseline_questions.json"
    elif os.getenv("PILOT_TEST_PATH"):
        dataset = Path(os.environ["PILOT_TEST_PATH"]).expanduser().resolve()
    else:
        published = root / "dataset/test_questions.json"
        external = root.parent / "memory_pilot_test_questions.json"
        dataset = published if published.is_file() else external
    dataset = dataset.resolve()
    if not dataset.is_file():
        setting = "PILOT_CHALLENGE_PATH" if split == "challenge" else "PILOT_TEST_PATH"
        raise ValueError(f"Held-out dataset missing. Set {setting} to the matching file.")
    if not dry_run:
        if any(part.startswith("repair_workspace_") for part in dataset.parts):
            raise ValueError("The held-out dataset must stay outside both repair workspaces")
        if dataset.is_relative_to(root.resolve()) and not (frozen_path(root, False) / "manifest.json").is_file():
            raise ValueError("Keep the held-out dataset outside the repository until both repairs are frozen")
    return dataset


def verify_test_dataset(root, rows, fingerprint, split="test"):
    initial = read_json(root / "dataset/baseline_questions.json")["questions"]
    for test, original in zip(rows, initial, strict=True):
        if test["prompt"] == original["prompt"]:
            raise ValueError("The held-out split must use fresh questions")
        if split == "test" and test["depends_on"] != original["depends_on"]:
            raise ValueError("The original held-out split must preserve matched dependencies")
    filename = "challenge_dataset_sha256" if split == "challenge" else "test_dataset_sha256"
    lock = frozen_path(root, False) / filename
    other_name = "test_dataset_sha256" if split == "challenge" else "challenge_dataset_sha256"
    other = lock.with_name(other_name)
    if other.is_file() and other.read_text() == fingerprint:
        raise ValueError("The original and challenge datasets must be distinct")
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--control-only", action="store_true",
                      help="Unlock Control using the completed baseline run")
    mode.add_argument("--trajectory-only", action="store_true",
                      help="Freeze and unlock only the trajectory-only repair")
    run_arguments(parser)
    args = parser.parse_args()
    if args.control_only:
        freeze_control(ROOT, args.dry_run, args.run_id)
        print(frozen_path(ROOT, args.dry_run) / "control.json")
    elif args.trajectory_only:
        print(freeze_trajectory_only(ROOT, args.dry_run, args.run_id))
    else:
        print(freeze(ROOT, args.dry_run, args.run_id))


if __name__ == "__main__":
    run_cli(main)
