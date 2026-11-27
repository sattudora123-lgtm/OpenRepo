from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Analysis, GraphData, Repository
from app.schemas.graph import GraphResponse, FileContentResponse
from app.engine.parser import parse_code_file
from app.engine.ingestion import is_safe_path

router = APIRouter(prefix="/graph", tags=["Architecture Graph"])

@router.get("/{analysis_id}", response_model=GraphResponse)
def get_graph_data(analysis_id: str, db: Session = Depends(get_db)):
    analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")

    graph_data = db.query(GraphData).filter(GraphData.analysis_id == analysis_id).first()
    if not graph_data:
        raise HTTPException(status_code=404, detail="Graph data not found for this analysis")

    return GraphResponse(
        analysis_id=analysis.id,
        repository_id=analysis.repository_id,
        nodes=graph_data.nodes or [],
        edges=graph_data.edges or [],
        cycles=graph_data.cycles or [],
        clusters=graph_data.clusters or [],
        file_tree=graph_data.file_tree or {},
        metrics=analysis.metrics or {}
    )

@router.get("/{analysis_id}/file", response_model=FileContentResponse)
def get_file_details(
    analysis_id: str,
    path: str = Query(..., description="Relative file path"),
    db: Session = Depends(get_db)
):
    analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")

    repo = db.query(Repository).filter(Repository.id == analysis.repository_id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")

    repo_dir = Path(repo.extracted_path)
    file_path = repo_dir / path.lstrip("/\\")

    if not is_safe_path(repo_dir, file_path) or not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")

    try:
        content = file_path.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not read file: {str(e)}")

    norm_rel = path.replace("\\", "/").lstrip("/")
    parsed = parse_code_file(file_path, norm_rel)

    # Inspect graph connections
    graph_data = db.query(GraphData).filter(GraphData.analysis_id == analysis_id).first()
    dependencies = []
    dependents = []
    is_circular = False

    if graph_data:
        for edge in graph_data.edges or []:
            if edge.get("source") == norm_rel:
                dependencies.append(edge.get("target"))
            elif edge.get("target") == norm_rel:
                dependents.append(edge.get("source"))

        for cycle in graph_data.cycles or []:
            if norm_rel in cycle.get("nodes", []):
                is_circular = True
                break

    return FileContentResponse(
        path=str(file_path),
        relative_path=norm_rel,
        language=parsed.language if parsed else "Plain Text",
        content=content,
        size_bytes=file_path.stat().st_size,
        lines_of_code=len(content.splitlines()),
        imports=[
            {"source": imp.source, "symbols": imp.symbols, "line": imp.line}
            for imp in (parsed.imports if parsed else [])
        ],
        exports=[
            {"name": exp.name, "kind": exp.kind, "line": exp.line}
            for exp in (parsed.exports if parsed else [])
        ],
        functions=[
            {"name": s.name, "kind": s.kind, "line_start": s.line_start, "line_end": s.line_end, "signature": s.signature}
            for s in (parsed.symbols if parsed else []) if s.kind == "function"
        ],
        classes=[
            {"name": s.name, "kind": s.kind, "line_start": s.line_start, "line_end": s.line_end, "signature": s.signature}
            for s in (parsed.symbols if parsed else []) if s.kind == "class"
        ],
        dependencies=dependencies,
        dependents=dependents,
        is_circular=is_circular
    )
