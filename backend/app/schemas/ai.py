from pydantic import BaseModel

class SourceEvidence(BaseModel):
    file_path: str
    line_start: int | None = None
    line_end: int | None = None
    symbol_name: str | None = None
    snippet: str

class AIQuestionRequest(BaseModel):
    question: str
    selected_node_id: str | None = None
    scope: str = "repository"  # 'repository', 'file', 'architecture', 'feature'

class AIAnswerResponse(BaseModel):
    question: str
    answer: str
    confidence: str = "high"  # 'high', 'medium', 'inferred'
    evidences: list[SourceEvidence] = []
    related_files: list[str] = []
    key_symbols: list[str] = []

class ExplainArchitectureResponse(BaseModel):
    overview: str
    key_components: list[dict[str, str]]
    patterns: list[str]
    entrypoints: list[str]
    data_flow: str
    potential_hotspots: list[str]
    evidences: list[SourceEvidence] = []
