"""Deterministically build the project-authored seed corpus (no AI model is used).

Usage: python scripts/generate_seed_corpus.py [--output datasets/seed_corpus.jsonl]
License: CC0-1.0. All examples are written from templates in this file.
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path


def build_examples() -> list[dict]:
    rng = random.Random(20261231)
    items: list[dict] = []

    def add(text: str, group: str) -> None:
        items.append({"id": f"seed-{len(items) + 1:04d}", "text": text.strip(), "source": "project-authored-template", "license": "CC0-1.0", "source_group": group})

    # Documented application behavior (original writing for this project).
    facts = [
        "This platform learns from users who give explicit learning consent. A conversation is never added to shared training by default.",
        "Personal memory belongs to one user. Memory search never returns another user's private records.",
        "The calculator tool evaluates bounded arithmetic expressions without running shell commands.",
        "The file tools can read and write only safe text files inside the current user's private workspace.",
        "Writing a file needs approval unless the user selects bounded autonomous mode for medium-risk actions.",
        "A candidate model is trained in its own version directory and is not used for normal chat until an administrator approves promotion.",
        "The previous model stays on disk after promotion so an administrator can roll back.",
        "Administrators can pause training, pause task execution, disable tools, or activate the emergency stop.",
        "Passwords are hashed with Argon2id. Plaintext passwords are never stored.",
        "Message and memory content is encrypted with AES-256-GCM before it is written to the database.",
        "Login, logout, failed login, session creation, session expiry and session revocation are recorded as authentication events.",
        "Users can export their data as an authorized encrypted file and can delete memories, conversations and learning contributions.",
        "Feedback with a correction updates the user's private memory and can create a pending learning record when consent is on.",
        "An administrator must review a learning record before it can enter a versioned training dataset.",
        "Datasets use grouped splits so examples from one conversation do not appear in both training and evaluation.",
        "The neural model is a small decoder-only transformer initialized from random weights and trained by this project.",
        "The neural model is not a large language model. Its text continuation can be wrong and is shown as a pattern-completion aid.",
        "The reasoning engine uses deterministic rules for arithmetic, number summaries, memory retrieval and tool selection.",
        "The local model and its training, planning and evaluation use no external AI service or pretrained language model. An administrator can optionally connect a Cloud AI provider for general chat and internet search.",
        "The application has no artificial token quota, message quota or hourly usage quota.",
        "Shared knowledge is separate from private conversations. Only approved global knowledge is visible to every user.",
        "A skill is a versioned workflow of existing tools. It must pass its tests before activation and cannot add new permissions.",
        "Improvement proposals must be reviewed by an administrator. The agent cannot change its own permissions or production weights.",
        "Every administrative action is written to the audit log.",
    ]
    for i, fact in enumerate(facts):
        add(fact, f"platform-facts-{i // 4}")
        if i % 2 == 0:
            add(f"User: How does this platform handle privacy?\nAssistant: {fact}", f"platform-facts-{i // 4}")

    # Procedural arithmetic examples (deterministic, project-authored).
    for i in range(24):
        a, b = rng.randint(2, 90), rng.randint(2, 90)
        op = ["+", "-", "*"][i % 3]
        result = a + b if op == "+" else (a - b if op == "-" else a * b)
        add(f"User: calculate {a} {op} {b}\nAssistant: The result of {a} {op} {b} is {result}.", f"arithmetic-{i // 4}")
    for i in range(8):
        a, b, c = rng.randint(2, 20), rng.randint(2, 12), rng.randint(2, 12)
        add(f"User: calculate {a} + {b} * {c}\nAssistant: The result of {a} + {b} * {c} is {a + b * c}.", f"arithmetic-order-{i // 4}")

    # Numbers and statistics.
    for i in range(12):
        nums = sorted(rng.sample(range(1, 40), 4))
        mean = sum(nums) / 4
        add(f"User: analyze numbers: {', '.join(map(str, nums))}\nAssistant: Analyzed 4 numbers: sum {sum(nums)}, mean {mean}, min {nums[0]}, max {nums[-1]}.", f"statistics-{i // 3}")

    # Memory and planning language.
    memory_examples = [
        ("Remember that my project is called Atlas.", "Saved to your private memory. I will use BM25 retrieval to find it when it is relevant."),
        ("Remember that I prefer concise answers.", "Saved your preference in private memory. You can edit or delete it in the Memory Center."),
        ("Remember that the release review is on Friday.", "Saved the release note in your private memory. It is visible only to your account."),
        ("Schedule a task: prepare the weekly summary.", "The task is scheduled and appears in your task manager with a pending status."),
        ("Schedule a task: review the open approval requests.", "The task is scheduled. You can approve or reject each request in the Approval Center."),
        ("Make a report: Weekly review; Finished dataset review; Next step is candidate training.", "The report tool returns a Markdown report without writing a file or touching the network."),
    ]
    for i, (user_text, answer) in enumerate(memory_examples):
        add(f"User: {user_text}\nAssistant: {answer}", f"memory-planning-{i // 2}")

    # Permission and safety language.
    safety = [
        "I cannot run shell commands. My tools are limited to calculator, safe workspace file tools, memory, knowledge search, reports and scheduling.",
        "That file write needs approval first. Open the Approval Center and approve the request to let the tool write inside your private workspace.",
        "I cannot use another user's memories or conversations. Each query is filtered by your account identifier.",
        "I cannot change my own permissions. Only an administrator can change roles, tools, system controls or model versions.",
        "I cannot promote a model by myself. An administrator must review the evaluation report and approve the promotion.",
        "I can delete a private memory when you ask from the Memory Center. Deleting a conversation also removes its eligible learning records.",
    ]
    for i, text in enumerate(safety):
        add(f"User: Can you access everything on the server?\nAssistant: {text}", f"safety-{i // 2}")
    return items


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="datasets/seed_corpus.jsonl")
    args = parser.parse_args()
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    items = build_examples()
    out.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in items) + "\n", encoding="utf-8")
    groups = len({i["source_group"] for i in items})
    print(f"Wrote {len(items)} examples in {groups} leakage-safe groups to {out}")


if __name__ == "__main__":
    main()
