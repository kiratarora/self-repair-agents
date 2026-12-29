"""Initialize independent copies or verify the existing original scaffolds."""
import argparse
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common import CONDITIONS, BASELINE, ROOT, copy_scaffold, experiment_dir, inventory, run_cli


def prepare(root):
    original = experiment_dir(root, BASELINE) / "scaffolding"
    baseline = inventory(original)
    for condition in CONDITIONS:
        target = experiment_dir(root, condition) / "scaffolding"
        if target.exists():
            if inventory(target) != baseline:
                raise ValueError(f"{condition} differs from the original. Existing files preserved.")
        else:
            copy_scaffold(original, target)


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    prepare(ROOT)
    print("Independent baseline scaffolds are ready.")


if __name__ == "__main__":
    run_cli(main)
