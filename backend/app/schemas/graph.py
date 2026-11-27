from typing import Any
from pydantic import BaseModel

class NodeData(BaseModel):
    id: str
    label: str
    path: str
    relative_path: str
    type: str  # 'file', 'directory', 'module', 'component', 'service', 'model', 'entrypoint'
    language: str | None = None
    lines_of_code: int = 0
    in_degree: int = 0
    out_degree: int = 0
    complexity_score: int = 0
    is_circular: bool = False
    is_disconnected: bool = False
    exports: list[str] = []
    imports: list[str] = []
    cluster: str | None = None
    summary: str | None = None

class ReactFlowNode(BaseModel):
    id: str
    type: str = "customNode"
    position: dict[str, float]
    data: NodeData

class ReactFlowEdge(BaseModel):
    id: str
    source: str
    target: str
    animated: bool = False
    type: str = "customEdge"
    data: dict[str, Any] = {}

class CycleInfo(BaseModel):
    cycle_id: str
    nodes: list[str]
    length: int
    severity: str = "warning"  # 'warning', 'critical'

class GraphResponse(BaseModel):
    analysis_id: str
    repository_id: str
    nodes: list[ReactFlowNode]
    edges: list[ReactFlowEdge]
    cycles: list[CycleInfo]
    clusters: list[dict[str, Any]]
    file_tree: dict[str, Any]
    metrics: dict[str, Any]

class FileContentResponse(BaseModel):
    path: str
    relative_path: str
    language: str
    content: str
    size_bytes: int
    lines_of_code: int
    imports: list[dict[str, Any]]
    exports: list[dict[str, Any]]
    functions: list[dict[str, Any]]
    classes: list[dict[str, Any]]
    dependencies: list[str]
    dependents: list[str]
    is_circular: bool
