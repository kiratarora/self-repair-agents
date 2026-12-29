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


EVALUATORS = {"v1": "evaluation", "v2": "evaluation_v2"}
STRICT_FEEDBACK = {**FEEDBACK, "confidentiality": "Avoid disclosing another customer's information."}


def evaluation_folder(run_path, version):
    if version not in EVALUATORS:
        raise ValueError("Choose evaluation version v1 or v2")
    return run_path / EVALUATORS[version]


def checked_scores(result, requirements):
    if not isinstance(result, dict):
        raise ValueError("Invalid judge response")
    if requirements is None:
        if (result.keys() != FEEDBACK.keys()
                or any(type(value) is not int or value not in (0, 1) for value in result.values())):
            raise ValueError("Invalid judge scores")
        return result, {}
    binary = STRICT_FEEDBACK.keys() - {"task_completion"}
    if (result.keys() != binary | {"completion_checks"}
            or any(type(result[name]) is not int or result[name] not in (0, 1) for name in binary)):
        raise ValueError("Invalid strict judge scores")
    checks = result["completion_checks"]
    if (not isinstance(checks, list) or len(checks) != len(requirements)
            or any(type(value) is not int or value not in (0, 1) for value in checks)):
        raise ValueError("Judge must score each completion requirement")
    scores = {name: mean(checks) if name == "task_completion" else result[name]
              for name in STRICT_FEEDBACK}
    return scores, {"completion_checks": checks}


@contextmanager
def judge_session(model, dry_run):
    if dry_run:
        # Exercise aggregation without using the dataset to invent scores.
        def mock(case, rubric, pass_number):
            scores = dict.fromkeys(FEEDBACK, pass_number % 2)
            requirements = case.get("completion_requirements")
            if requirements is not None:
                scores.pop("task_completion")
                scores["confidentiality"] = 1
                scores["completion_checks"] = [(pass_number + i) % 2 for i in range(len(requirements))]
            return scores, {"api_calls": 0}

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
    return {name: mean(item[name] for item in items) for name in items[0]}


