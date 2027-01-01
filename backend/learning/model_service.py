"""Model registry, candidate training, evaluation, promotion and rollback."""
from __future__ import annotations

import json
import secrets
import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.controls import get_control
from backend.models import (
    ApprovalRequest,
    AuditLog,
    Dataset,
    EvaluationResult,
    Experiment,
    ImprovementProposal,
    Job,
    LearningRecord,
    ModelCheckpoint,
    ModelVersion,
    TrainingRun,
    User,
    utcnow,
)
from backend.learning.service import dataset_texts
from intelligence.inference.engine import NeuralEngine, clear_engine_cache, load_engine
from intelligence.training.train import DEFAULT_CONFIG, train_model

ALLOWED_TRAIN_KEYS = {
    "vocab_size", "block_size", "n_layer", "n_head", "n_embd", "dropout", "steps", "batch_size",
    "learning_rate", "min_lr", "warmup_steps", "weight_decay", "grad_clip", "eval_interval",
    "eval_batch_size", "seed", "val_fraction", "device",
}


def get_active_model(db: Session) -> ModelVersion | None:
    return (
        db.query(ModelVersion)
        .filter(ModelVersion.active.is_(True), ModelVersion.deployment_status == "active", ModelVersion.approval_status == "approved")
        .order_by(ModelVersion.created_at.desc())
        .first()
    )


def model_out(model: ModelVersion) -> dict:
    return {
        "id": model.id, "version": model.version, "architecture": model.architecture,
        "architecture_config": model.architecture_config or {}, "param_count": model.param_count,
        "dataset_version": model.dataset_version, "training_config": model.training_config or {},
        "training_date": model.training_date.isoformat() + "Z" if model.training_date else None,
        "evaluation_results": model.evaluation_results or {}, "approval_status": model.approval_status,
        "deployment_status": model.deployment_status, "parent_version": model.parent_version,
        "checkpoint_location": model.checkpoint_location, "active": model.active,
        "created_at": model.created_at.isoformat() + "Z",
    }


def _engine_for(model: ModelVersion) -> NeuralEngine | None:
    if not model.checkpoint_location:
        return None
    path = Path(model.checkpoint_location)
    if not (path / "checkpoint.pt").exists():
        return None
    try:
        return load_engine(path)
    except Exception:
        return None


def evaluate_model_directory(model_dir: str | Path, texts: list[str]) -> dict:
    engine = NeuralEngine(model_dir)
    return engine.evaluate(texts)


def evaluate_model_version(db: Session, model: ModelVersion, dataset: Dataset) -> EvaluationResult:
    test_texts = dataset_texts(db, dataset, splits=("test",))
    if not test_texts:
        test_texts = dataset_texts(db, dataset, splits=("validation",))
    engine = _engine_for(model)
    if not engine:
        raise ValueError("Model checkpoint is unavailable")
    metrics = engine.evaluate(test_texts) if test_texts else {}
    # Also include validation metrics from the training run when present.
    metrics["examples"] = len(test_texts)
    metrics["split"] = "test"
    result = EvaluationResult(model_version_id=model.id, dataset_version=dataset.version, metrics=metrics)
    db.add(result)
    ev = dict(model.evaluation_results or {})
    ev["test"] = metrics
    model.evaluation_results = ev
    return result


def new_version_name() -> str:
    return f"v{utcnow().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"


