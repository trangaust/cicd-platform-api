from datetime import datetime
from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from app.database import Base


class Pipeline(Base):
    __tablename__ = "pipelines"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False, unique=True, index=True)
    config = Column(Text, nullable=False)
    config_format = Column(String(10), nullable=False, default="yaml")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    steps = relationship(
        "Step", back_populates="pipeline", cascade="all, delete-orphan"
    )
    builds = relationship(
        "Build", back_populates="pipeline", cascade="all, delete-orphan"
    )


class Step(Base):
    __tablename__ = "steps"
    __table_args__ = (
        UniqueConstraint("pipeline_id", "position", name="uq_step_pipeline_position"),
        Index("ix_steps_pipeline_id", "pipeline_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    pipeline_id = Column(
        Integer, ForeignKey("pipelines.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(120), nullable=False)
    image = Column(String(200), nullable=False)
    command = Column(Text, nullable=False)
    position = Column(Integer, nullable=False)

    pipeline = relationship("Pipeline", back_populates="steps")


class Build(Base):
    __tablename__ = "builds"
    __table_args__ = (
        Index("ix_builds_pipeline_id", "pipeline_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    pipeline_id = Column(
        Integer, ForeignKey("pipelines.id", ondelete="CASCADE"), nullable=False
    )
    number = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, default="PENDING")
    trigger_type = Column(String(20), nullable=False, default="MANUAL")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)

    pipeline = relationship("Pipeline", back_populates="builds")
    step_runs = relationship(
        "StepRun", back_populates="build", cascade="all, delete-orphan"
    )


class StepRun(Base):
    __tablename__ = "step_runs"
    __table_args__ = (
        Index("ix_step_runs_build_id", "build_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    build_id = Column(
        Integer, ForeignKey("builds.id", ondelete="CASCADE"), nullable=False
    )
    step_id = Column(Integer, nullable=False)
    step_name = Column(String(120), nullable=False)
    image = Column(String(200), nullable=False)
    command = Column(Text, nullable=False)
    position = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, default="PENDING")
    exit_code = Column(Integer, nullable=True)
    container_id = Column(String(120), nullable=True)

    build = relationship("Build", back_populates="step_runs")
    logs = relationship(
        "LogEntry", back_populates="step_run", cascade="all, delete-orphan"
    )


class LogEntry(Base):
    __tablename__ = "log_entries"
    __table_args__ = (
        Index("ix_log_entries_step_run_id", "step_run_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    step_run_id = Column(
        Integer, ForeignKey("step_runs.id", ondelete="CASCADE"), nullable=False
    )
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    stream = Column(String(16), nullable=False, default="stdout")
    message = Column(Text, nullable=False)

    step_run = relationship("StepRun", back_populates="logs")
