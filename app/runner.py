# mypy: disable-error-code="assignment"
from datetime import datetime
from typing import Optional
from sqlalchemy.orm import Session
from app.models import Build, LogEntry, Pipeline, StepRun


def create_build_for_pipeline(
    db: Session, pipeline: Pipeline, trigger_type: str = "MANUAL"
) -> Build:
    last_build = (
        db.query(Build)
        .filter(Build.pipeline_id == pipeline.id)
        .order_by(Build.number.desc())
        .first()
    )
    next_number = (last_build.number + 1) if last_build else 1

    build = Build(
        pipeline_id=pipeline.id,
        number=next_number,
        status="PENDING",
        trigger_type=trigger_type.upper(),
    )
    db.add(build)
    db.flush()

    ordered_steps = sorted(pipeline.steps, key=lambda s: s.position)
    for step in ordered_steps:
        step_run = StepRun(
            build_id=build.id,
            step_id=step.id,
            step_name=step.name,
            image=step.image,
            command=step.command,
            position=step.position,
            status="PENDING",
        )
        db.add(step_run)

    db.commit()
    db.refresh(build)
    return build


def execute_next_step(db: Session, build: Build) -> Optional[StepRun]:
    if build.status in ("SUCCESS", "FAILED", "CANCELLED"):
        return None

    if str(build.status) == "PENDING":
        build.status = "RUNNING"  # type: ignore[assignment]
        build.started_at = datetime.utcnow()  # type: ignore[assignment]

    next_step = (
        db.query(StepRun)
        .filter(StepRun.build_id == build.id, StepRun.status == "PENDING")
        .order_by(StepRun.position.asc(), StepRun.id.asc())
        .first()
    )

    if not next_step:
        build.status = "SUCCESS"
        build.finished_at = datetime.utcnow()
        db.commit()
        db.refresh(build)
        return None

    next_step.status = "RUNNING"
    next_step.container_id = f"runner-{build.id}-step-{next_step.position}"
    db.add(
        LogEntry(
            step_run_id=next_step.id,
            stream="stdout",
            message=(
                f"Starting step '{next_step.step_name}' "
                f"({next_step.image}): {next_step.command}"
            ),
        )
    )

    # Имитация ошибки выполнения, если команда содержит 'fail' или 'exit 1'
    cmd_lower = next_step.command.lower()
    if "exit 1" in cmd_lower or "fail" in cmd_lower:
        next_step.status = "FAILED"
        next_step.exit_code = 1
        db.add(
            LogEntry(
                step_run_id=next_step.id,
                stream="stderr",
                message=f"Step '{next_step.step_name}' failed with exit code 1",
            )
        )
        build.status = "FAILED"
        build.finished_at = datetime.utcnow()
    else:
        next_step.status = "SUCCESS"
        next_step.exit_code = 0
        db.add(
            LogEntry(
                step_run_id=next_step.id,
                stream="stdout",
                message=f"Step '{next_step.step_name}' finished with exit code 0",
            )
        )

        remaining = (
            db.query(StepRun)
            .filter(StepRun.build_id == build.id, StepRun.status == "PENDING")
            .count()
        )
        if remaining == 0:
            build.status = "SUCCESS"
            build.finished_at = datetime.utcnow()

    db.commit()
    db.refresh(next_step)
    db.refresh(build)
    return next_step


def cancel_build(db: Session, build: Build) -> Build:
    if build.status in ("SUCCESS", "FAILED", "CANCELLED"):
        return build

    pending_or_running = (
        db.query(StepRun)
        .filter(
            StepRun.build_id == build.id,
            StepRun.status.in_(["PENDING", "RUNNING"]),
        )
        .all()
    )
    for sr in pending_or_running:
        sr.status = "CANCELLED"
        db.add(
            LogEntry(
                step_run_id=sr.id,
                stream="stdout",
                message=f"Step '{sr.step_name}' cancelled by user",
            )
        )

    build.status = "CANCELLED"
    build.finished_at = datetime.utcnow()
    db.commit()
    db.refresh(build)
    return build
