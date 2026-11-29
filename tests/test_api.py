import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402

test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def setup_database():
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


client = TestClient(app)


def test_health_and_t1_pipeline_crud():
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    valid_cfg = (
        "steps:\n"
        "  - name: lint\n"
        "    image: python:3.12-slim\n"
        "    command: flake8 .\n"
        "  - name: test\n"
        "    image: python:3.12-slim\n"
        "    command: pytest"
    )
    res = client.post(
        "/pipelines",
        json={"name": "ci-demo", "config_format": "yaml", "config": valid_cfg},
    )
    assert res.status_code == 201
    created = res.json()
    pipeline_id = created["id"]
    assert len(created["steps"]) == 2

    invalid_res = client.post(
        "/pipelines",
        json={"name": "bad-ci", "config_format": "yaml", "config": "steps: []"},
    )
    assert invalid_res.status_code == 422

    fetched = client.get(f"/pipelines/{pipeline_id}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "ci-demo"


def test_t2_build_execution_and_cancel():
    cfg = (
        "steps:\n"
        "  - name: build\n"
        "    image: python:3.12-slim\n"
        "    command: echo build\n"
        "  - name: test\n"
        "    image: python:3.12-slim\n"
        "    command: echo test"
    )
    p_id = client.post(
        "/pipelines",
        json={"name": "build-ci", "config_format": "yaml", "config": cfg},
    ).json()["id"]

    b1 = client.post(f"/pipelines/{p_id}/builds", json={"trigger_type": "MANUAL"})
    assert b1.status_code == 201
    build_id = b1.json()["id"]

    step1 = client.post(f"/builds/{build_id}/run-next")
    assert step1.status_code == 200
    assert step1.json()["status"] in ("RUNNING", "SUCCESS")

    # Доводим сборку до финального статуса (если шагов больше одного)
    current = step1.json()
    for _ in range(5):
        if current["status"] in ("SUCCESS", "FAILED", "CANCELLED"):
            break
        resp = client.post(f"/builds/{build_id}/run-next")
        assert resp.status_code == 200
        current = resp.json()
    assert current["status"] == "SUCCESS"

    b2 = client.post(f"/pipelines/{p_id}/builds", json={"trigger_type": "MANUAL"})
    cancelled = client.post(f"/builds/{b2.json()['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"


def test_t3_webhook_logs_and_metrics():
    cfg = (
        "steps:\n"
        "  - name: check\n"
        "    image: python:3.12-slim\n"
        "    command: echo ok"
    )
    client.post(
        "/pipelines",
        json={"name": "webhook-ci", "config_format": "yaml", "config": cfg},
    )

    wh = client.post(
        "/webhooks/git-push",
        json={"pipeline_name": "webhook-ci", "branch": "main", "commit_sha": "abc1234"},
    )
    assert wh.status_code == 201
    build_id = wh.json()["id"]
    assert wh.json()["trigger_type"] == "WEBHOOK"

    client.post(f"/builds/{build_id}/run-next")
    logs = client.get(f"/builds/{build_id}/logs")
    assert logs.status_code == 200
    assert len(logs.json()) >= 2

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["pipelines_total"] == 1
    assert metrics.json()["builds_total"] == 1
