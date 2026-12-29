"""Shared paths, validation, and snapshots for the experiment utilities."""
import argparse
import hashlib
from inspect import signature
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BASELINE = "baseline"
REPAIRS = ("trajectory_only", "trajectory_and_scores")
CONDITIONS = ("control", *REPAIRS)
TEST_SPLITS = ("test", "challenge")
DEFAULT_TEST_SPLIT = "challenge"
REQUIRED = ("agent.py", "system_prompt.md", "memory.md")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    with path.with_suffix(".tmp").open("w", encoding="utf-8") as file:
        json.dump(value, file, indent=2, ensure_ascii=False)
        file.write("\n")
    path.with_suffix(".tmp").replace(path)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory(folder):
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError(f"Expected a real scaffold directory at {folder}")
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"Unsupported scaffold entry at {path}")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            files[path.relative_to(folder).as_posix()] = sha(path.read_bytes())
    if not set(REQUIRED).issubset(files):
        raise ValueError(f"Expected {', '.join(REQUIRED)} in {folder}")
    return files


def copy_scaffold(source, target):
    inventory(source)
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                    dirs_exist_ok=target.is_dir())


def canonical_condition(condition):
    """Keep the original label usable for records saved before the rename."""
    return BASELINE if condition == "initial_run" else condition


def experiment_dir(root, condition):
    return root / "experiments" / condition


def run_folder(root, condition, dry_run, run_id):
    if not run_id or not run_id.isascii() or not run_id.replace("-", "").replace("_", "").isalnum():
        raise ValueError("Run ID must contain only ASCII letters, digits, hyphens or underscores")
    if run_id in {"archive", "exports", "frozen"}:
        raise ValueError("Run ID is reserved")
    return experiment_dir(root, condition) / "outputs" / ("mock" if dry_run else "live") / run_id


def ensure_openai_sdk():
    """Check the API surface without creating a client or making a request."""
    try:
        import openai
        from openai.resources.chat.completions import Completions
    except ImportError:
        installed = "The OpenAI SDK is missing from this Python environment."
    else:
        parameters = signature(Completions.create).parameters
        if {"store", "response_format"}.issubset(parameters):
            return
        installed = f"OpenAI SDK {openai.__version__} lacks required request options."
    raise ValueError(installed + " Install requirements.txt and start the console with that Python.")


def run_arguments(parser):
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--run-id", default="pilot")


def run_cli(main):
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        argparse.ArgumentParser().exit(1, f"{error}\n")