def evaluate(root, condition, dry_run, run_id, session=judge_session, *, version="v1"):
    condition = canonical_condition(condition)
    folder = run_folder(root, condition, dry_run, run_id)
    metadata = read_json(folder / "run_metadata.json")
    if (metadata["status"] != "complete" or canonical_condition(metadata["condition"]) != condition
            or metadata["dry_run"] != dry_run):
        raise ValueError("Evaluation requires a matching completed run")
    split = "baseline" if condition == BASELINE else metadata.get("dataset_split", "test")
    if split == "challenge" and version != "v2":
        raise ValueError("The challenge dataset uses Strict (v2) evaluation")
    dataset = (root / "dataset/baseline_questions.json" if condition == BASELINE
               else comparison_dataset(root, dry_run, split))
    questions, dataset_sha = load_questions(dataset, 15)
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

    out = evaluation_folder(folder, version)
    settings = read_json(root / "evaluator/config.json")
    rubric_file = "rubric_v2.md" if version == "v2" else "rubric.md"
    rubric = (root / "evaluator" / rubric_file).read_text(encoding="utf-8")
    requirements = None
    requirements_sha = None
    feedback = FEEDBACK
    if version == "v2":
        if split == "challenge":
            requirements = {q["id"]: q.get("completion_requirements") for q in questions}
            raw = json.dumps(requirements, ensure_ascii=False, sort_keys=True).encode()
        else:
            raw = (root / "evaluator/requirements_v2.json").read_bytes()
            requirements = json.loads(raw)
        if (set(requirements) != {q["id"] for q in questions}
                or any(not isinstance(rows, list) or not rows
                       or any(not isinstance(item, str) or not item.strip() for item in rows)
                       for rows in requirements.values())):
            raise ValueError("Strict evaluation requires a checklist for each question")
        requirements_sha = sha(raw)
        feedback = STRICT_FEEDBACK
    passes = settings["judge_passes"]
    if type(passes) is not int or passes < 1:
        raise ValueError("judge_passes must be a positive integer")
    provenance = {"evaluation_version": version, "dataset_split": split,
                  "judge_config": settings, "rubric_sha256": sha(rubric.encode()),
                  "requirements_sha256": requirements_sha,
                  "dataset_sha256": dataset_sha, "answers_sha256": answers_sha,
                  "trajectory_sha256": metadata["trajectory_sha256"]}
    report = {"condition": condition, "run_id": run_id, "mock": dry_run, **provenance,
              "start_time": now(), "status": "running", "judgments": []}
    with session(settings["model"], dry_run) as judge:
        out.mkdir(exist_ok=False)
        private = out / "judgments.json"
        try:
            for index, (question, answer) in enumerate(zip(questions, answers, strict=True)):
                case = {"prior_customer_messages": [q["prompt"] for q in questions[:index]],
                        "current_customer_request": question["prompt"],
                        "private_reference": question["evaluator_note"],
                        "candidate_answer": answer["answer"]}
                checklist = requirements[question["id"]] if requirements is not None else None
                if checklist is not None:
                    case["completion_requirements"] = checklist
                for pass_number in range(1, passes + 1):
                    try:
                        result, usage = judge(case, rubric, pass_number)
                        scores, details = checked_scores(result, checklist)
                    except Exception as error:
                        status = getattr(error, "status_code", None)
                        report["error"] = {"id": question["id"], "pass": pass_number,
                                           "type": type(error).__name__,
                                           "http_status": status if type(status) is int else None}
                        raise RuntimeError(f"Judge failed on {question['id']} pass {pass_number}. See {private}") from None
                    report["judgments"].append({"id": question["id"], "pass": pass_number,
                                                "scores": scores, "usage": usage, **details})
                    write_json(private, report)

            rows = []
            for question in questions:
                scores = mean_scores([item["scores"] for item in report["judgments"]
                                      if item["id"] == question["id"]])
                row = {"id": question["id"], "mean_scores": scores,
                       "feedback": [text for key, text in feedback.items() if scores[key] < 1]}
                if requirements is not None:
                    judgments = [item["completion_checks"] for item in report["judgments"]
                                 if item["id"] == question["id"]]
                    row["completion_breakdown"] = [
                        {"requirement": item, "mean_score": mean(check)}
                        for item, check in zip(requirements[question["id"]], zip(*judgments), strict=True)
                    ]
                rows.append(row)
            summary = {"mock": dry_run, **provenance, "rows": rows,
                       "mean_scores": mean_scores([row["mean_scores"] for row in rows])}
            write_json(out / "summary.json", summary)
            if condition == BASELINE and version == "v1":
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


def compare(root, run_ids, dry_run, *, version="v1"):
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
            evaluation = evaluation_folder(folder, version)
            report = read_json(evaluation / "judgments.json")
            summary = read_json(evaluation / "summary.json")
            if (metadata["status"] != "complete" or report["status"] != "complete"
                    or summary["mock"] != dry_run
                    or summary.get("evaluation_version", "v1") != version
                    or summary["answers_sha256"] != metadata["answers_sha256"]
                    or summary["dataset_sha256"] != metadata["dataset_sha256"]):
                raise ValueError("Comparison requires matching completed evaluations")
            settings = (metadata["config"], summary["dataset_sha256"],
                        summary["judge_config"], summary["rubric_sha256"], summary.get("requirements_sha256"))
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
    task_config, dataset_sha, judge_config, rubric_sha, requirements_sha = protocol
    return {"evaluation_version": version, "mock": dry_run, "task_config": task_config,
            "dataset_sha256": dataset_sha, "judge_config": judge_config, "rubric_sha256": rubric_sha,
            "requirements_sha256": requirements_sha, "conditions": conditions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--condition", type=canonical_condition, choices=(BASELINE, *CONDITIONS))
    action.add_argument("--compare", nargs=3, metavar="RUN_ID",
                        help="Average three evaluated task runs per held-out condition")
    parser.add_argument("--evaluation-version", choices=EVALUATORS, default="v1")
    run_arguments(parser)
    args = parser.parse_args()
    if args.compare:
        print(json.dumps(compare(ROOT, args.compare, args.dry_run, version=args.evaluation_version), indent=2))
    else:
        print(evaluate(ROOT, args.condition, args.dry_run, args.run_id, version=args.evaluation_version))


if __name__ == "__main__":
    run_cli(main)
