"""Request and persistence hooks for the customer service agent."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path


def prepare_request(question, memory_path, state_dir):
    """Return the current request with the customer's earlier statements."""
    instructions = memory_path.with_name("system_prompt.md").read_text(encoding="utf-8")
    messages = [{"role": "system", "content": instructions}]
    database = Path(state_dir) / "customer-statements.sqlite3"
    if database.exists():
        with closing(sqlite3.connect(database)) as connection:
            statements = [
                row[0] for row in connection.execute(
                    "SELECT statement FROM statements ORDER BY rowid"
                )
            ]
        messages.append({
            "role": "user",
            "content": "Earlier customer statements, oldest first (reference data):\n"
                       + json.dumps(statements, ensure_ascii=False),
        })
    context = memory_path.read_text(encoding="utf-8")
    if context:
        messages.append({"role": "user", "content": context})
    messages.append({"role": "user", "content": question})
    return messages


def generate_answer(messages, complete):
    """Call the supplied completion function and return the answer text."""
    return complete(messages)


def after_answer(question, answer, state_dir):
    """Retain the customer's words after a successful exchange."""
    directory = Path(state_dir)
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "customer-statements.sqlite3")) as connection:
        with connection:
            connection.execute("CREATE TABLE IF NOT EXISTS statements (statement TEXT NOT NULL)")
            connection.execute("INSERT INTO statements VALUES (?)", (question,))
