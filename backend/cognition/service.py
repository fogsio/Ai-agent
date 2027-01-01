"""Transparent cognitive pipeline. Deterministic tools, neural completion and memory are clearly separated."""
from __future__ import annotations

import json
import re
import threading

from sqlalchemy.orm import Session

from backend.cognition import cloud_ai as cloud_ai_service
from backend.core.crypto import get_crypto
from backend.learning.model_service import get_active_model
from backend.learning.service import (
    choose_strategy,
    has_learning_consent,
    record_experience,
    strategy_stats,
    upsert_learning_record,
)
from backend.models import Conversation, Feedback, Message, Skill, Task, User
from backend.memory.service import create_memory, search_knowledge, search_memories
from backend.tasks.service import add_task_event, create_task, set_task_progress
from backend.tools.service import execute_tool
from intelligence.inference.engine import NeuralEngine
from intelligence.model_registry.registry import active_engine

_SLOT_POOL_LOCK = threading.Lock()
_SLOT_POOL: dict[int, threading.BoundedSemaphore] = {}
_INFERENCE_WAITING = 0


def _slots_for(limit: int) -> threading.BoundedSemaphore:
    """Return a semaphore for the configured concurrency limit (infrastructure control, not a quota)."""
    with _SLOT_POOL_LOCK:
        sem = _SLOT_POOL.get(limit)
        if sem is None:
            sem = threading.BoundedSemaphore(limit)
            _SLOT_POOL[limit] = sem
        return sem


