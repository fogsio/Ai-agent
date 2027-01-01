"""Deterministic local tool implementations. No shell or unrestricted file access exists here."""
from __future__ import annotations

import ast
import json
import math
import operator
import statistics
from pathlib import Path

from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.memory.service import create_memory, search_knowledge, search_memories
from backend.models import Task, User
from backend.tasks.service import add_task_event, create_task

ALLOWED_SUFFIXES = {".txt", ".md", ".json", ".csv", ".log"}
MAX_FILE_BYTES = 100_000

_BIN_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {"sqrt": math.sqrt, "abs": abs, "round": round}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_node(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 12 or abs(left) > 1_000_000):
            raise ValueError("Exponent is limited to prevent excessive computation")
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and len(node.args) == 1 and not node.keywords:
        return _FUNCS[node.func.id](_eval_node(node.args[0]))
    raise ValueError("Only numbers and arithmetic operators are allowed")


def tool_calculator(db: Session, user: User, args: dict, ctx: dict) -> dict:
    expression = str(args.get("expression", "")).strip().replace("^", "**")
    if not expression or len(expression) > 200:
        raise ValueError("Expression is empty or too long")
    tree = ast.parse(expression, mode="eval")
    value = _eval_node(tree)
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise ValueError("Expression did not produce a finite number")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return {"expression": expression, "result": value}


def tool_data_analyze(db: Session, user: User, args: dict, ctx: dict) -> dict:
    raw = args.get("numbers")
    if raw is None and isinstance(args.get("text"), str):
        raw = [float(x) for x in args["text"].replace(",", " ").split()]
    if not isinstance(raw, list) or not raw:
        raise ValueError("Provide a non-empty list of numbers")
    numbers = [float(x) for x in raw if isinstance(x, (int, float)) and not isinstance(x, bool)]
    if not numbers or len(numbers) != len(raw):
        raise ValueError("All values must be numbers")
    if len(numbers) > 10000:
        raise ValueError("At most 10000 numbers are allowed per request")
    return {
        "count": len(numbers), "sum": round(sum(numbers), 6), "mean": round(statistics.mean(numbers), 6),
        "median": round(statistics.median(numbers), 6), "min": min(numbers), "max": max(numbers),
        "stdev": round(statistics.stdev(numbers), 6) if len(numbers) > 1 else 0.0,
    }


def _workspace_path(user: User, relative: str) -> tuple[Path, str]:
    root = (get_settings().workspace_dir / user.id).resolve()
    root.mkdir(parents=True, exist_ok=True)
    cleaned = (relative or "").strip().replace("\\", "/").lstrip("/")
    if not cleaned or any(part in {"..", ""} for part in cleaned.split("/")) and ".." in cleaned.split("/"):
        raise ValueError("Invalid workspace path")
    candidate = (root / cleaned).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError("Path escapes the approved workspace")
    if candidate.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError("Only .txt, .md, .json, .csv and .log files are allowed")
    return candidate, cleaned


def tool_file_write(db: Session, user: User, args: dict, ctx: dict) -> dict:
    path, cleaned = _workspace_path(user, str(args.get("path", "")))
    content = str(args.get("content", ""))
    data = content.encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("File content exceeds 100 KB limit")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"path": cleaned, "bytes_written": len(data), "location": "private user workspace"}


def tool_file_read(db: Session, user: User, args: dict, ctx: dict) -> dict:
    path, cleaned = _workspace_path(user, str(args.get("path", "")))
    if not path.exists() or not path.is_file():
        raise ValueError("File does not exist in your workspace")
    data = path.read_bytes()
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("File exceeds 100 KB read limit")
    return {"path": cleaned, "content": data.decode("utf-8", errors="replace"), "bytes": len(data)}


def tool_document_inspect(db: Session, user: User, args: dict, ctx: dict) -> dict:
    result = tool_file_read(db, user, args, ctx)
    text = result["content"]
    return {
        "path": result["path"], "characters": len(text), "words": len(text.split()),
        "lines": len(text.splitlines()), "preview": text[:600],
    }


def tool_memory_write(db: Session, user: User, args: dict, ctx: dict) -> dict:
    if not user.preferences.get("memory_enabled", True):
        raise ValueError("Personal memory is disabled in your settings")
    content = str(args.get("content", "")).strip()
    mem, created = create_memory(db, user.id, content, source="assistant_tool", memory_type=str(args.get("memory_type", "semantic")))
    return {"memory_id": mem.id, "created": created, "content": content}


def tool_memory_search(db: Session, user: User, args: dict, ctx: dict) -> dict:
    results = search_memories(db, user.id, str(args.get("query", "")), limit=5)
    return {"query": args.get("query", ""), "results": results, "count": len(results)}


def tool_knowledge_search(db: Session, user: User, args: dict, ctx: dict) -> dict:
    results = search_knowledge(db, user.id, str(args.get("query", "")), limit=5)
    return {"query": args.get("query", ""), "results": results, "count": len(results)}


def tool_report_generate(db: Session, user: User, args: dict, ctx: dict) -> dict:
    title = str(args.get("title", "Report")).strip()[:160] or "Report"
    sections = args.get("sections") or []
    if isinstance(sections, str):
        sections = [sections]
    if not isinstance(sections, list):
        raise ValueError("sections must be a list")
    lines = [f"# {title}", ""]
    for section in sections[:30]:
        lines.append(str(section).strip())
        lines.append("")
    return {"title": title, "markdown": "\n".join(lines).strip(), "section_count": len(sections)}


def tool_schedule_task(db: Session, user: User, args: dict, ctx: dict) -> dict:
    goal = str(args.get("goal", "")).strip()
    if not goal:
        raise ValueError("Task goal is required")
    task = create_task(
        db, user.id, goal,
        {"steps": [{"step": 1, "action": "scheduled", "tool": None, "note": str(args.get("note", "Scheduled by the assistant"))}], "requires_approval": False},
        conversation_id=ctx.get("conversation_id"), status="pending",
    )
    add_task_event(db, task, "scheduled", str(args.get("note", "Scheduled for later review")))
    return {"scheduled_task_id": task.id, "goal": goal, "status": "pending"}


BUILTIN_HANDLERS = {
    "tool_calculator": tool_calculator,
    "tool_data_analyze": tool_data_analyze,
    "tool_file_write": tool_file_write,
    "tool_file_read": tool_file_read,
    "tool_document_inspect": tool_document_inspect,
    "tool_memory_write": tool_memory_write,
    "tool_memory_search": tool_memory_search,
    "tool_knowledge_search": tool_knowledge_search,
    "tool_report_generate": tool_report_generate,
    "tool_schedule_task": tool_schedule_task,
}


def json_safe(value):
    return json.loads(json.dumps(value, default=str))
