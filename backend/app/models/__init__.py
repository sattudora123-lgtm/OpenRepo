import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime, ForeignKey, Text, JSON
from sqlalchemy.orm import relationship
from app.database import Base


def generate_uuid():
    return str(uuid.uuid4())


class Repository(Base):
    __tablename__ = "repositories"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    source_type = Column(String(50), default="zip")  # 'zip', 'github'
    github_url = Column(String(500), nullable=True)
    extracted_path = Column(String(500), nullable=False)
    status = Column(String(50), default="pending")  # 'pending', 'processing', 'completed', 'failed'
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    analyses = relationship("Analysis", back_populates="repository", cascade="all, delete-orphan", order_by="desc(Analysis.created_at)")
    code_changes = relationship("CodeChange", back_populates="repository", cascade="all, delete-orphan")


class Analysis(Base):
    __tablename__ = "analyses"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    repository_id = Column(String(36), ForeignKey("repositories.id"), nullable=False, index=True)
    status = Column(String(50), default="processing")
    languages = Column(JSON, default=dict)
    frameworks = Column(JSON, default=list)
    metrics = Column(JSON, default=dict)  # total_files, total_lines, circular_count, disconnected_count, etc.
    dependency_summary = Column(JSON, default=dict)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime, nullable=True)

    repository = relationship("Repository", back_populates="analyses")
    graph = relationship("GraphData", back_populates="analysis", uselist=False, cascade="all, delete-orphan")


class GraphData(Base):
    __tablename__ = "graph_data"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    analysis_id = Column(String(36), ForeignKey("analyses.id"), unique=True, nullable=False, index=True)
    nodes = Column(JSON, default=list)
    edges = Column(JSON, default=list)
    cycles = Column(JSON, default=list)
    clusters = Column(JSON, default=list)
    file_tree = Column(JSON, default=dict)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    analysis = relationship("Analysis", back_populates="graph")


class CodeChange(Base):
    """Audit trail for local agent edits. Backups live in storage/backups."""

    __tablename__ = "code_changes"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    repository_id = Column(String(36), ForeignKey("repositories.id"), nullable=False, index=True)
    analysis_id = Column(String(36), nullable=True, index=True)
    summary = Column(Text, nullable=False)
    changes = Column(JSON, default=list)
    backup_dir = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    repository = relationship("Repository", back_populates="code_changes")