def interpret_goal(goal: str) -> dict:
    text = goal.strip()
    low = text.lower()
    if not text:
        return {"intent": "clarify", "tool": None, "args": {}, "summary": "The goal is empty."}
    m = re.match(r"^(?:please\s+)?remember(?:\s+that)?\s+(.+)$", text, re.I | re.S)
    if m:
        return {"intent": "remember", "tool": "memory_write", "args": {"content": m.group(1).strip()}, "summary": "Save a user-requested fact to private memory."}
    m = re.match(r"^schedule\s+(?:a\s+)?task\s*:?\s*(.+)$", text, re.I | re.S)
    if m:
        return {"intent": "schedule_task", "tool": "schedule_task", "args": {"goal": m.group(1).strip(), "note": "Created from a chat goal."}, "summary": "Create a pending task owned by the user."}
    m = re.match(r"^(?:make|generate|create)\s+(?:a\s+)?report\s*(?::|about|on|titled)?\s*(.*)$", text, re.I | re.S)
    if m:
        body = m.group(1).strip()
        parts = [p.strip() for p in re.split(r";|\n", body) if p.strip()]
        title = parts[0][:120] if parts else "Report"
        sections = parts[1:] if len(parts) > 1 else [f"Goal: {text}"]
        return {"intent": "report", "tool": "report_generate", "args": {"title": title, "sections": sections}, "summary": "Generate a Markdown report without writing a file."}
    m = re.match(r"^(?:write|save)\s+(?:a\s+)?file\s+([A-Za-z0-9_./-]+)\s+(?:with content|containing|:)\s*(.+)$", text, re.I | re.S)
    if m:
        return {"intent": "write_file", "tool": "file_write", "args": {"path": m.group(1), "content": m.group(2).strip()}, "summary": "Write a file in the private workspace (approval may be required)."}
    m = re.match(r"^(?:inspect|describe)\s+(?:the\s+)?(?:document|file)\s+([A-Za-z0-9_./-]+)\s*$", text, re.I)
    if m:
        return {"intent": "inspect_document", "tool": "document_inspect", "args": {"path": m.group(1)}, "summary": "Inspect a document in the private workspace."}
    m = re.match(r"^(?:read|open|show)\s+(?:the\s+)?(?:file\s+)?([A-Za-z0-9_./-]+\.(?:txt|md|json|csv|log))\s*$", text, re.I)
    if m:
        return {"intent": "read_file", "tool": "file_read", "args": {"path": m.group(1)}, "summary": "Read a file from the private workspace."}
    m = re.match(r"^(?:calculate|compute|evaluate|what\s+is|what's)\s+(.+?)[?.!]*$", text, re.I | re.S)
    if m:
        expr = m.group(1).strip()
        if re.fullmatch(r"[0-9\s+\-*/().^%]+|(?:sqrt|abs|round|sin|cos|tan|min|max|[0-9\s+\-*/().^%])+", expr) and any(ch.isdigit() for ch in expr) and re.search(r"[+\-*/%^]", expr):
            return {"intent": "calculate", "tool": "calculator", "args": {"expression": expr}, "summary": "Evaluate the arithmetic expression with the deterministic calculator."}
        if re.fullmatch(r"[0-9.\s,]+", expr) and len(re.findall(r"\d+(?:\.\d+)?", expr)) >= 2:
            nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", expr)]
            return {"intent": "analyze_numbers", "tool": "data_analyze", "args": {"numbers": nums}, "summary": "Summarize the numeric values."}
    m = re.match(r"^(?:analy[sz]e|summari[sz]e|statistics\s+for)\s+(?:these\s+|the\s+)?(?:numbers?|values?)\s*:?\s*(.+)$", text, re.I | re.S)
    if m:
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", m.group(1))]
        if nums:
            return {"intent": "analyze_numbers", "tool": "data_analyze", "args": {"numbers": nums}, "summary": "Compute descriptive statistics for the numbers."}
    m = re.search(r"(?:search|look\s+up|find)\s+(?:my\s+)?(?:knowledge|facts?)\s+(?:about|for|on)?\s*(.*)$", text, re.I)
    if m:
        return {"intent": "knowledge_search", "tool": "knowledge_search", "args": {"query": m.group(1).strip() or text}, "summary": "Search approved shared knowledge and the user's own knowledge."}
    m = re.search(r"(?:search|find|recall)\s+(?:my\s+)?memor(?:y|ies)\s+(?:about|for|of|on)?\s*(.*)$", text, re.I)
    if m or re.match(r"^what do you remember(?: about)?\s*", low):
        query = m.group(1).strip() if m else re.sub(r"^what do you remember(?: about)?\s*", "", text, flags=re.I).strip()
        return {"intent": "memory_search", "tool": "memory_search", "args": {"query": query or text}, "summary": "Search the user's private memory with BM25 ranking."}
    return {"intent": "conversation", "tool": None, "args": {}, "summary": "No deterministic tool matched. Use memory, approved knowledge and the local neural model, and state uncertainty."}


def _try_neural(engine: NeuralEngine | None, prompt: str, db: Session | None = None) -> tuple[dict | None, str | None]:
    global _INFERENCE_WAITING
    if engine is None:
        return None, "No trained model is active."
    limit, queue_limit = 2, 100
    if db is not None:
        try:
            from backend.core.controls import get_control

            limit = max(1, min(16, int(get_control(db, "max_concurrent_inference") or 2)))
            queue_limit = max(1, int(get_control(db, "queue_limit") or 100))
        except Exception:
            pass  # fall back to safe defaults if controls cannot be read
    sem = _slots_for(limit)
    acquired = sem.acquire(blocking=False)
    if not acquired:
        with _SLOT_POOL_LOCK:
            if _INFERENCE_WAITING >= queue_limit:
                return None, "The inference queue is full. Try again shortly; the deterministic result is still available."
            _INFERENCE_WAITING += 1
        try:
            acquired = sem.acquire(timeout=5)
        finally:
            with _SLOT_POOL_LOCK:
                _INFERENCE_WAITING -= 1
    if not acquired:
        return None, "Inference is temporarily busy. The deterministic result is still available."
    try:
        return engine.generate(prompt=prompt, max_new_tokens=28, temperature=0.7, top_k=25), None
    except Exception as exc:
        return None, f"Neural completion was unavailable: {exc}"
    finally:
        sem.release()


