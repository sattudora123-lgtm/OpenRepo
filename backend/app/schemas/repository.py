from datetime import datetime
from pydantic import BaseModel, Field

class RepositoryCreateGitHub(BaseModel):
    github_url: str = Field(..., description="GitHub repository URL (e.g., https://github.com/owner/repo)")
    name: str | None = None
    description: str | None = None

class RepositoryResponse(BaseModel):
    id: str
    name: str
    description: str | None
    source_type: str
    github_url: str | None
    status: str
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    latest_analysis_id: str | None = None
    metrics_summary: dict | None = None

    class Config:
        from_attributes = True

class RepositoryDetail(RepositoryResponse):
    languages: dict | None = None
    frameworks: list | None = None
    metrics: dict | None = None
    dependency_summary: dict | None = None
