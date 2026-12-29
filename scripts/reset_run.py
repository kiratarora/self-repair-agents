"""Archive a run so its identifier can be reused with fresh runtime state."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common import CONDITIONS, BASELINE, ROOT, canonical_condition, read_json, run_arguments, run_cli, run_folder


def reset(root, condition, dry_run, run_id):
    folder = run_folder(root, canonical_condition(condition), dry_run, run_id)
    if not (folder / "run_metadata.json").is_file():
        raise ValueError(f"No run at {folder}")
    if read_json(folder / "run_metadata.json")["status"] == "running":
        raise ValueError("Run may be active. Stop it before manually moving its outputs.")
    archive = folder.parent / "archive"
    archive.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return folder.rename(archive / f"{run_id}-{stamp}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", type=canonical_condition, choices=(BASELINE, *CONDITIONS), required=True)
    run_arguments(parser)
    args = parser.parse_args()
    print(reset(ROOT, args.condition, args.dry_run, args.run_id))


if __name__ == "__main__":
    run_cli(main)