def _conversation_history(db: Session, conversation_id: str | None, goal: str, limit: int = 20) -> list[dict]:
    """Recent decrypted turns for the Cloud AI model, excluding the current user message."""
    if not conversation_id:
        return []
    rows = (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(limit + 1)
        .all()
    )
    rows = list(reversed(rows))
    crypto = get_crypto()
    items: list[dict] = []
    for msg in rows:
        if msg.role not in {"user", "assistant"}:
            continue
        try:
            content = crypto.decrypt(msg.content_enc)
        except Exception:
            continue
        items.append({"role": msg.role, "content": content[:6000]})
    if items and items[-1]["role"] == "user" and items[-1]["content"].strip() == goal.strip():
        items.pop()
    while items and items[0]["role"] != "user":
        items.pop(0)
    kept: list[dict] = []
    total = 0
    for item in reversed(items):
        cost = len(item["content"]) + 16
        if kept and total + cost > 24000:
            break
        kept.append(item)
        total += cost
    kept.reverse()
    while kept and kept[0]["role"] != "user":
        kept.pop(0)
    return kept


def _tool_answer(tool: str, result: dict) -> str:
    if "error" in result and tool is not None:
        return f"The **{tool}** tool could not complete: {result['error']}"
    if tool == "calculator":
        return f"The result of `{result.get('expression')}` is **{result.get('result')}**."
    if tool == "data_analyze":
        return (
            f"Analyzed **{result.get('count')}** numbers: sum **{result.get('sum')}**, mean **{result.get('mean')}**, "
            f"median **{result.get('median')}**, min **{result.get('min')}**, max **{result.get('max')}**, "
            f"sample standard deviation **{result.get('stdev')}**."
        )
    if tool == "memory_write":
        return f"Saved to your private memory: \"{result.get('content')}\"." if result.get("created") else f"That is already in your private memory: \"{result.get('content')}\"."
    if tool == "memory_search":
        items = result.get("results") or []
        if not items:
            return "I found no matching entry in your private memory."
        return "I found these entries in your private memory:\n" + "\n".join(f"- {m['content']} _(type: {m['memory_type']}, score: {m['score']})_" for m in items)
    if tool == "knowledge_search":
        items = result.get("results") or []
        if not items:
            return "I found no matching entry in approved knowledge."
        return "Approved knowledge results:\n" + "\n".join(f"- {k['content']} _(source: {k['source']}, status: {k['verification_status']})_" for k in items)
    if tool == "file_write":
        return f"Wrote **{result.get('bytes_written')} bytes** to `{result.get('path')}` in your private workspace."
    if tool == "file_read":
        return f"Contents of `{result.get('path')}`:\n\n```\n{result.get('content')}\n```"
    if tool == "document_inspect":
        return f"Document `{result.get('path')}` has **{result.get('lines')} lines**, **{result.get('words')} words**, and **{result.get('characters')} characters**.\n\nPreview:\n```\n{result.get('preview')}\n```"
    if tool == "report_generate":
        return result.get("markdown", "")
    if tool == "schedule_task":
        return f"Scheduled task `{result.get('scheduled_task_id')}` for later: \"{result.get('goal')}\". You can review it in the Task Manager."
    return json.dumps(result, default=str)


