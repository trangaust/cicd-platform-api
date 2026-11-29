from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class StepOut(BaseModel):
    id: int
    name: str
    image: str
    command: str
    position: int

    class Config:
        from_attributes = True


class PipelineCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    config: str = Field(..., min_length=1)
    config_format: str = Field(default="yaml")


class PipelineUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    config: Optional[str] = Field(default=None, min_length=1)
    config_format: Optional[str] = Field(default=None)


class PipelineOut(BaseModel):
    id: int
    name: str
    config: str
    config_format: str
    created_at: datetime
    updated_at: datetime
    steps: List[StepOut] = []

    class Config:
        from_attributes = True


class ValidateConfigRequest(BaseModel):
    config: str = Field(..., min_length=1)
    config_format: str = Field(default="yaml")


class ValidateConfigResponse(BaseModel):
    valid: bool
    errors: List[str] = []


class LogEntryOut(BaseModel):
    id: int
    step_run_id: int
    created_at: datetime
    stream: str
    message: str

    class Config:
        from_attributes = True


class StepRunOut(BaseModel):
    id: int
    build_id: int
    step_id: int
    step_name: str
    image: str
    command: str
    position: int
    status: str
    exit_code: Optional[int] = None
    container_id: Optional[str] = None
    logs: List[LogEntryOut] = []

    class Config:
        from_attributes = True


class BuildOut(BaseModel):
    id: int
    pipeline_id: int
    number: int
    status: str
    trigger_type: str
    created_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    step_runs: List[StepRunOut] = []

    class Config:
        from_attributes = True


class TriggerBuildRequest(BaseModel):
    trigger_type: str = Field(default="MANUAL")


class GitPushWebhookRequest(BaseModel):
    pipeline_name: str = Field(..., min_length=1, max_length=120)
    branch: str = Field(default="main")
    commit_sha: Optional[str] = Field(default=None)


class MetricsResponse(BaseModel):
    pipelines_total: int
    builds_total: int
    builds_by_status: Dict[str, int]


class HealthResponse(BaseModel):
    status: str
    service: str
