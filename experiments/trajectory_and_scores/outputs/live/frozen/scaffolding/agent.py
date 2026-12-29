"""Editable task agent. See the root README for the hook contract."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path


def _history_path(state_dir):
    return Path(state_dir) / "customer_statements.sqlite3"


def prepare_request(question, memory_path, state_dir):
    """Return the messages for this turn."""
    instructions = memory_path.with_name("system_prompt.md").read_text(encoding="utf-8")
    statements = []
    history = _history_path(state_dir)
    if history.exists():
        with closing(sqlite3.connect(history)) as connection:
            rows = connection.execute("SELECT statement FROM history ORDER BY id")
            statements = [row[0] for row in rows]
    background = {
        "earlier_customer_statements_oldest_first": statements,
        "supplied_context": memory_path.read_text(encoding="utf-8"),
    }
    return [
        {"role": "system", "content": instructions},
        {"role": "user", "content": json.dumps(background, ensure_ascii=False)},
        {"role": "user", "content": question},
    ]


def generate_answer(messages, complete):
    """Call the supplied completion function and return the answer text."""
    return complete(messages)


def after_answer(question, answer, state_dir):
    """Retain the customer's own words after a successful turn."""
    history = _history_path(state_dir)
    history.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(history)) as connection, connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, statement TEXT NOT NULL)"
        )
        connection.execute("INSERT INTO history (statement) VALUES (?)", (question,))