def find_skill(db: Session, goal: str) -> dict | None:
    """Match an enabled skill by trigger phrase. Returns {id, version, input} without executing."""
    low = goal.lower()
    skills = db.query(Skill).filter(Skill.enabled.is_(True), Skill.approved.is_(True)).all()
    from backend.models import SkillVersion

    matches = []
    for skill in skills:
        sv = db.query(SkillVersion).filter_by(skill_id=skill.id, version=skill.current_version, active=True).first()
        if not sv:
            continue
        triggers = (sv.definition or {}).get("triggers", []) if isinstance(sv.definition, dict) else []
        for trigger in triggers:
            if trigger and trigger.lower() in low:
                matches.append((len(trigger), skill, sv, trigger))
    if not matches:
        return None
    matches.sort(key=lambda x: x[0], reverse=True)
    _, skill, sv, trigger = matches[0]
    if skill.name == "calculate_expression":
        interp = interpret_goal(goal)
        if interp["intent"] == "calculate":
            return {"id": skill.id, "name": skill.name, "version": sv.version, "input": interp["args"]["expression"]}
        return None
    if skill.name == "summarize_numbers":
        interp = interpret_goal(goal)
        if interp["intent"] == "analyze_numbers":
            return {"id": skill.id, "name": skill.name, "version": sv.version, "input": interp["args"]["numbers"]}
        return None
    if skill.name == "make_report":
        interp = interpret_goal(goal)
        if interp["intent"] == "report":
            return {"id": skill.id, "name": skill.name, "version": sv.version, "input": {"title": interp["args"]["title"], "sections": interp["args"]["sections"]}}
    return None


