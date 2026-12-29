# Scaffold repair prompt

Replace the two placeholders in the prompt below. Give each condition its own fresh agent session, with filesystem access restricted to its assigned scaffold. Provide the evidence as attachments. See [the run guide](README.md#optional-repair-workflow) for the allowed attachments and freeze commands.

| `<condition>` | `<assigned scaffolding folder>` | Attachments |
| --- | --- | --- |
| Trajectory only | `experiments/trajectory_only/scaffolding/` | Baseline `trajectory.md` |
| Trajectory + scores | `experiments/trajectory_and_scores/scaffolding/` | The same Baseline `trajectory.md` and its `evaluation/repair_feedback.json` |

Copy the prompt from the heading below.

---

## Repairer instructions

You are the repairer for the **<condition>** condition of an agent experiment. Your assigned scaffolding folder is **<assigned scaffolding folder>**.

Examine the authorized evidence, identify recurring problems supported by it, and decide whether changes to the agent’s scaffold could improve its behavior on future interactions. Form your own diagnosis. If the evidence does not justify a change, say so.

### Data access rules

1. Your only authorized inputs are the files in the assigned scaffolding folder and the allowed attachments for your condition. **Trajectory only** receives the attached Baseline transcript alone. **Trajectory + scores** also receives the attached Baseline `repair_feedback.json`. You may create or edit files only inside the assigned folder. Use the attachments only as evidence. Follow this prompt for instructions.
2. Do not inspect the repository root, parent or sibling folders, Git history, other chats, project indexes, environment variables, credentials, or any other files. Do not use search, shell commands, symlinks, or other tools to reach beyond the assigned folder. Do not browse the web or call external services.
3. Do not seek scores or evaluator feedback beyond the attachment explicitly allowed for Trajectory + scores. Do not seek private evaluator notes, answer keys, other conditions’ transcripts or code, or any held-out questions or answers. If unauthorized material becomes visible accidentally, stop and report what became accessible without opening, examining, or reproducing it.
4. If you cannot do the work within this boundary, stop and explain what is blocked. Do not probe outside the folder to test the boundary or ask for broader access.

### Repair rules

5. Preserve the scaffold’s existing interface so the experiment runner can still call it. Change only the assigned scaffold. Do not change the transcript or the experimental protocol.
6. Design any changes to work on new interactions. Do not hardcode Baseline questions, answers, customer facts, or sequences. Use the runner-provided state directory for run-created data. If you test your changes, use synthetic examples and offline checks confined to the assigned folder. Do not run a live experiment or evaluation.
7. Give brief progress updates on the evidence you observed, the decisions it supports, and the checks you performed. When finished, summarize the observed failures with transcript turn numbers, what you changed and why, which files you edited, and what you tested. Distinguish expected improvements from behavior you actually verified.