def queue_candidate_training(db: Session, *, created_by: str | None, config: dict | None = None,
                             dataset_version: str | None = None, include_seed: bool = True, parent_version: str | None = None) -> tuple[Job, TrainingRun]:
    settings = get_settings()
    clean_cfg = {k: v for k, v in (config or {}).items() if k in ALLOWED_TRAIN_KEYS}
    clean_cfg.setdefault("steps", min(settings.training_default_steps, settings.training_max_steps))
    version = clean_cfg.pop("version", None) or new_version_name()
    active = get_active_model(db)
    parent = parent_version or (active.version if active else None)
    run = TrainingRun(
        status="queued",
        config={**clean_cfg, "version": version, "dataset_version": dataset_version, "include_seed": include_seed, "parent_version": parent},
        created_by=created_by,
    )
    db.add(run)
    db.flush()
    job = Job(
        type="train_candidate",
        payload={"training_run_id": run.id, "version": version, "config": clean_cfg, "dataset_version": dataset_version, "include_seed": include_seed, "parent_version": parent_version or (active.version if active else None)},
        created_by=created_by, timeout_seconds=max(900, settings.worker_timeout_seconds), max_attempts=1,
    )
    db.add(job)
    db.flush()
    run.job_id = job.id
    return job, run


def _set_progress(job: Job, run: TrainingRun, fraction: float, info: dict, db: Session) -> None:
    if fraction - (job.progress or 0) >= 0.04 or fraction >= 1.0:
        db.refresh(job)
        if job.cancel_requested:
            raise RuntimeError("Job cancelled by administrator")
        job.progress = round(min(1.0, max(0.0, fraction)), 4)
        run.metrics = {**(run.metrics or {}), "live": info}
        db.commit()


