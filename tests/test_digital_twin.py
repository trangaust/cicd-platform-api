from fastapi.testclient import TestClient
from app.main import app
from ml.digital_twin import digital_twin


client = TestClient(app)


def test_twin_dataset_and_metrics():
    metrics = digital_twin.train(n_samples=1000)
    assert metrics.samples_count == 1000
    assert metrics.r2_test > 0.85
    assert metrics.mae_test >= 0.0
    assert metrics.rmse_test >= 0.0


def test_predict_endpoint_success():
    resp = client.post(
        "/predict",
        json={
            "steps_count": 6,
            "commands_complexity": 5.5,
            "retry_cycles": 1,
            "concurrent_jobs": 2,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["predicted_verification_time_sec"] > 0
    assert data["confidence_interval_95_sec"]["lower"] <= data["predicted_verification_time_sec"]
    assert data["predicted_verification_time_sec"] <= data["confidence_interval_95_sec"]["upper"]


def test_predict_endpoint_validation_error():
    resp = client.post(
        "/predict",
        json={
            "steps_count": 0,
            "commands_complexity": 5.5,
            "retry_cycles": 0,
            "concurrent_jobs": 1,
        },
    )
    assert resp.status_code == 422


def test_twin_visualization_page():
    resp = client.get("/twin")
    assert resp.status_code == 200
    assert "Цифровой двойник" in resp.text
