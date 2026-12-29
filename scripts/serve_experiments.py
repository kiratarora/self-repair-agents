"""Serve the experiment console on the local machine."""
import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from threading import Lock, Thread
from urllib.parse import parse_qs, urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.common import CONDITIONS, BASELINE, DEFAULT_TEST_SPLIT, ROOT, TEST_SPLITS, ensure_openai_sdk, experiment_dir, read_json, run_folder, sha
from scripts.evaluate_run import EVALUATORS, evaluation_folder
from scripts.freeze_scaffolding import comparison_dataset, frozen_path, test_inputs
from scripts.prepare_repair_workspace import baseline_evidence, repair_evidence

ALL_CONDITIONS = (BASELINE, *CONDITIONS)
ASSETS = {"/": ("index.html", "text/html"), "/results": ("index.html", "text/html"),
          "/compare": ("index.html", "text/html"),
          "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}


def optional_json(path):
    return read_json(path) if path.is_file() else {}


def failure_message(error):
    if not error:
        return None
    status = error.get("http_status")
    error_type = error.get("type")
    cause = {
        401: "OpenAI rejected the API key.",
        403: "The API key does not have access to this request.",
        429: "OpenAI reported a rate or quota limit. Check the project's usage and credits.",
    }.get(status)
    if not cause:
        cause = f"OpenAI request failed with HTTP {status}." if status else f"Run stopped with {error_type}."
    question = error.get("id")
    return f"{question}: {cause}" if question else cause


def configured_api_key(root):
    """Read a literal OPENAI_API_KEY assignment without executing .env."""
    try:
        lines = (root / ".env").read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        lines = []
    key = ""
    for line in lines:
        name, separator, value = line.strip().removeprefix("export ").partition("=")
        if separator and name.strip() == "OPENAI_API_KEY":
            try:
                parts = shlex.split(value, comments=True)
            except ValueError:
                parts = []
            key = parts[0] if len(parts) == 1 else ""
    if key:
        return "dotenv", key
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    return ("environment", key) if key else (None, "")


class Console:
    def __init__(self, root):
        self.root = root
        self.lock = Lock()
        self.jobs = {}

    def state(self, condition, split="test"):
        if condition == BASELINE:
            return None
        try:
            test_inputs(self.root, condition, read_json(self.root / "config.json"), False, split)
        except (ValueError, OSError) as error:
            return str(error)
        return None

    def read_run(self, condition, run_id, detail=False, version="v1"):
        folder = run_folder(self.root, condition, False, run_id)
        metadata = read_json(folder / "run_metadata.json")
        if metadata["dry_run"]:
            raise ValueError("The web console shows live runs only.")
        answers = optional_json(folder / "answers.json")
        ready = bool(metadata.get("answers_sha256") and metadata["status"] == "complete")
        split = "baseline" if condition == BASELINE else metadata.get("dataset_split", "test")
        evaluations = {}
        for name in EVALUATORS:
            directory = evaluation_folder(folder, name)
            judge = optional_json(directory / "judgments.json")
            summary = optional_json(directory / "summary.json") if judge.get("status") == "complete" else {}
            evaluations[name] = {
                "evaluation": judge.get("status", "unavailable" if split == "challenge" and name == "v1"
                                        else "ready" if ready else "pending"),
                "judgments": len(judge.get("judgments", [])),
                "scores": summary.get("mean_scores"),
                "evaluation_error": failure_message(judge.get("error")),
                "judge_model": summary.get("judge_config", {}).get("model"),
            }
            if detail and name == version:
                evaluations[name]["evaluation_rows"] = summary.get("rows", [])
        row = {"condition": condition, "dry": False, "id": run_id,
               "model": metadata["model"], "started": metadata["start_time"],
               "status": metadata["status"], "answers": len(answers), "dataset_split": split,
               "calls": metadata.get("api_calls", 0),
               "tokens_in": metadata.get("input_tokens", 0), "tokens_out": metadata.get("output_tokens", 0),
               "evaluation_version": version, "evaluations": evaluations, **evaluations[version]}
        errors = metadata.get("errors", [])
        row["run_error"] = failure_message(errors[-1]) if errors else None
        if detail:
            questions = []
            try:
                dataset = (self.root / "dataset/baseline_questions.json" if condition == BASELINE
                           else comparison_dataset(self.root, False, split))
                raw = dataset.read_bytes()
                if sha(raw) == metadata["dataset_sha256"]:
                    questions = [{"id": item["id"], "question": item["prompt"]}
                                 for item in json.loads(raw)["questions"]]
            except (ValueError, OSError):
                pass
            answers_by_id = {item["id"]: item["answer"] for item in answers}
            row["exchanges"] = [{**item, "answer": answers_by_id.get(item["id"])} for item in questions]
        return row

    def scored_repair_feedback(self):
        frozen = frozen_path(self.root, False)
        for filename in ("manifest.json", "trajectory_only.json", "control.json"):
            receipt = frozen / filename
            if receipt.is_file():
                run_id = read_json(receipt)["baseline_run_id"]
                break
        else:
            raise ValueError("Choose the Baseline run for the comparison first by freezing Control")
        trajectory, metadata = baseline_evidence(self.root, False, run_id)
        packet = repair_evidence(self.root, "trajectory_and_scores", False, trajectory, metadata)
        return packet["evaluation_results.json"]

    def overview(self):
        runs = []
        for condition in ALL_CONDITIONS:
            for path in (experiment_dir(self.root, condition) / "outputs/live").glob("*/run_metadata.json"):
                try:
                    runs.append(self.read_run(condition, path.parent.name))
                except (OSError, ValueError, KeyError):
                    continue
        with self.lock:
            jobs = [dict(job) for job in self.jobs.values()]
        try:
            self.scored_repair_feedback()
            feedback_available = True
        except (OSError, ValueError, KeyError):
            feedback_available = False
        return {"repair_feedback_available": feedback_available, "runs": sorted(runs, key=lambda row: row["started"], reverse=True),
                "jobs": jobs, "key_source": configured_api_key(self.root)[0],
                "task_model": read_json(self.root / "config.json")["model"],
                "judge_model": read_json(self.root / "evaluator/config.json")["model"],
                "judge_passes": read_json(self.root / "evaluator/config.json")["judge_passes"],
                "blocked": {"live": {name: self.state(name) for name in CONDITIONS},
                            "challenge": {name: self.state(name, "challenge") for name in CONDITIONS}}}

    def start(self, payload):
        condition, action = payload.get("condition"), payload.get("action")
        if payload.get("dry", False) is not False:
            raise ValueError("The web console runs live experiments only.")
        if condition not in ALL_CONDITIONS or action not in ("run", "evaluate"):
            raise ValueError("Choose a valid condition and action.")
        if payload.get("confirm_live") is not True:
            raise ValueError("Confirm use of your API credits before starting a live job.")
        key = payload["api_key"] if "api_key" in payload else configured_api_key(self.root)[1]
        if not isinstance(key, str) or len(key) > 1024 or any(not c.isprintable() for c in key):
            raise ValueError("Invalid API key field.")
        key = key.strip()
        if not key:
            raise ValueError("Enter an OpenAI API key at the top of the page.")
        run_id = payload.get("id") or datetime.now(timezone.utc).strftime("run-%Y%m%d-%H%M%S-%f")
        if not isinstance(run_id, str):
            raise ValueError("Run ID must be text.")
        folder = run_folder(self.root, condition, False, run_id)
        if action == "run":
            split = "baseline" if condition == BASELINE else payload.get("dataset_split", DEFAULT_TEST_SPLIT)
            if condition != BASELINE and split not in TEST_SPLITS:
                raise ValueError("Unknown held-out dataset")
            reason = self.state(condition, split)
            if reason:
                raise ValueError(reason)
            if folder.exists():
                raise ValueError("This run ID already exists. Choose a new ID for a new run.")
        else:
            if not (folder / "run_metadata.json").is_file():
                raise ValueError("Complete a Q&A run before evaluating.")
            version = payload.get("evaluation_version", "v1")
            if not isinstance(version, str) or version not in EVALUATORS:
                raise ValueError("Choose evaluation version v1 or v2")
            if self.read_run(condition, run_id, version=version)["evaluation"] != "ready":
                raise ValueError("This evaluation requires a completed Q&A run and no prior evaluation of this version.")
            if evaluation_folder(folder, version).exists():
                raise ValueError("This run already has an evaluation directory for that version.")
        ensure_openai_sdk()
        with self.lock:
            if any(job["status"] == "running" for job in self.jobs.values()):
                raise ValueError("Another job is running. Wait for it to finish.")
            job = {"condition": condition, "dry": False, "id": run_id, "action": action, "status": "running"}
            if action == "evaluate":
                job["evaluation_version"] = version
            else:
                job["dataset_split"] = split
            self.jobs[(condition, run_id)] = job
            Thread(target=self.execute, args=(job, key), daemon=True).start()
            return dict(job)

    def execute(self, job, key):
        status = "failed"
        try:
            script = "run_experiment.py" if job["action"] == "run" else "evaluate_run.py"
            args = [sys.executable, str(ROOT / "scripts" / script),
                    "--condition", job["condition"], "--run-id", job["id"]]
            if job["action"] == "evaluate":
                args.extend(("--evaluation-version", job["evaluation_version"]))
            elif "dataset_split" in job:
                args.extend(("--dataset", job["dataset_split"]))
            env = os.environ.copy()
            if key:
                env["OPENAI_API_KEY"] = key
            outcome = subprocess.run(args, cwd=self.root, env=env, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, check=False)
            status = "complete" if outcome.returncode == 0 else "failed"
        except OSError:
            pass
        finally:
            with self.lock:
                job["status"] = status


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # No request logs. In particular, credentials are never written to logs.

    def trusted(self):
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def respond(self, status, data, kind="application/json", filename=None):
        body = json.dumps(data).encode() if not isinstance(data, bytes) else data
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.trusted():
            return self.respond(403, {"error": "Open the console at its local URL."})
        url = urlsplit(self.path)
        try:
            if url.path in ASSETS:
                file, kind = ASSETS[url.path]
                return self.respond(200, (ROOT / "web" / file).read_bytes(), kind)
            if url.path == "/api/overview":
                return self.respond(200, self.server.console.overview())
            if url.path == "/api/repair-feedback":
                return self.respond(200, self.server.console.scored_repair_feedback(),
                                    filename="repair_feedback.json")
            if url.path == "/api/run":
                params = parse_qs(url.query)
                condition, mode, run_id = (params.get(key, [""])[0] for key in ("condition", "mode", "id"))
                if condition not in ALL_CONDITIONS or mode != "live":
                    raise ValueError("Invalid condition or mode.")
                version = params.get("evaluation_version", ["v1"])[0]
                if version not in EVALUATORS:
                    raise ValueError("Invalid evaluation version.")
                return self.respond(200, self.server.console.read_run(condition, run_id, True, version))
            self.respond(404, {"error": "Page not found."})
        except FileNotFoundError:
            self.respond(404, {"error": "Run record not found."})
        except (ValueError, KeyError):
            self.respond(400, {"error": "Invalid request or run record."})

    def do_POST(self):
        if (not self.trusted() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}"
                or self.headers.get("X-Experiment-Console") != "1"):
            return self.respond(403, {"error": "Start jobs from the local console."})
        if self.path != "/api/jobs":
            return self.respond(404, {"error": "Action not found."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192 or self.headers.get_content_type() != "application/json":
                raise ValueError("Invalid request body.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Invalid request body.")
            self.respond(202, self.server.console.start(data))
        except (ValueError, OSError) as error:
            self.respond(400, {"error": str(error)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.console = Console(ROOT)
        print(f"Experiment console: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