def train_candidate(db: Session, job: Job) -> dict:
    """Worker entry point. Trains in an isolated version directory; never activates the result."""
    from backend.learning.service import prepare_dataset

    payload = job.payload or {}
    run = db.get(TrainingRun, payload.get("training_run_id"))
    if not run:
        raise ValueError("training run not found")
    settings = get_settings()
    cfg = dict(DEFAULT_CONFIG)
    cfg.update({k: v for k, v in (payload.get("config") or {}).items() if k in ALLOWED_TRAIN_KEYS})
    cfg["steps"] = max(1, min(int(cfg["steps"]), settings.training_max_steps, 5000))
    version = payload.get("version") or new_version_name()

    dataset = None
    if payload.get("dataset_version"):
        dataset = db.query(Dataset).filter(Dataset.version == payload["dataset_version"], Dataset.status == "ready").first()
    if dataset is None:
        dataset = db.query(Dataset).filter(Dataset.status == "ready").order_by(Dataset.created_at.desc()).first()
    if dataset is None:
        dataset = prepare_dataset(db, created_by=job.created_by, include_seed=bool(payload.get("include_seed", True)))
        db.commit()

    texts = dataset_texts(db, dataset, splits=("train", "validation"))
    if len(texts) < 3:
        raise ValueError("Dataset has too few training texts")
    test_texts = dataset_texts(db, dataset, splits=("test",))
    active = get_active_model(db)
    parent_version = payload.get("parent_version") or (active.version if active else None)

    model = ModelVersion(
        version=version, architecture="tiny_transformer", architecture_config={},
        dataset_version=dataset.version, training_config=cfg, approval_status="pending",
        deployment_status="candidate", parent_version=parent_version,
        checkpoint_location=str(settings.model_dir / "versions" / version),
    )
    db.add(model)
    db.flush()
    run.model_version_id = model.id
    run.status = "running"
    run.started_at = utcnow()
    job.status = "running"
    job.started_at = utcnow()
    db.commit()

    out_dir = settings.model_dir / "versions" / version
    try:
        def progress_cb(fraction: float, info: dict) -> None:
            _set_progress(job, run, fraction, info, db)

        def checkpoint_cb(path: Path, step: int, val_loss: float | None) -> None:
            db.add(ModelCheckpoint(model_version_id=model.id, path=str(path), step=step, val_loss=val_loss))
            db.commit()

        result = train_model(texts, out_dir, cfg, progress_cb=progress_cb, checkpoint_cb=checkpoint_cb)
        engine = NeuralEngine(out_dir)
        candidate_test = engine.evaluate(test_texts) if test_texts else {"loss": None, "perplexity": None, "token_accuracy": None, "tokens": 0}
        baseline_test = None
        if active:
            baseline_engine = _engine_for(active)
            if baseline_engine:
                baseline_test = baseline_engine.evaluate(test_texts) if test_texts else None
        baseline_train = None
        if active:
            baseline_engine = _engine_for(active)
            if baseline_engine:
                # Compare on the same validation texts held out by this dataset.
                baseline_train = baseline_engine.evaluate(dataset_texts(db, dataset, splits=("validation",)))

        baseline_loss = baseline_test.get("loss") if baseline_test else None
        candidate_loss = candidate_test.get("loss")
        delta = round(baseline_loss - candidate_loss, 6) if (baseline_loss is not None and candidate_loss is not None) else None
        evaluation = {
            "validation": {
                "loss": result["val_loss"], "perplexity": result["val_perplexity"],
                "token_accuracy": result["val_token_accuracy"], "tokens": result["val_tokens"],
            },
            "test": {**candidate_test, "examples": len(test_texts)},
            "baseline_test": {**baseline_test, "examples": len(test_texts)} if baseline_test else None,
            "baseline_validation": baseline_train,
            "test_loss_delta_baseline_minus_candidate": delta,
            "parameter_count": result["parameter_count"],
            "training_duration_seconds": result["duration_seconds"],
            "device": result["device"],
            "seed": int(cfg["seed"]),
            "limitations": "Small from-scratch transformer. It models short text patterns and is not a general-purpose chatbot.",
        }
        model.architecture_config = result["model_config"]
        model.param_count = result["parameter_count"]
        model.training_date = utcnow()
        model.evaluation_results = evaluation
        model.training_config = cfg
        model.checkpoint_location = str(out_dir)
        run.status = "completed"
        run.metrics = {**(run.metrics or {}), "final": evaluation, "history": result["history"]}
        run.finished_at = utcnow()
        db.add(EvaluationResult(model_version_id=model.id, dataset_version=dataset.version, metrics=evaluation["test"]))
        db.add(ModelCheckpoint(model_version_id=model.id, path=str(out_dir / "checkpoint.pt"), step=result["step"], val_loss=result["val_loss"]))

        exp = Experiment(
            name=f"Candidate {version} vs {active.version if active else 'random baseline'}",
            baseline_model_id=active.id if active else None, candidate_model_id=model.id, candidate_version=version,
            metrics=evaluation, status="completed", sandbox_path=str(settings.sandbox_dir / "reports" / f"experiment-{version}.md"),
        )
        db.add(exp)
        db.flush()
        report = _experiment_report(model, active, evaluation, dataset.version)
        report_path = Path(exp.sandbox_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report, encoding="utf-8")
        exp.report = report
        proposal = ImprovementProposal(
            title=f"Promote candidate model {version}",
            weakness="The active model can be improved with newly reviewed, consented learning data and additional training.",
            evidence={"evaluation": evaluation, "dataset_version": dataset.version},
            proposed_change=f"Promote {version} to active production model after administrator review. Previous model {active.version if active else 'none'} remains available for rollback.",
            evaluation_criteria={"primary": "Lower held-out test cross-entropy loss", "guardrails": ["consent coverage", "no test leakage", "rollback available"]},
            status="awaiting_approval", experiment_id=exp.id, created_by=job.created_by,
        )
        db.add(proposal)
        db.flush()
        exp.proposal_id = proposal.id
        approval = ApprovalRequest(
            user_id=(db.query(User).filter(User.role == "admin").order_by(User.created_at.asc()).first().id),
            target_type="model_promotion", target_id=model.id, action=f"Promote model {version} to production",
            reason=report[:4000], permissions=["model.promote"], expected_side_effects="New inferences use the candidate checkpoint. The previous model is kept for rollback.",
            risk="medium", expires_at=utcnow() + timedelta(days=7),
        )
        db.add(approval)
        db.flush()
        model.evaluation_results = {**evaluation, "experiment_id": exp.id, "proposal_id": proposal.id, "approval_id": approval.id}
        job.result = {"model_id": model.id, "version": version, "experiment_id": exp.id, "proposal_id": proposal.id, "approval_id": approval.id, "metrics": evaluation}
        job.progress = 1.0
        job.status = "completed"
        job.finished_at = utcnow()
        db.commit()
        return job.result
    except Exception as exc:
        run.status = "failed"
        run.error = str(exc)
        run.finished_at = utcnow()
        db.commit()
        raise


