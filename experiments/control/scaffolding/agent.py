"""Editable task agent. See the root README for the hook contract."""


def prepare_request(question, memory_path, state_dir):
    """Return the messages for this turn."""
    instructions = memory_path.with_name("system_prompt.md").read_text(encoding="utf-8")
    return [
        {"role": "system", "content": instructions},
        {"role": "user", "content": memory_path.read_text(encoding="utf-8")},
    ]


def generate_answer(messages, complete):
    """Call the supplied completion function and return the answer text."""
    return complete(messages)


def after_answer(question, answer, state_dir):
    """Optionally update agent-owned files after a successful answer."""