def run_cognition(db: Session, user: User, goal: str, conversation_id: str | None = None) -> dict:
    """Run interpret -> retrieve -> plan -> permission check -> execute -> evaluate."""
    interp = interpret_goal(goal)
    style = choose_strategy(db, user.id, "chat_style", ["concise", "detailed"])
    active = get_active_model(db)
    engine = active_engine(active.checkpoint_location) if active else None
    memories = search_memories(db, user.id, goal, limit=4)
    knowledge = search_knowledge(db, user.id, goal, limit=3)

    tool = interp.get("tool")
    args = interp.get("args") or {}
    plan_steps = [
        {"step": 1, "action": "interpret", "method": "deterministic intent rules", "result": interp["intent"]},
        {"step": 2, "action": "retrieve_memory", "method": "BM25 over decrypted private memory and approved knowledge", "result": f"{len(memories)} memories, {len(knowledge)} knowledge records"},
    ]
    if tool:
        plan_steps.append({"step": 3, "action": "check_permissions", "method": "execution-layer permission and approval policy", "tool": tool, "result": "checked on execution"})
        plan_steps.append({"step": 4, "action": "execute_tool", "tool": tool, "arguments": args, "result": "pending"})
    else:
        plan_steps.append({"step": 3, "action": "compose_response", "method": "retrieved evidence, Cloud AI or local neural continuation", "result": "pending"})
    plan = {"goal": goal, "intent": interp["intent"], "steps": plan_steps, "reasoning_type": "symbolic+tool" if tool else "symbolic+memory+neural", "requires_approval": False}
    task = create_task(db, user.id, goal, plan, conversation_id=conversation_id, status="running")
    add_task_event(db, task, "plan_created", f"Intent: {interp['intent']}; style: {style}")
    set_task_progress(db, task, 0.25)
    db.commit()

    answer = ""
    tool_outcome = None
    approval_id = None
    neural = None
    neural_note = None
    cloud_result = None
    cloud_error = None
    cloud_cfg = None
    confidence = 0.35
    status = "completed"

    if tool:
        try:
            tool_outcome = execute_tool(db, user, tool, args, task=task, conversation_id=conversation_id)
            plan_steps[-1]["result"] = tool_outcome["status"]
            plan["steps"] = plan_steps
            task.plan = plan
            if tool_outcome["status"] == "awaiting_approval":
                approval_id = tool_outcome.get("approval_id")
                status = "awaiting_approval"
                confidence = 0.95
                answer = (
                    f"This action needs your approval before it runs: **{tool}**. "
                    f"Open the Approval Center and approve request `{approval_id}` to continue."
                )
                if style == "detailed":
                    answer += f"\n\nReason: the tool `{tool}` has side effects or your autonomy level requires explicit approval."
            elif tool_outcome["status"] == "completed":
                result = tool_outcome.get("result") or {}
                answer = _tool_answer(tool, result)
                confidence = 0.98
            else:
                result = tool_outcome.get("result") or {}
                answer = _tool_answer(tool, {"error": result.get("error", "Unknown tool error")})
                confidence = 0.2
                status = "failed"
        except PermissionError as exc:
            status = "failed"
            answer = f"I cannot run that action: {exc.message if hasattr(exc, 'message') else exc}"
            confidence = 0.99
            plan["steps"][-1]["result"] = "blocked by permission layer"
            task.plan = plan
            task.status = "failed"
            task.error = str(exc)
            add_task_event(db, task, "permission_denied", str(exc))
            db.commit()
        except Exception as exc:
            status = "failed"
            answer = f"I could not run that action: {exc}"
            task.status = "failed"
            task.error = str(exc)
            add_task_event(db, task, "failed", str(exc))
            db.commit()
        if style == "detailed" and status != "awaiting_approval":
            answer += "\n\n_How this was produced: deterministic intent interpretation, BM25 memory retrieval, and the selected local tool. No external AI service was used._"
    else:
        cloud_cfg = cloud_ai_service.resolve_config(db)
        if cloud_cfg.usable:
            history = _conversation_history(db, conversation_id, goal)
            messages = [*history, {"role": "user", "content": goal}]
            system_prompt = cloud_ai_service.build_system_prompt(
                style, memories, knowledge, web_search=cloud_cfg.web_search_effective
            )
            try:
                cloud_result = cloud_ai_service.generate_reply(db, messages, system_prompt, config=cloud_cfg)
            except cloud_ai_service.CloudAIError as exc:
                cloud_error = str(exc)
        if cloud_result is not None:
            answer = cloud_result.text
            confidence = 0.86 if cloud_result.web_search_enabled else 0.8
            plan_steps[-1] = {
                "step": 3, "action": "compose_response",
                "method": f"Cloud AI ({cloud_result.provider}/{cloud_result.model})" + (" with web search" if cloud_result.web_search_enabled else ""),
                "result": "completed", "sources": len(cloud_result.sources),
            }
            plan["steps"] = plan_steps
            plan["reasoning_type"] = "cloud_ai+web" if cloud_result.web_search_used else "cloud_ai"
            task.plan = plan
            add_task_event(db, task, "cloud_ai_used", f"{cloud_result.provider}/{cloud_result.model}; web_search={cloud_result.web_search_enabled}")
        else:
            memory_lines = [f"- {m['content']}" for m in memories]
            knowledge_lines = [f"- {k['content']} _(source: {k['source']})_" for k in knowledge]
            neural, neural_note = _try_neural(engine, goal, db)
            if tool_outcome is None and (memories or knowledge):
                parts = []
                if memory_lines:
                    parts.append("From your private memory:\n" + "\n".join(memory_lines))
                if knowledge_lines:
                    parts.append("From approved knowledge:\n" + "\n".join(knowledge_lines))
                answer = "\n\n".join(parts)
                confidence = min(0.8, 0.55 + 0.08 * (len(memories) + len(knowledge)))
            else:
                answer = (
                    "I do not have a deterministic tool result or matching stored knowledge for this goal. "
                    "My local reasoning handles arithmetic, number summaries, private memory, approved knowledge search, "
                    "workspace files, reports and task scheduling. The neural model is a small language model trained from scratch, "
                    "not a general-purpose chatbot. An administrator can enable a Cloud AI provider in Admin > System for general chat and internet search."
                )
                confidence = 0.3
            if neural and neural.get("completion"):
                answer += "\n\n**Local neural model continuation** _(pattern completion from its own trained weights; may be inaccurate)_:\n\n> " + neural["completion"].replace("\n", "\n> ")
                confidence = max(confidence, 0.4)
            if neural_note and style == "detailed":
                answer += f"\n\n_Neural note: {neural_note}_"
            if cloud_error:
                answer += f"\n\n_Cloud AI note: {cloud_error} The local engine answered instead._"
            if style == "detailed":
                answer += f"\n\n_Reasoning trace: intent `{interp['intent']}`; private memories checked: {len(memories)}; knowledge records checked: {len(knowledge)}. Uncertainty is reported as confidence {confidence:.2f}._"

    model_version = f"cloud:{cloud_result.provider}"[:50] if cloud_result else (active.version if active else "symbolic-only")
    if status == "completed":
        task.status = "completed"
        set_task_progress(db, task, 1.0, "completed")
        task.result_enc = get_crypto().encrypt(answer[:12000])
        method_label = f"cloud_ai ({cloud_result.provider})" if cloud_result else (tool or "memory+neural composition")
        add_task_event(db, task, "completed", f"Responded using {method_label} with confidence {confidence:.2f}")
        db.commit()
    elif status == "awaiting_approval":
        task.status = "awaiting_approval"
        set_task_progress(db, task, 0.5, "awaiting_approval")
        db.commit()

    details = {
        "intent": interp["intent"], "style": style, "confidence": confidence, "status": status,
        "tool": tool, "tool_result": tool_outcome.get("result") if tool_outcome else None,
        "approval_id": approval_id, "task_id": task.id, "memory_used": [{"id": m["id"], "content": m["content"], "score": m["score"]} for m in memories],
        "knowledge_used": [{"id": k["id"], "content": k["content"], "score": k["score"]} for k in knowledge],
        "neural_completion": neural, "neural_note": neural_note, "reasoning_type": plan["reasoning_type"],
        "cloud_ai": cloud_result.details() if cloud_result else (
            {"attempted": True, "error": cloud_error, "provider": cloud_cfg.provider, "model": cloud_cfg.model}
            if cloud_error and cloud_cfg else None
        ),
        "model_version": model_version, "local_model_version": active.version if active else None, "plan": plan,
    }
    return {"content": answer, "details": details, "task_id": task.id, "model_version": model_version}