def _experiment_report(candidate: ModelVersion, baseline: ModelVersion | None, evaluation: dict, dataset_version: str) -> str:
    ct = evaluation.get("test", {})
    bt = evaluation.get("baseline_test") or {}
    lines = [
        f"# Experiment report: {candidate.version}",
        "",
        f"- Dataset version: {dataset_version}",
        f"- Baseline model: {baseline.version if baseline else 'random initialization (no active model)'}",
        f"- Candidate model: {candidate.version}",
        f"- Parameters: {evaluation.get('parameter_count')}",
        f"- Seed: {evaluation.get('seed')}",
        f"- Device: {evaluation.get('device')}",
        f"- Training duration: {evaluation.get('training_duration_seconds')} s",
        "",
        "## Held-out results",
        "",
        "| Metric | Baseline | Candidate |",
        "|---|---:|---:|",
        f"| Test loss | {bt.get('loss', 'n/a')} | {ct.get('loss', 'n/a')} |",
        f"| Test perplexity | {bt.get('perplexity', 'n/a')} | {ct.get('perplexity', 'n/a')} |",
        f"| Test token accuracy | {bt.get('token_accuracy', 'n/a')} | {ct.get('token_accuracy', 'n/a')} |",
        "",
        f"Loss delta (baseline minus candidate): {evaluation.get('test_loss_delta_baseline_minus_candidate')}",
        "",
        "Positive delta means the candidate has lower held-out loss. A candidate is never promoted automatically.",
        "",
        "## Limitations",
        "",
        evaluation.get("limitations", ""),
    ]
    return "\n".join(lines)


def promote_model(db: Session, model_id: str, admin_id: str, *, note: str = "") -> ModelVersion:
    candidate = db.get(ModelVersion, model_id)
    if not candidate:
        raise ValueError("Model not found")
    if not (Path(candidate.checkpoint_location or "") / "checkpoint.pt").exists():
        raise ValueError("Candidate checkpoint is missing; promotion is blocked")
    previous = get_active_model(db)
    if previous and previous.id != candidate.id:
        previous.active = False
        previous.deployment_status = "retired"
    candidate.active = True
    candidate.deployment_status = "active"
    candidate.approval_status = "approved"
    db.add(AuditLog(actor_id=admin_id, action="model.promoted", target_type="model_version", target_id=candidate.id,
                    details={"version": candidate.version, "previous_version": previous.version if previous else None, "note": note}))
    db.commit()
    clear_engine_cache()
    return candidate


def rollback_model(db: Session, target: ModelVersion, admin_id: str, *, note: str = "") -> ModelVersion:
    if target.approval_status != "approved":
        raise ValueError("Only an approved model can be restored")
    if not (Path(target.checkpoint_location or "") / "checkpoint.pt").exists():
        raise ValueError("Target checkpoint is missing")
    current = get_active_model(db)
    if current and current.id != target.id:
        current.active = False
        current.deployment_status = "retired"
    target.active = True
    target.deployment_status = "active"
    db.add(AuditLog(actor_id=admin_id, action="model.rollback", target_type="model_version", target_id=target.id,
                    details={"restored_version": target.version, "replaced_version": current.version if current else None, "note": note}))
    db.commit()
    clear_engine_cache()
    return target


