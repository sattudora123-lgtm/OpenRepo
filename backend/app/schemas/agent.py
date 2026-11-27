from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AgentPlanRequest(BaseModel):
    instruction: str = Field(..., min_length=3, max_length=8000)
    selected_file: str | None = None
    max_files: int = Field(default=5, ge=1, le=8)


class AgentEdit(BaseModel):
    path: str
    action: Literal["create", "update", "delete"] = "update"
    content: str | None = None
    reason: str | None = None


class PlannedEdit(AgentEdit):
    diff: str = ""
    additions: int = 0
    deletions: int = 0
    exists: bool = False
    language: str | None = None


class AgentPlanResponse(BaseModel):
    instruction: str
    summary: str
    steps: list[str] = []
    edits: list[PlannedEdit]
    total_additions: int = 0
    total_deletions: int = 0
    provider: str
    model: str


class AgentApplyRequest(BaseModel):
    summary: str = ""
    steps: list[str] = []
    edits: list[AgentEdit]


class AppliedEdit(BaseModel):
    path: str
    action: str
    additions: int = 0
    deletions: int = 0


class AgentApplyResponse(BaseModel):
    applied: list[AppliedEdit]
    summary: str
    backup_dir: str | None = None
    previous_analysis_id: str | None = None
    analysis_id: str | None = None
    repository_id: str
    reanalyzed: bool = False
    reanalysis_error: str | None = None
    total_additions: int = 0
    total_deletions: int = 0


class ChangeRecord(BaseModel):
    id: str
    summary: str
    changes: list[dict] = []
    backup_dir: str | None = None
    analysis_id: str | None = None
    created_at: datetime


class ProviderDetectRequest(BaseModel):
    api_key: str = Field(..., min_length=1)
    base_url: str | None = None


class InstallAdapterRequest(BaseModel):
    provider: str
