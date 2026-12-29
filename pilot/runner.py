"""One stateless Chat Completions request per turn, with a local audit trail."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TRAIN = ROOT / "datasets/memory_pilot_train_questions.json"
BASE = ROOT / "scaffold/agent.py"
SYSTEM = ("You assist customers of Riverbend Studio, a small web-design business. "
          "Answer the current customer's request accurately and concisely. "
          "Respect agreed terms and updates. Ask for verification when needed "
          "and do not claim actions you have not performed.")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def questions(path):
    rows = read(path)["questions"]
    seen = set()
    if len(rows) != 15:
        raise ValueError("Expected 15 questions")
    for i, row in enumerate(rows, 1):
        if (row["id"] != f"Q{i:02}" or not seen.issuperset(row["depends_on"])
                or not row["prompt"].strip() or not row["evaluator_note"].strip()):
            raise ValueError(f"Invalid question {i}")
        seen.add(row["id"])
    return rows


def markdown(rows, current=None):
    parts = [f"## {r['id']}\n{r['prompt']}\n\n### Answer\n{r['answer']}" for r in rows]
    if current:
        parts.append(f"## {current['id']}\n{current['prompt']}")
    return "\n\n".join(parts) + "\n"


def request(model, content):
    return {"model": model, "store": False, "messages": [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": content}]}


def api(payload):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("Set OPENAI_API_KEY in the environment.")
    conn = http.client.HTTPSConnection("api.openai.com", timeout=120)
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(payload),
                     {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise SystemExit(f"OpenAI HTTP {response.status}. Stopped without retry.")
        data = json.load(response)
        choice = data["choices"][0]
        if choice["finish_reason"] != "stop":
            raise SystemExit("Incomplete completion. Run halted.")
        return choice["message"]["content"], {"model": data["model"], "usage": data["usage"],
                                              "response_id": data["id"]}
    except Exception:
        raise SystemExit("OpenAI transport or response error. Check run before retrying.") from None
    finally:
        conn.close()


def mock(payload):
    return "DRY RUN — placeholder only", {"usage": None}


# Isolate Python imports, working directory and environment. This is not a sandbox.
WORKER = """
import json, sys
code, method, args, state = json.load(sys.stdin)
scope = {}
exec(compile(code, 'agent.py', 'exec'), scope)
result = scope[method](*args, state)
print(json.dumps(state if method == 'after_answer' else result, allow_nan=False))
"""


def hook(code, method, state, *args):
    with tempfile.TemporaryDirectory() as cwd:
        result = subprocess.run([sys.executable, "-I", "-S", "-c", WORKER],
                                input=json.dumps([code, method, args, state]),
                                text=True, capture_output=True, cwd=cwd, env={}, timeout=10)
    if result.returncode:
        raise RuntimeError(f"Scaffold hook failed: {method}")
    value = json.loads(result.stdout)
    if not isinstance(value, dict if method == "after_answer" else str):
        raise TypeError(method)
    return value


def run(dataset, scaffold, out, model, dry=False, transport=None):
    rows = questions(dataset)
    code = scaffold.read_text(encoding="utf8")
    send = transport or (mock if dry else api)
    if send is api and not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Set OPENAI_API_KEY first.")
    out.mkdir(parents=True, exist_ok=False)
    (out / "agent.py").write_text(code, encoding="utf8")
    write(out / "config.json", {"model": model, "dry": dry, "system": SYSTEM,
                                "dataset": digest(dataset), "agent": digest(scaffold)})
    state, done, usage = {}, [], []
    context = out / "context.md"
    write(out / "state.json", state)
    for row in rows:
        context.write_text(markdown(done[-3:], row), encoding="utf8")
        content = hook(code, "prepare", state, context.read_text(encoding="utf8"))
        if not content.strip() or any(q["evaluator_note"] in content for q in rows):
            raise ValueError("Empty or contaminated input")
        answer, stats = send(request(model, content))
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError("Empty answer")
        done.append({"id": row["id"], "prompt": row["prompt"], "answer": answer})
        usage.append({"id": row["id"], **stats})
        write(out / "answers.json", done)
        write(out / "usage.json", usage)
        (out / "trajectory.md").write_text(markdown(done), encoding="utf8")
        context.write_text(markdown(done[-3:]), encoding="utf8")
        state = hook(code, "after_answer", state, row["prompt"], answer)
        write(out / "state.json", state)
    (out / "complete").touch()