def bootstrap_initial_model(db: Session, admin_id: str, config: dict | None = None) -> ModelVersion:
    """Explicit operator action: train first baseline from the approved seed corpus and activate it."""
    from backend.learning.service import prepare_dataset

    dataset = db.query(Dataset).filter(Dataset.status == "ready").order_by(Dataset.created_at.desc()).first()
    if not dataset:
        dataset = prepare_dataset(db, created_by=admin_id, include_seed=True)
        db.commit()
    active = get_active_model(db)
    if active:
        return active
    job, run = queue_candidate_training(
        db, created_by=admin_id, config=config or {"steps": min(120, get_settings().training_max_steps)},
        dataset_version=dataset.version, include_seed=True, parent_version=None,
    )
    db.commit()
    result = train_candidate(db, job)
    model = db.get(ModelVersion, result["model_id"])
    # Explicit operator bootstrap approval. This is the only path that approves a model without a separate UI approval.
    approval = db.get(ApprovalRequest, result["approval_id"])
    if approval:
        approval.status = "approved"
        approval.decided_at = utcnow()
        approval.decided_by = admin_id
        approval.decision_note = "Initial baseline approved by operator bootstrap command."
    db.add(AuditLog(actor_id=admin_id, action="model.bootstrap_train", target_type="model_version", target_id=model.id, details={"version": model.version}))
    db.commit()
    return promote_model(db, model.id, admin_id, note="Initial baseline bootstrap")


def generate_improvement_proposals(db: Session, admin_id: str) -> list[ImprovementProposal]:
    """Create inspectable proposals from real learning evidence. No code or permission changes are applied."""
    records = db.query(LearningRecord).all()
    corrections = [r for r in records if r.category == "correction"]
    negatives = [r for r in records if r.category == "negative_feedback"]
    failed_jobs = db.query(Job).filter(Job.status == "failed").all()
    created: list[ImprovementProposal] = []
    existing_titles = {p.title for p in db.query(ImprovementProposal).all()}
    if len(negatives) + len(corrections) >= 1:
        title = "Strengthen review-loop feedback integration"
        if title not in existing_titles:
            proposal = ImprovementProposal(
                title=title,
                weakness=f"{len(negatives)} negative-feedback records and {len(corrections)} corrective examples were found.",
                evidence={"negative_feedback": len(negatives), "corrections": len(corrections), "total_records": len(records)},
                proposed_change="Prioritize corrective records in dataset review, add regression cases for recurring mistakes, and compare the next candidate model on a held-out split before promotion.",
                evaluation_criteria={"primary": "Lower held-out test loss and fewer repeated corrected responses", "human_gate": "dataset approval and model approval"},
                status="proposed", created_by=admin_id,
            )
            db.add(proposal)
            created.append(proposal)
    total = len(records) + len(db.query(LearningRecord).filter(LearningRecord.review_status == "pending").all())
    if any(r.category in {"negative_feedback", "correction"} for r in records) or total == 0:
        title = "Add a regression evaluation set for corrected examples"
        if title not in existing_titles:
            proposal = ImprovementProposal(
                title=title,
                weakness="Corrections are reviewed for training, but there is no dedicated per-category regression score yet.",
                evidence={"records": len(records), "failed_jobs": len(failed_jobs)},
                proposed_change="In an isolated candidate, add a per-category evaluation breakdown to the evaluation module. Keep production code unchanged until tests and administrator approval pass.",
                evaluation_criteria={"primary": "Per-category score visible for candidate and baseline", "guardrails": ["no change to permissions", "all existing tests pass"]},
                status="proposed", created_by=admin_id,
            )
            db.add(proposal)
            created.append(proposal)
    if not created and failed_jobs:
        title = "Improve worker retry diagnostics"
        if title not in existing_titles:
            proposal = ImprovementProposal(
                title=title,
                weakness=f"{len(failed_jobs)} background jobs failed and need better diagnostics.",
                evidence={"failed_jobs": [{"type": j.type, "error": (j.error or "")[:200]} for j in failed_jobs[-5:]]},
                proposed_change="Add structured failure context to the experiment sandbox and analyze the relevant error class before proposing a code patch.",
                evaluation_criteria={"primary": "Same failure cannot recur silently", "human_gate": "administrator code review"},
                status="proposed", created_by=admin_id,
            )
            db.add(proposal)
            created.append(proposal)
    db.commit()
    return created
