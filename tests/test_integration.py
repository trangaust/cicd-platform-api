import os
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from testcontainers.postgres import PostgresContainer

from app.database import Base
from app.models import Pipeline, Step
from app.runner import create_build_for_pipeline, execute_next_step
from app.validator import ConfigValidator


@pytest.fixture(scope="module")
def pg_session_factory():
    env_url = os.getenv("TEST_DATABASE_URL")
    if env_url:
        engine = create_engine(env_url)
        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        try:
            yield SessionLocal
        finally:
            Base.metadata.drop_all(bind=engine)
            engine.dispose()
        return

    container = PostgresContainer("postgres:16-alpine")
    engine = None
    try:
        container.start()
        url = container.get_connection_url()
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
        engine = create_engine(url)
        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        yield SessionLocal
    finally:
        if engine is not None:
            try:
                Base.metadata.drop_all(bind=engine)
                engine.dispose()
            except Exception:
                pass
        try:
            container.stop()
        except Exception:
            pass


def test_integration_01_postgres_connection_and_tables(pg_session_factory):
    db = pg_session_factory()
    try:
        res = db.execute(text("SELECT 1")).scalar()
        assert res == 1
    finally:
        db.close()


def test_integration_02_pipeline_and_step_execution_in_postgres(pg_session_factory):
    db = pg_session_factory()
    validator = ConfigValidator()
    cfg = (
        "steps:\n"
        "  - name: unit\n"
        "    image: python:3.12-slim\n"
        "    command: pytest\n"
        "    position: 1\n"
    )
    check = validator.validate(cfg, "yaml")
    assert check.valid is True

    try:
        pipeline = Pipeline(name="pg-pipe", config=cfg, config_format="yaml")
        for s in check.steps:
            pipeline.steps.append(Step(**s))
        db.add(pipeline)
        db.commit()
        db.refresh(pipeline)

        build = create_build_for_pipeline(db, pipeline, trigger_type="WEBHOOK")
        assert build.trigger_type == "WEBHOOK"
        assert build.status == "PENDING"

        for _ in range(10):
            db.refresh(build)
            if build.status in ("SUCCESS", "FAILED", "CANCELLED"):
                break
            execute_next_step(db, build)

        db.refresh(build)
        assert build.status == "SUCCESS"
    finally:
        db.close()


def test_integration_03_cascade_delete_in_postgres(pg_session_factory):
    db = pg_session_factory()
    try:
        pipeline = db.query(Pipeline).filter(Pipeline.name == "pg-pipe").first()
        assert pipeline is not None
        p_id = pipeline.id
        db.delete(pipeline)
        db.commit()

        assert db.query(Pipeline).filter(Pipeline.id == p_id).first() is None
    finally:
        db.close()
