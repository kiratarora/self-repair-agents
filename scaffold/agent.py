"""Editable task behavior. Use only the supplied arguments and standard library.

State is a JSON object scoped to one run. Only after_answer mutations persist.
Keep all editable code in this file. Do not perform external I/O.
"""


def prepare(context: str, state: dict) -> str:
    """Return the task input from the active Markdown context and owned state."""
    return context


def after_answer(question: str, answer: str, state: dict) -> None:
    """Update owned state in place once an answer is complete."""
