from typing import List, Optional
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from ml.digital_twin import digital_twin
from sqlalchemy.orm import Session
from app.database import Base, engine, get_db
from app.models import Build, LogEntry, Pipeline, Step, StepRun
from app.runner import cancel_build, create_build_for_pipeline, execute_next_step
from app.schemas import (
    BuildOut,
    GitPushWebhookRequest,
    HealthResponse,
    LogEntryOut,
    MetricsResponse,
    PipelineCreate,
    PipelineOut,
    PipelineUpdate,
    TriggerBuildRequest,
    ValidateConfigRequest,
    ValidateConfigResponse,
)
from app.validator import ConfigValidator

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="CI/CD Platform API (Variant 6)",
    version="0.3.0",
    description="REST API для сквозных требований Т1, Т2, Т3",
)
validator = ConfigValidator()


@app.get("/health", response_model=HealthResponse, tags=["service"])
def healthcheck():
    return HealthResponse(status="ok", service="cicd-platform-api")


@app.post(
    "/pipelines/validate", response_model=ValidateConfigResponse, tags=["pipelines"]
)
def validate_pipeline_config(payload: ValidateConfigRequest):
    result = validator.validate(payload.config, payload.config_format)
    return ValidateConfigResponse(valid=result.valid, errors=result.errors)


@app.post(
    "/pipelines",
    response_model=PipelineOut,
    status_code=status.HTTP_201_CREATED,
    tags=["pipelines"],
)
def create_pipeline(payload: PipelineCreate, db: Session = Depends(get_db)):
    existing = db.query(Pipeline).filter(Pipeline.name == payload.name).first()
    if existing:
        raise HTTPException(
            status_code=409, detail="Пайплайн с таким именем уже существует."
        )

    check = validator.validate(payload.config, payload.config_format)
    if not check.valid:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Ошибка валидации конфигурации пайплайна",
                "errors": check.errors,
            },
        )

    pipeline = Pipeline(
        name=payload.name,
        config=payload.config,
        config_format=payload.config_format.lower(),
    )
    for step_data in check.steps:
        pipeline.steps.append(Step(**step_data))

    db.add(pipeline)
    db.commit()
    db.refresh(pipeline)
    return pipeline


@app.get("/pipelines", response_model=List[PipelineOut], tags=["pipelines"])
def list_pipelines(db: Session = Depends(get_db)):
    return db.query(Pipeline).order_by(Pipeline.id).all()


@app.get("/pipelines/{pipeline_id}", response_model=PipelineOut, tags=["pipelines"])
def get_pipeline(pipeline_id: int, db: Session = Depends(get_db)):
    pipeline = db.query(Pipeline).filter(Pipeline.id == pipeline_id).first()
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден.")
    return pipeline


@app.put("/pipelines/{pipeline_id}", response_model=PipelineOut, tags=["pipelines"])
def update_pipeline(
    pipeline_id: int, payload: PipelineUpdate, db: Session = Depends(get_db)
):
    pipeline = db.query(Pipeline).filter(Pipeline.id == pipeline_id).first()
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден.")

    new_name = str(payload.name if payload.name is not None else pipeline.name)
    new_config = str(payload.config if payload.config is not None else pipeline.config)
    new_format = str(
        payload.config_format
        if payload.config_format is not None
        else pipeline.config_format
    )

    check = validator.validate(new_config, new_format)
    if not check.valid:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Ошибка валидации конфигурации пайплайна",
                "errors": check.errors,
            },
        )

    pipeline.name = new_name  # type: ignore[assignment]
    pipeline.config = new_config  # type: ignore[assignment]
    pipeline.config_format = new_format.lower()  # type: ignore[assignment]
    pipeline.steps.clear()
    for step_data in check.steps:
        pipeline.steps.append(Step(**step_data))

    db.commit()
    db.refresh(pipeline)
    return pipeline


@app.delete("/pipelines/{pipeline_id}", tags=["pipelines"])
def delete_pipeline(pipeline_id: int, db: Session = Depends(get_db)):
    pipeline = db.query(Pipeline).filter(Pipeline.id == pipeline_id).first()
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден.")

    active_build = (
        db.query(Build)
        .filter(Build.pipeline_id == pipeline_id, Build.status == "RUNNING")
        .first()
    )
    if active_build:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить пайплайн, пока выполняется сборка в статусе RUNNING.",
        )

    db.delete(pipeline)
    db.commit()
    return {"message": f"Пайплайн {pipeline_id} удалён."}


