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
def setup_db():
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


client = TestClient(app)

VALID_YAML = (
    "steps:\n"
    "  - name: lint\n"
    "    image: python:3.12-slim\n"
    "    command: flake8 .\n"
    "    position: 1\n"
    "  - name: test\n"
    "    image: python:3.12-slim\n"
    "    command: pytest -v\n"
    "    position: 2\n"
)


# --- 1. Успешные сценарии (Т1, Т2, Т3) ---

def test_01_healthcheck_and_validate_valid_yaml():
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_val = client.post(
        "/pipelines/validate",
        json={"config": VALID_YAML, "config_format": "yaml"},
    )
    assert r_val.status_code == 200
    assert r_val.json()["valid"] is True
    assert r_val.json()["errors"] == []


def test_02_pipeline_crud_create_get_update_delete():
    r_create = client.post(
        "/pipelines",
        json={"name": "ci-pipe", "config": VALID_YAML, "config_format": "yaml"},
    )
    assert r_create.status_code == 201
    p_id = r_create.json()["id"]
    assert len(r_create.json()["steps"]) == 2

    r_get = client.get(f"/pipelines/{p_id}")
    assert r_get.status_code == 200
    assert r_get.json()["name"] == "ci-pipe"

    updated_yaml = (
        "steps:\n"
        "  - name: build\n"
        "    image: python:3.12-slim\n"
        "    command: echo build\n"
        "    position: 1\n"
    )
    r_put = client.put(f"/pipelines/{p_id}", json={"config": updated_yaml})
    assert r_put.status_code == 200
    assert len(r_put.json()["steps"]) == 1

    r_del = client.delete(f"/pipelines/{p_id}")
    assert r_del.status_code == 200


def test_03_build_run_next_to_success_and_logs():
    p_id = client.post(
        "/pipelines",
        json={"name": "run-pipe", "config": VALID_YAML, "config_format": "yaml"},
    ).json()["id"]

    r_build = client.post(f"/pipelines/{p_id}/builds", json={"trigger_type": "MANUAL"})
    assert r_build.status_code == 201
    b_id = r_build.json()["id"]
    assert r_build.json()["status"] == "PENDING"

    for _ in range(3):
        r_step = client.post(f"/builds/{b_id}/run-next")
        assert r_step.status_code == 200
        if r_step.json()["status"] in ("SUCCESS", "FAILED", "CANCELLED"):
            break

    assert client.get(f"/builds/{b_id}").json()["status"] == "SUCCESS"

    r_logs = client.get(f"/builds/{b_id}/logs")
    assert r_logs.status_code == 200
    assert len(r_logs.json()) >= 4


def test_04_build_cancel_and_webhook_with_metrics():
    p_id = client.post(
        "/pipelines",
        json={"name": "wh-pipe", "config": VALID_YAML, "config_format": "yaml"},
    ).json()["id"]

    b_cancel = client.post(f"/pipelines/{p_id}/builds", json={"trigger_type": "MANUAL"}).json()
    r_cancel = client.post(f"/builds/{b_cancel['id']}/cancel")
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "CANCELLED"

    r_wh = client.post(
        "/webhooks/git-push",
        json={"pipeline_name": "wh-pipe", "branch": "main", "commit_sha": "1234567"},
    )
    assert r_wh.status_code == 201
    assert r_wh.json()["trigger_type"] == "WEBHOOK"

    r_metrics = client.get("/metrics")
    assert r_metrics.status_code == 200
    data = r_metrics.json()
    assert data["pipelines_total"] == 1
    assert data["builds_total"] == 2


# --- 2. Ошибочные сценарии (404, 409, 422) ---

def test_05_not_found_404_errors():
    assert client.get("/pipelines/9999").status_code == 404
    assert client.get("/builds/9999").status_code == 404
    assert client.post("/builds/9999/run-next").status_code == 404
    assert (
        client.post("/webhooks/git-push", json={"pipeline_name": "missing-pipe"}).status_code
        == 404
    )


def test_06_invalid_config_422_and_duplicate_name_409():
    r_bad = client.post(
        "/pipelines",
        json={"name": "bad-pipe", "config": "steps: []", "config_format": "yaml"},
    )
    assert r_bad.status_code == 422

    r_ok = client.post(
        "/pipelines",
        json={"name": "dup-pipe", "config": VALID_YAML, "config_format": "yaml"},
    )
    assert r_ok.status_code == 201

    r_dup = client.post(
        "/pipelines",
        json={"name": "dup-pipe", "config": VALID_YAML, "config_format": "yaml"},
    )
    assert r_dup.status_code == 409


def test_07_conflict_409_on_finished_build_and_failing_step():
    fail_yaml = (
        "steps:\n"
        "  - name: broken\n"
        "    image: python:3.12-slim\n"
        "    command: exit 1\n"
        "    position: 1\n"
    )
    p_id = client.post(
        "/pipelines",
        json={"name": "fail-pipe", "config": fail_yaml, "config_format": "yaml"},
    ).json()["id"]
    b_id = client.post(f"/pipelines/{p_id}/builds").json()["id"]

    r_run = client.post(f"/builds/{b_id}/run-next")
    assert r_run.status_code == 200
    assert r_run.json()["status"] == "FAILED"

    assert client.post(f"/builds/{b_id}/run-next").status_code == 409
    assert client.post(f"/builds/{b_id}/cancel").status_code == 409


# --- 3. Граничные случаи ---

def test_08_boundary_long_name_and_empty_name():
    assert (
        client.post(
            "/pipelines",
            json={"name": "", "config": VALID_YAML, "config_format": "yaml"},
        ).status_code
        == 422
    )

    long_name = "p" * 120
    r_long = client.post(
        "/pipelines",
        json={"name": long_name, "config": VALID_YAML, "config_format": "yaml"},
    )
    assert r_long.status_code == 201
    assert r_long.json()["name"] == long_name


def test_09_boundary_many_steps_in_pipeline():
    many_steps_lines = ["steps:"]
    for i in range(1, 51):
        many_steps_lines.append(f"  - name: step-{i}")
        many_steps_lines.append("    image: python:3.12-slim")
        many_steps_lines.append(f"    command: echo step-{i}")
        many_steps_lines.append(f"    position: {i}")
    cfg = "\n".join(many_steps_lines) + "\n"

    res = client.post(
        "/pipelines",
        json={"name": "fifty-steps", "config": cfg, "config_format": "yaml"},
    )
    assert res.status_code == 201
    assert len(res.json()["steps"]) == 50


def test_10_boundary_duplicate_step_position_rejected():
    dup_pos_yaml = (
        "steps:\n"
        "  - name: s1\n"
        "    image: python:3.12-slim\n"
        "    command: echo 1\n"
        "    position: 1\n"
        "  - name: s2\n"
        "    image: python:3.12-slim\n"
        "    command: echo 2\n"
        "    position: 1\n"
    )
    res = client.post(
        "/pipelines",
        json={"name": "dup-pos", "config": dup_pos_yaml, "config_format": "yaml"},
    )
    assert res.status_code == 422
