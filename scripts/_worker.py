"""Run one scaffold turn with a restricted input and clean working directory."""
from contextlib import redirect_stdout
import importlib.util
import json
import os
from pathlib import Path
import sys


def turn(data):
    scaffold = Path.cwd() / "scaffolding"
    memory = scaffold / "memory.md"
    state = Path.cwd() / "state"
    sys.path.insert(0, str(scaffold))
    spec = importlib.util.spec_from_file_location("agent", scaffold / "agent.py")
    agent = importlib.util.module_from_spec(spec)
    stats = {"api_calls": 0}
    requests = []
    used = False

    def complete(messages):
        nonlocal used
        if used:
            raise ValueError("Only one completion per question is allowed")
        used = True
        payload = {"model": data["model"], "messages": messages, "store": False}
        if data["dry_run"]:
            requests.append(payload)
            return "MOCK RESPONSE — infrastructure check only."
        from openai import OpenAI

        with OpenAI(api_key=os.environ["OPENAI_API_KEY"], max_retries=0, timeout=90) as client:
            stats["api_calls"] += 1
            response = client.chat.completions.create(**payload)
        stats["resolved_model"] = response.model
        if response.usage:
            stats["input_tokens"] = response.usage.prompt_tokens
            stats["output_tokens"] = response.usage.completion_tokens
        choice = response.choices[0]
        if choice.finish_reason != "stop":
            raise ValueError("Completion did not finish")
        return choice.message.content

    try:
        spec.loader.exec_module(agent)
        if data["phase"] == "answer":
            messages = agent.prepare_request(data["question"], memory, state)
            answer = agent.generate_answer(messages, complete)
            if not used or not isinstance(answer, str) or not answer.strip():
                raise ValueError("Expected one completion and a nonempty answer")
            return {"answer": answer, "stats": stats, "requests": requests}
        agent.after_answer(data["question"], data["answer"], state)
        return {"stats": stats}
    except Exception as error:
        status = getattr(error, "status_code", None)
        return {"stats": stats, "error": type(error).__name__,
                "status_code": status if type(status) is int else None}


if __name__ == "__main__":
    with open(os.devnull, "w") as sink, redirect_stdout(sink):
        result = turn(json.load(sys.stdin))
    print(json.dumps(result, ensure_ascii=False))