@app.post(
    "/pipelines/{pipeline_id}/builds",
    response_model=BuildOut,
    status_code=status.HTTP_201_CREATED,
    tags=["builds"],
)
def trigger_build(
    pipeline_id: int,
    payload: TriggerBuildRequest = TriggerBuildRequest(),
    db: Session = Depends(get_db),
):
    pipeline = db.query(Pipeline).filter(Pipeline.id == pipeline_id).first()
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден.")
    return create_build_for_pipeline(db, pipeline, trigger_type=payload.trigger_type)


@app.get(
    "/pipelines/{pipeline_id}/builds", response_model=List[BuildOut], tags=["builds"]
)
def list_pipeline_builds(pipeline_id: int, db: Session = Depends(get_db)):
    pipeline = db.query(Pipeline).filter(Pipeline.id == pipeline_id).first()
    if not pipeline:
        raise HTTPException(status_code=404, detail="Пайплайн не найден.")
    return (
        db.query(Build)
        .filter(Build.pipeline_id == pipeline_id)
        .order_by(Build.number.desc())
        .all()
    )


@app.get("/builds", response_model=List[BuildOut], tags=["history-and-metrics"])
def list_builds_history(
    pipeline_id: Optional[int] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
):
    query = db.query(Build)
    if pipeline_id is not None:
        query = query.filter(Build.pipeline_id == pipeline_id)
    if status_filter is not None:
        query = query.filter(Build.status == status_filter.upper())
    return query.order_by(Build.id.desc()).all()


@app.get("/builds/{build_id}", response_model=BuildOut, tags=["builds"])
def get_build(build_id: int, db: Session = Depends(get_db)):
    build = db.query(Build).filter(Build.id == build_id).first()
    if not build:
        raise HTTPException(status_code=404, detail="Сборка не найдена.")
    return build


@app.get(
    "/builds/{build_id}/logs",
    response_model=List[LogEntryOut],
    tags=["history-and-metrics"],
)
def get_build_logs(build_id: int, db: Session = Depends(get_db)):
    build = db.query(Build).filter(Build.id == build_id).first()
    if not build:
        raise HTTPException(status_code=404, detail="Сборка не найдена.")
    return (
        db.query(LogEntry)
        .join(StepRun, LogEntry.step_run_id == StepRun.id)
        .filter(StepRun.build_id == build_id)
        .order_by(LogEntry.id.asc())
        .all()
    )


@app.post("/builds/{build_id}/run-next", response_model=BuildOut, tags=["builds"])
def run_next_build_step(build_id: int, db: Session = Depends(get_db)):
    build = db.query(Build).filter(Build.id == build_id).first()
    if not build:
        raise HTTPException(status_code=404, detail="Сборка не найдена.")
    if build.status in ("SUCCESS", "FAILED", "CANCELLED"):
        raise HTTPException(
            status_code=409,
            detail=f"Сборка уже завершена со статусом {build.status}.",
        )
    execute_next_step(db, build)
    db.refresh(build)
    return build


@app.post("/builds/{build_id}/cancel", response_model=BuildOut, tags=["builds"])
def cancel_active_build(build_id: int, db: Session = Depends(get_db)):
    build = db.query(Build).filter(Build.id == build_id).first()
    if not build:
        raise HTTPException(status_code=404, detail="Сборка не найдена.")
    if build.status in ("SUCCESS", "FAILED", "CANCELLED"):
        raise HTTPException(
            status_code=409,
            detail=f"Нельзя отменить сборку со статусом {build.status}.",
        )
    return cancel_build(db, build)


@app.post(
    "/webhooks/git-push",
    response_model=BuildOut,
    status_code=status.HTTP_201_CREATED,
    tags=["webhooks"],
)
def handle_git_push_webhook(
    payload: GitPushWebhookRequest, db: Session = Depends(get_db)
):
    pipeline = (
        db.query(Pipeline).filter(Pipeline.name == payload.pipeline_name).first()
    )
    if not pipeline:
        raise HTTPException(
            status_code=404,
            detail=f"Пайплайн '{payload.pipeline_name}' не найден.",
        )
    return create_build_for_pipeline(db, pipeline, trigger_type="WEBHOOK")


@app.get("/metrics", response_model=MetricsResponse, tags=["history-and-metrics"])
def get_metrics(db: Session = Depends(get_db)):
    pipelines_total = db.query(Pipeline).count()
    all_builds = db.query(Build).all()
    statuses = ["PENDING", "RUNNING", "SUCCESS", "FAILED", "CANCELLED"]
    by_status = {st: 0 for st in statuses}
    for b in all_builds:
        st_key = str(b.status)
        by_status[st_key] = by_status.get(st_key, 0) + 1

    return MetricsResponse(
        pipelines_total=pipelines_total,
        builds_total=len(all_builds),
        builds_by_status=by_status,
    )


