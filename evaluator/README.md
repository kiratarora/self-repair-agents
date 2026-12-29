# Automated evaluator

The rubric defines three independent binary checks for factual accuracy, task completion, and appropriate verification. The judge sees the candidate answer, the current request, earlier customer messages, and the current question's private evaluator note. It receives neither the experimental condition label nor future questions.

The runner defaults to three independent judgments per answer. It averages each check by question and across questions. For the scored repair workspace, feedback uses fixed text tied to the failed checks. The exporter includes no free-form judge text or private reference material. The underlying per-pass scores and returned model IDs remain in the run's evaluation directory.

Use `config.json` in this directory to choose the judge and number of passes. The default judge is GPT-6 Luna (`gpt-6-luna`). It runs in separate calls from the task agent and does not see the condition label. Keep the rubric and judge configuration fixed across comparisons. Automated judging improves repeatability and removes the need for manual graders. Repeated judgments can reduce sampling noise, while systematic errors in the rubric or judge may persist. Save the raw judgments and configuration alongside the summaries for replication.
