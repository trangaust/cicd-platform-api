from dataclasses import dataclass
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split


DATA_PATH = Path("ml/dataset_1000.csv")


@dataclass
class ModelMetrics:
    r2_train: float
    r2_test: float
    mae_test: float
    rmse_test: float
    samples_count: int
    coefficients: dict[str, float]
    intercept: float


class DigitalTwinService:
    """Цифровой двойник для прогнозирования времени верификации/выполнения пайплайна."""

    FEATURE_COLUMNS = [
        "steps_count",
        "commands_complexity",
        "retry_cycles",
        "concurrent_jobs",
    ]
    TARGET_COLUMN = "verification_time_sec"

    def __init__(self) -> None:
        self.model = LinearRegression()
        self.metrics: ModelMetrics | None = None
        self.df: pd.DataFrame | None = None

    def generate_dataset(self, n_samples: int = 1000, seed: int = 42) -> pd.DataFrame:
        rng = np.random.default_rng(seed)

        steps_count = rng.integers(1, 25, size=n_samples)
        commands_complexity = np.round(rng.uniform(1.0, 10.0, size=n_samples), 2)
        retry_cycles = rng.integers(0, 6, size=n_samples)
        concurrent_jobs = rng.integers(1, 9, size=n_samples)

        noise = rng.normal(0.0, 1.2, size=n_samples)
        verification_time_sec = (
            1.8
            + 0.65 * steps_count
            + 1.45 * commands_complexity
            + 2.30 * retry_cycles
            + 0.40 * concurrent_jobs
            + noise
        )
        verification_time_sec = np.clip(verification_time_sec, 0.5, None)

        df = pd.DataFrame(
            {
                "steps_count": steps_count,
                "commands_complexity": commands_complexity,
                "retry_cycles": retry_cycles,
                "concurrent_jobs": concurrent_jobs,
                self.TARGET_COLUMN: np.round(verification_time_sec, 3),
            }
        )
        DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(DATA_PATH, index=False)
        self.df = df
        return df

    def train(self, n_samples: int = 1000) -> ModelMetrics:
        df = self.generate_dataset(n_samples=n_samples)
        X = df[self.FEATURE_COLUMNS]
        y = df[self.TARGET_COLUMN]

        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42, shuffle=True
        )

        self.model.fit(X_train, y_train)

        pred_train = self.model.predict(X_train)
        pred_test = self.model.predict(X_test)

        r2_train = float(r2_score(y_train, pred_train))
        r2_test = float(r2_score(y_test, pred_test))
        mae_test = float(mean_absolute_error(y_test, pred_test))
        rmse_test = float(np.sqrt(mean_squared_error(y_test, pred_test)))

        coefs = {
            col: round(float(coef), 4)
            for col, coef in zip(self.FEATURE_COLUMNS, self.model.coef_)
        }

        self.metrics = ModelMetrics(
            r2_train=round(r2_train, 4),
            r2_test=round(r2_test, 4),
            mae_test=round(mae_test, 4),
            rmse_test=round(rmse_test, 4),
            samples_count=len(df),
            coefficients=coefs,
            intercept=round(float(self.model.intercept_), 4),
        )
        return self.metrics

    def predict(
        self,
        steps_count: int,
        commands_complexity: float,
        retry_cycles: int,
        concurrent_jobs: int,
    ) -> dict:
        if self.metrics is None:
            self.train()

        row = pd.DataFrame(
            [
                {
                    "steps_count": steps_count,
                    "commands_complexity": commands_complexity,
                    "retry_cycles": retry_cycles,
                    "concurrent_jobs": concurrent_jobs,
                }
            ]
        )
        predicted_sec = max(0.1, float(self.model.predict(row)[0]))
        margin = round(1.96 * (self.metrics.rmse_test if self.metrics else 1.2), 3)

        return {
            "predicted_verification_time_sec": round(predicted_sec, 3),
            "confidence_interval_95_sec": {
                "lower": round(max(0.1, predicted_sec - margin), 3),
                "upper": round(predicted_sec + margin, 3),
            },
            "model_metrics": {
                "r2_test": self.metrics.r2_test if self.metrics else None,
                "mae_test": self.metrics.mae_test if self.metrics else None,
                "rmse_test": self.metrics.rmse_test if self.metrics else None,
            },
        }


digital_twin = DigitalTwinService()
digital_twin.train(n_samples=1000)