class PredictRequest(BaseModel):
    steps_count: int = Field(..., ge=1, le=200, description="Число шагов пайплайна")
    commands_complexity: float = Field(..., ge=0.1, le=20.0, description="Сложность команд")
    retry_cycles: int = Field(0, ge=0, le=50, description="Число циклов повторов")
    concurrent_jobs: int = Field(1, ge=1, le=64, description="Число параллельных задач")


@app.post("/predict", tags=["digital-twin"])
def predict_verification_time(payload: PredictRequest):
    try:
        result = digital_twin.predict(
            steps_count=payload.steps_count,
            commands_complexity=payload.commands_complexity,
            retry_cycles=payload.retry_cycles,
            concurrent_jobs=payload.concurrent_jobs,
        )
        return {
            "inputs": payload.model_dump(),
            **result,
        }
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Prediction error: {exc}",
        ) from exc


@app.get("/twin", response_class=HTMLResponse, tags=["digital-twin"])
def digital_twin_page():
    metrics = digital_twin.metrics
    r2_val = metrics.r2_test if metrics else 0.0
    mae_val = metrics.mae_test if metrics else 0.0
    rmse_val = metrics.rmse_test if metrics else 0.0
    samples_val = metrics.samples_count if metrics else 1000
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <title>Цифровой двойник — Прогноз верификации</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; max-width: 780px; margin: 40px auto; padding: 0 16px; background: #0f172a; color: #e2e8f0; }}
    .card {{ background: #1e293b; border-radius: 12px; padding: 20px; margin-bottom: 20px; }}
    label {{ display: block; margin-top: 10px; font-size: 14px; color: #cbd5e1; }}
    input {{ width: 100%; padding: 8px; margin-top: 4px; border-radius: 6px; border: 1px solid #475569; background: #0f172a; color: #f8fafc; }}
    button {{ margin-top: 16px; padding: 10px 18px; border: none; border-radius: 8px; background: #3b82f6; color: white; font-weight: 600; cursor: pointer; }}
    .metrics {{ display: flex; gap: 16px; flex-wrap: wrap; }}
    .pill {{ background: #0f172a; padding: 10px 14px; border-radius: 8px; font-size: 14px; }}
    pre {{ background: #0f172a; padding: 14px; border-radius: 8px; overflow-x: auto; }}
  </style>
</head>
<body>
  <h1>Цифровой двойник CI/CD (ЛР №5)</h1>
  <div class="card">
    <h3>Метрики модели (тестовая выборка 20%, выборка: {samples_val})</h3>
    <div class="metrics">
      <div class="pill">R² (test): <b>{r2_val}</b></div>
      <div class="pill">MAE (test): <b>{mae_val}s</b></div>
      <div class="pill">RMSE (test): <b>{rmse_val}s</b></div>
    </div>
  </div>
  <div class="card">
    <h3>Прогноз времени верификации (/predict)</h3>
    <form id="twin-form">
      <label>Число шагов (steps_count): <input type="number" name="steps_count" value="6" min="1" max="200" /></label>
      <label>Сложность команд (commands_complexity): <input type="number" step="0.1" name="commands_complexity" value="5.5" min="0.1" max="20.0" /></label>
      <label>Циклы повторов (retry_cycles): <input type="number" name="retry_cycles" value="1" min="0" max="50" /></label>
      <label>Параллельные задачи (concurrent_jobs): <input type="number" name="concurrent_jobs" value="2" min="1" max="64" /></label>
      <button type="submit">Рассчитать прогноз</button>
    </form>
    <pre id="result">Нажмите «Рассчитать прогноз» для получения результата.</pre>
  </div>
  <script>
    document.getElementById("twin-form").addEventListener("submit", async (e) => {{
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {{
        steps_count: Number(fd.get("steps_count")),
        commands_complexity: Number(fd.get("commands_complexity")),
        retry_cycles: Number(fd.get("retry_cycles")),
        concurrent_jobs: Number(fd.get("concurrent_jobs"))
      }};
      const res = await fetch("/predict", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(body)
      }});
      const data = await res.json();
      document.getElementById("result").textContent = JSON.stringify(data, null, 2);
    }});
  </script>
</body>
</html>"""
