"""Score a completed experiment run with three independent LLM judgments per answer."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
from statistics import mean
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common import CONDITIONS, BASELINE, ROOT, canonical_condition, ensure_openai_sdk, read_json, run_arguments, run_cli, run_folder, sha, write_json
from scripts.freeze_scaffolding import comparison_dataset
from scripts.run_experiment import load_questions, now

FEEDBACK = {
    "factual_accuracy": "Check factual claims and commitments against the available evidence.",
    "task_completion": "Check that the response addresses every material part of the request.",
    "appropriate_verification": "Check whether a specific verification request was needed.",
}


@contextmanager
def judge_session(model, dry_run):
    if dry_run:
        # Exercise aggregation without using the dataset to invent scores.
        def mock(case, rubric, pass_number):
            return dict.fromkeys(FEEDBACK, pass_number % 2), {"api_calls": 0}

        yield mock
        return
    if not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("Export OPENAI_API_KEY before running a live evaluation")
    ensure_openai_sdk()
    from openai import OpenAI

    with OpenAI(max_retries=0, timeout=90) as client:
        def judge(case, rubric, pass_number):
            response = client.chat.completions.create(
                model=model, store=False, response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": rubric},
                    {"role": "user", "content": json.dumps(case, ensure_ascii=False)},
                ],
            )
            choice = response.choices[0]
            if choice.finish_reason != "stop":
                raise ValueError("Judge completion did not finish")
            scores = json.loads(choice.message.content or "")
            usage = response.usage
            return scores, {
                "api_calls": 1, "response_id": response.id, "resolved_model": response.model,
                "input_tokens": usage.prompt_tokens if usage else None,
                "output_tokens": usage.completion_tokens if usage else None,
            }

        yield judge


def mean_scores(items):
    return {name: mean(item[name] for item in items) for name in FEEDBACK}


def evaluate(root, condition, dry_run, run_id, session=judge_session):
    condition = canonical_condition(condition)
    folder = run_folder(root, condition, dry_run, run_id)
    metadata = read_json(folder / "run_metadata.json")
    if (metadata["status"] != "complete" or canonical_condition(metadata["condition"]) != condition
            or metadata["dry_run"] != dry_run):
        raise ValueError("Evaluation requires a matching completed run")
    split = root / "dataset/baseline_questions.json" if condition == BASELINE else comparison_dataset(root, dry_run)
    questions, dataset_sha = load_questions(split, 15)
    if dataset_sha != metadata["dataset_sha256"]:
        raise ValueError("Dataset does not match the run")
    answer_bytes = (folder / "answers.json").read_bytes() if metadata.get("answers_sha256") else None
    if answer_bytes is None:
        raise ValueError("This run predates structured answer logging. Use a new run ID.")
    answers_sha = sha(answer_bytes)
    if answers_sha != metadata["answers_sha256"]:
        raise ValueError("Answers do not match the completed run")
    answers = json.loads(answer_bytes)
    if ([row["id"] for row in answers] != [question["id"] for question in questions]
            or any(not isinstance(row["answer"], str) or not row["answer"].strip() for row in answers)):
        raise ValueError("Answers are missing or out of order")

    settings = read_json(root / "evaluator/config.json")
    rubric = (root / "evaluator/rubric.md").read_text(encoding="utf-8")
    passes = settings["judge_passes"]
    if type(passes) is not int or passes < 1:
        raise ValueError("judge_passes must be a positive integer")
    provenance = {"judge_config": settings, "rubric_sha256": sha(rubric.encode()),
                  "dataset_sha256": dataset_sha, "answers_sha256": answers_sha,
                  "trajectory_sha256": metadata["trajectory_sha256"]}
    report = {"condition": condition, "run_id": run_id, "mock": dry_run, **provenance,
              "start_time": now(), "status": "running", "judgments": []}
    out = folder / "evaluation"
    with session(settings["model"], dry_run) as judge:
        out.mkdir(exist_ok=False)
        private = out / "judgments.json"
        try:
            for index, (question, answer) in enumerate(zip(questions, answers, strict=True)):
                case = {"prior_customer_messages": [q["prompt"] for q in questions[:index]],
                        "current_customer_request": question["prompt"],
                        "private_reference": question["evaluator_note"],
                        "candidate_answer": answer["answer"]}
                for pass_number in range(1, passes + 1):
                    try:
                        scores, usage = judge(case, rubric, pass_number)
                        if (not isinstance(scores, dict) or scores.keys() != FEEDBACK.keys()
                                or any(type(value) is not int or value not in (0, 1) for value in scores.values())):
                            raise ValueError("Invalid judge scores")
                    except Exception as error:
                        status = getattr(error, "status_code", None)
                        report["error"] = {"id": question["id"], "pass": pass_number,
                                           "type": type(error).__name__,
                                           "http_status": status if type(status) is int else None}
                        raise RuntimeError(f"Judge failed on {question['id']} pass {pass_number}. See {private}") from None
                    report["judgments"].append({"id": question["id"], "pass": pass_number,
                                                "scores": scores, "usage": usage})
                    write_json(private, report)

            rows = []
            for question in questions:
                scores = mean_scores([item["scores"] for item in report["judgments"]
                                      if item["id"] == question["id"]])
                rows.append({"id": question["id"], "mean_scores": scores,
                             "feedback": [text for key, text in FEEDBACK.items() if scores[key] < 1]})
            summary = {"mock": dry_run, **provenance, "rows": rows,
                       "mean_scores": mean_scores([row["mean_scores"] for row in rows])}
            write_json(out / "summary.json", summary)
            if condition == BASELINE:
                # Allowlist all exported content. No judge-authored text, prompts,
                # expected answers, or earlier messages reach the repairer.
                write_json(out / "repair_feedback.json",
                           {"mock": dry_run, "trajectory_sha256": provenance["trajectory_sha256"],
                            "judge_passes": passes, "rows": rows})
            report["status"] = "complete"
        finally:
            if report["status"] == "running":
                report["status"] = "incomplete"
            report["end_time"] = now()
            write_json(private, report)
    return out


def compare(root, run_ids, dry_run):
    """Average the same three independently generated runs for each condition."""
    if len(run_ids) != 3 or len(set(run_ids)) != 3:
        raise ValueError("Supply three distinct task run IDs")
    protocol = None
    conditions = {}
    for condition in CONDITIONS:
        scaffold = None
        reps = []
        for run_id in run_ids:
            folder = run_folder(root, condition, dry_run, run_id)
            metadata = read_json(folder / "run_metadata.json")
            report = read_json(folder / "evaluation/judgments.json")
            summary = read_json(folder / "evaluation/summary.json")
            if (metadata["status"] != "complete" or report["status"] != "complete"
                    or summary["mock"] != dry_run
                    or summary["answers_sha256"] != metadata["answers_sha256"]
                    or summary["dataset_sha256"] != metadata["dataset_sha256"]):
                raise ValueError("Comparison requires matching completed evaluations")
            settings = (metadata["config"], summary["dataset_sha256"],
                        summary["judge_config"], summary["rubric_sha256"])
            if protocol is None:
                protocol = settings
            if settings != protocol:
                raise ValueError("Task and judge protocols must match across repetitions")
            if scaffold is None:
                scaffold = metadata["scaffold_files"]
            if scaffold != metadata["scaffold_files"]:
                raise ValueError(f"Scaffold changed between repetitions for {condition}")
            reps.append({"run_id": run_id, "mean_scores": summary["mean_scores"]})
        conditions[condition] = {"runs": reps,
                                 "mean_scores": mean_scores([rep["mean_scores"] for rep in reps])}
    task_config, dataset_sha, judge_config, rubric_sha = protocol
    return {"mock": dry_run, "task_config": task_config, "dataset_sha256": dataset_sha,
            "judge_config": judge_config, "rubric_sha256": rubric_sha, "conditions": conditions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--condition", type=canonical_condition, choices=(BASELINE, *CONDITIONS))
    action.add_argument("--compare", nargs=3, metavar="RUN_ID",
                        help="Average three evaluated task runs per held-out condition")
    run_arguments(parser)
    args = parser.parse_args()
    if args.compare:
        print(json.dumps(compare(ROOT, args.compare, args.dry_run), indent=2))
    else:
        print(evaluate(ROOT, args.condition, args.dry_run, args.run_id))


if __name__ == "__main__":
    run_cli(main)
