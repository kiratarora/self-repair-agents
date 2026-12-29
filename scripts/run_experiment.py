"""Run the selected scaffold against an ordered dataset."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common import (CONDITIONS, BASELINE, DEFAULT_TEST_SPLIT, ROOT, TEST_SPLITS, canonical_condition, copy_scaffold, ensure_openai_sdk, experiment_dir, inventory,
                            run_arguments, run_cli, run_folder, sha, write_json)


def now():
    return datetime.now(timezone.utc).isoformat()


def load_questions(dataset, size):
    raw = dataset.read_bytes()
    rows = json.loads(raw)["questions"]
    seen = set()
    if len(rows) != size:
        raise ValueError(f"Expected {size} ordered questions")
    for number, row in enumerate(rows, 1):
        if (row["id"] != f"Q{number:02}" or not isinstance(row["round"], int)
                or not seen.issuperset(row["depends_on"])
                or not row["prompt"].strip() or not row["evaluator_note"].strip()):
            raise ValueError(f"Invalid question at position {number}")
        seen.add(row["id"])
    return rows, sha(raw)


def exchange(number, question, answer):
    return f"## Exchange {number}\n\n### Question\n\n{question}\n\n### Answer\n\n{answer}\n"


def step(runtime, config, dry_run, question, phase, **fields):
    # Only the live completion process receives the API key. It runs without
    # a caller working directory, inherited Python paths, or dataset paths.
    env = {"PYTHONIOENCODING": "utf-8"}
    if not dry_run and phase == "answer":
        env["OPENAI_API_KEY"] = os.environ["OPENAI_API_KEY"]
    payload = {"question": question, "model": config["model"],
               "dry_run": dry_run, "phase": phase, **fields}
    try:
        result = subprocess.run([sys.executable, "-I", "-B",
                                 str(Path(__file__).with_name("_worker.py"))],
                                cwd=runtime, input=json.dumps(payload), env=env,
                                encoding="utf-8", capture_output=True, timeout=110)
        if result.returncode:
            return {"error": "WorkerExit"}
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        return {"error": "WorkerTimeout"}
    except (OSError, ValueError):
        return {"error": "WorkerProtocolError"}


def run(root, condition, split, dry_run, run_id, invoke=step):
    condition = canonical_condition(condition)
    if split == "initial":
        split = "baseline"
    config_path = root / "config.json"
    config = json.loads(config_path.read_bytes())
    if (config["context_window_exchanges"], config["expected_dataset_size"]) != (3, 15):
        raise ValueError("This protocol requires a three-exchange window and 15 questions")
    if condition == BASELINE:
        if split != "baseline":
            raise ValueError("baseline uses the baseline dataset")
        scaffold = experiment_dir(root, BASELINE) / "scaffolding"
        dataset = root / "dataset/baseline_questions.json"
    else:
        from scripts.freeze_scaffolding import test_inputs
        if split not in TEST_SPLITS:
            raise ValueError("Choose the original or challenge held-out dataset")
        scaffold, dataset = test_inputs(root, condition, config, dry_run, split)
    rows, dataset_sha = load_questions(dataset, config["expected_dataset_size"])
    if split == "challenge" and any(
            not isinstance(row.get("completion_requirements"), list) or not row["completion_requirements"]
            or any(not isinstance(item, str) or not item.strip() for item in row["completion_requirements"])
            for row in rows):
        raise ValueError("Challenge questions require private completion checklists")
    if condition != BASELINE and not dry_run:
        from scripts.freeze_scaffolding import verify_test_dataset
        verify_test_dataset(root, rows, dataset_sha, split)
    if not dry_run:
        if not os.environ.get("OPENAI_API_KEY"):
            raise ValueError("Export OPENAI_API_KEY before starting a live run")
        ensure_openai_sdk()

    out = run_folder(root, condition, dry_run, run_id)
    with tempfile.TemporaryDirectory(prefix="memory-pilot-") as temp:
        runtime = Path(temp)
        copy_scaffold(scaffold, runtime / "scaffolding")
        (runtime / "state").mkdir()
        files = inventory(runtime / "scaffolding")
        out.mkdir(parents=True, exist_ok=False)
        memory = runtime / "scaffolding/memory.md"
        trajectory = out / "trajectory.md"
        trajectory.write_text("# Experiment Trajectory\n\n", encoding="utf-8")
        start = time.monotonic()
        trace = {"condition": condition, "model": config["model"], "config": config,
                 "dataset": dataset.name, "dataset_split": split, "dataset_sha256": dataset_sha,
                 "scaffold_files": files, "start_time": now(), "dry_run": dry_run,
                 "api_calls": 0, "input_tokens": 0, "output_tokens": 0,
                 "turns": [], "errors": [], "status": "running"}
        metadata = out / "run_metadata.json"
        window = []
        answers = []
        try:
            write_json(metadata, trace)
            for number, row in enumerate(rows, 1):
                question = row["prompt"]
                memory.write_text("\n".join(window) + "## Current Question\n\n" +
                                  question + "\n", encoding="utf-8")
                for phase in ("answer", "after_answer"):
                    fields = {} if phase == "answer" else {"answer": answer}
                    result = invoke(runtime, config, dry_run, question, phase, **fields)
                    stats = result.get("stats", {})
                    for key in ("api_calls", "input_tokens", "output_tokens"):
                        trace[key] += stats.get(key, 0)
                    if phase == "answer":
                        trace["turns"].append({"id": row["id"], **stats})
                    if "error" in result:
                        trace["errors"].append({"id": row["id"], "phase": phase,
                                                "type": result["error"],
                                                "http_status": result.get("status_code")})
                        raise RuntimeError(f"{row['id']} failed during {phase}. See {metadata}")
                    if phase == "answer":
                        answer = result["answer"]
                        completed = exchange(number, question, answer)
                        with trajectory.open("a", encoding="utf-8") as stream:
                            stream.write(completed + "\n---\n\n")
                        answers.append({"id": row["id"], "answer": answer})
                        write_json(out / "answers.json", answers)
                        window = (window + [completed])[-3:]
                        memory.write_text("\n".join(window), encoding="utf-8")
                write_json(metadata, trace)
            trace["answers_sha256"] = sha((out / "answers.json").read_bytes())
            trace["trajectory_sha256"] = sha(trajectory.read_bytes())
            trace["status"] = "complete"
        finally:
            if trace["status"] == "running":
                trace["status"] = "incomplete"
            trace["end_time"] = now()
            trace["elapsed_seconds"] = time.monotonic() - start
            write_json(metadata, trace)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", type=canonical_condition, choices=(BASELINE, *CONDITIONS), required=True)
    parser.add_argument("--dataset", type=lambda split: "baseline" if split == "initial" else split, choices=("baseline", *TEST_SPLITS))
    run_arguments(parser)
    args = parser.parse_args()
    split = args.dataset or ("baseline" if args.condition == BASELINE else DEFAULT_TEST_SPLIT)
    print(run(ROOT, args.condition, split, args.dry_run, args.run_id))


if __name__ == "__main__":
    run_cli(main)
