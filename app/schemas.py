from datetime import datetime
from typing import List, Optional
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


class HealthResponse(BaseModel):
    status: str
    service: str