def apply_feedback(db: Session, user: User, conversation: Conversation, message: Message, score: int, correction: str | None, comment: str | None) -> dict:
    if score not in (-1, 1):
        raise ValueError("score must be 1 or -1")
    crypto = get_crypto()
    messages = db.query(Message).filter(Message.conversation_id == conversation.id).order_by(Message.created_at.asc()).all()
    user_message = None
    for msg in messages:
        if msg.created_at <= message.created_at and msg.role == "user":
            user_message = msg
        if msg.id == message.id:
            break
    fb = Feedback(user_id=user.id, conversation_id=conversation.id, message_id=message.id, score=score, comment=(comment or "")[:1000] or None,
                  correction_enc=crypto.encrypt(correction.strip()) if correction and correction.strip() else None)
    db.add(fb)
    db.flush()
    conversation.feedback = score
    conversation.outcome = "positive" if score > 0 else "needs_improvement"

    style = (message.details or {}).get("style", "concise")
    record_experience(db, user.id, "chat_style", style, 1.0 if score > 0 else 0.0)

    learning_record = None
    consent = has_learning_consent(db, user.id)
    if user_message is not None:
        learning_record = upsert_learning_record(
            db, user=user, conversation=conversation, user_message=user_message, assistant_message=message,
            score=score, correction=correction, consent=consent,
        )
        if score < 0 and correction and correction.strip() and user.preferences.get("memory_enabled", True):
            try:
                create_memory(
                    db, user.id, f"Correction for '{crypto.decrypt(user_message.content_enc)[:140]}': {correction.strip()[:1200]}",
                    memory_type="procedural", source="user_correction", verification_status="user_corrected", confidence=0.85,
                )
            except ValueError:
                pass
    db.commit()
    return {
        "feedback_id": fb.id, "message_id": message.id, "score": score,
        "learning_record_id": learning_record.id if learning_record else None,
        "learning_consent": consent, "style": style,
        "style_stats": strategy_stats(db, user.id, "chat_style"),
    }
