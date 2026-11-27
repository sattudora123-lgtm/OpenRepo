import os
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Analysis, CodeChange, Repository
from app.schemas.ai import AIQuestionRequest, AIAnswerResponse, ExplainArchitectureResponse
from app.schemas.agent import (
    AgentApplyRequest,
    AgentApplyResponse,
    AgentPlanRequest,
    AgentPlanResponse,
    ChangeRecord,
    InstallAdapterRequest,
    ProviderDetectRequest,
)
from app.engine.parser import parse_code_file
from app.engine.analyzer.dependency import DependencyAnalyzer
from app.engine.ai.service import AIService
from app.engine.ai.agent import AgentError, CodeAgent
from app.engine.ai.llm import LLMClient, LLMConfig, LLMError
from app.engine.ai.providers import (
    PROVIDER_SPECS,
    detect_provider,
    get_spec,
    optional_package_installed,
    public_catalog,
)
from app.engine.ingestion import IGNORE_DIRS, IGNORE_EXTENSIONS

router = APIRouter(prefix="/ai", tags=["AI Codebase Intelligence"])


def _env_key(provider_name: str) -> str | None:
    mapping = {
        "openai": settings.OPENAI_API_KEY,
        "custom": settings.OPENAI_API_KEY,
        "gemini": settings.GEMINI_API_KEY,
        "nvidia": settings.NVIDIA_API_KEY,
        "anthropic": settings.ANTHROPIC_API_KEY,
        "deepseek": settings.DEEPSEEK_API_KEY,
        "openrouter": settings.OPENROUTER_API_KEY,
        "grok": settings.XAI_API_KEY,
        "groq": settings.GROQ_API_KEY,
    }
    value = mapping.get(provider_name)
    return value.strip() if value else None


def resolve_llm(
    provider: str | None = Header(None, alias="X-AI-Provider"),
    api_key: str | None = Header(None, alias="X-AI-Key"),
    model: str | None = Header(None, alias="X-AI-Model"),
    base_url: str | None = Header(None, alias="X-AI-Base-URL"),
) -> LLMClient | None:
    """Build a per-request LLM client from the caller's headers.

    Keys sent from the UI always win. If the caller sends no key, the matching
    server-side environment key is used when set. Keys are never persisted.
    """
    provider_name = (provider or "openai").strip().lower()
    if get_spec(provider_name) is None:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported AI provider '{provider_name}'. Choose one from /api/v1/ai/providers.",
        )

    key = (api_key or "").strip() or _env_key(provider_name)
    if not key:
        return None

    return LLMClient(
        LLMConfig(
            provider=provider_name,
            api_key=key,
            model=model,
            base_url=base_url,
        )
    )


def get_analysis_or_404(analysis_id: str, db: Session) -> Analysis:
    analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return analysis


def get_ai_service(analysis_id: str, db: Session) -> AIService:
    analysis = get_analysis_or_404(analysis_id, db)
    repo = db.query(Repository).filter(Repository.id == analysis.repository_id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")

    repo_dir = Path(repo.extracted_path)
    if not repo_dir.exists():
        raise HTTPException(status_code=404, detail="Extracted repository directory not found")

    parsed_files = {}
    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        for file in files:
            ext = os.path.splitext(file)[1].lower()
            if ext in IGNORE_EXTENSIONS:
                continue

            abs_path = Path(root) / file
            rel_path = abs_path.relative_to(repo_dir).as_posix()
            parsed = parse_code_file(abs_path, rel_path)
            if parsed:
                parsed_files[rel_path] = parsed

    analyzer = DependencyAnalyzer(repo_dir, parsed_files)
    analysis_result = analyzer.analyze()
    analysis_result["languages"] = analysis.languages or {}
    analysis_result["frameworks"] = analysis.frameworks or []

    return AIService(repo_dir, parsed_files, analysis_result)


def get_agent(analysis_id: str, db: Session) -> CodeAgent:
    service = get_ai_service(analysis_id, db)
    return CodeAgent(service.repo_root, service.parsed_files, service.analysis_data)


# --- Provider configuration & auto-detection -----------------------------


@router.get("/providers")
def list_providers(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return public_catalog()


@router.post("/detect-provider")
async def detect_key_provider(payload: ProviderDetectRequest, response: Response):
    """Identify the provider from a key without storing or logging it."""
    response.headers["Cache-Control"] = "no-store"
    try:
        return await detect_provider(payload.api_key, payload.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/install-adapter")
def install_adapter(payload: InstallAdapterRequest):
    """Install an optional provider adapter package, if one is declared.

    Only packages explicitly listed in the provider catalog can be installed.
    This endpoint runs on the local machine and is user-initiated.
    """
    spec = get_spec(payload.provider)
    if not spec or not spec.optional_package:
        raise HTTPException(
            status_code=400,
            detail="This provider has no optional adapter package to install.",
        )

    package = spec.optional_package
    if optional_package_installed(spec):
        return {
            "ok": True,
            "installed": True,
            "package": package,
            "message": f"'{package}' is already installed.",
        }

    try:
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-input",
                package,
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="Dependency installation timed out.")
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not start pip: {exc}")

    installed = optional_package_installed(spec)
    output = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
    return {
        "ok": completed.returncode == 0 and installed,
        "installed": installed,
        "package": package,
        "message": output[-4000:] or f"pip exited with code {completed.returncode}.",
    }


@router.post("/validate-key")
def validate_key(llm: LLMClient | None = Depends(resolve_llm)):
    """Cheap round-trip used by the UI to confirm a key/model combination works."""
    if llm is None:
        raise HTTPException(status_code=400, detail="No API key provided")

    try:
        reply = llm.complete(
            "You are a connectivity check. Reply with exactly one word: OK",
            "Reply with: OK",
        )
    except LLMError as exc:
        return {
            "ok": False,
            "provider": llm.provider,
            "model": llm.model,
            "error": str(exc),
        }

    return {
        "ok": True,
        "provider": llm.provider,
        "model": llm.model,
        "message": reply[:200],
    }


# --- Read-only intelligence ----------------------------------------------


@router.get("/{analysis_id}/architecture", response_model=ExplainArchitectureResponse)
def explain_architecture(analysis_id: str, db: Session = Depends(get_db)):
    service = get_ai_service(analysis_id, db)
    return service.explain_architecture()


@router.post("/{analysis_id}/ask", response_model=AIAnswerResponse)
def ask_question(
    analysis_id: str,
    payload: AIQuestionRequest,
    db: Session = Depends(get_db),
    llm: LLMClient | None = Depends(resolve_llm),
):
    service = get_ai_service(analysis_id, db)
    return service.answer_question(
        payload.question,
        selected_node_id=payload.selected_node_id,
        llm=llm,
    )


@router.get("/{analysis_id}/explain-file", response_model=AIAnswerResponse)
def explain_file(
    analysis_id: str,
    path: str = Query(..., description="Relative file path"),
    db: Session = Depends(get_db),
    llm: LLMClient | None = Depends(resolve_llm),
):
    service = get_ai_service(analysis_id, db)
    norm_path = path.replace("\\", "/").lstrip("/")
    return service.explain_file(norm_path, llm=llm)


# --- Code-editing agent --------------------------------------------------


@router.post("/{analysis_id}/agent/plan", response_model=AgentPlanResponse)
def plan_code_change(
    analysis_id: str,
    payload: AgentPlanRequest,
    db: Session = Depends(get_db),
    llm: LLMClient | None = Depends(resolve_llm),
):
    if llm is None:
        raise HTTPException(
            status_code=400,
            detail="Code editing needs a BYOK model key. Open AI settings and add a provider key.",
        )

    agent = get_agent(analysis_id, db)
    try:
        return agent.plan(
            payload.instruction,
            llm,
            selected_file=payload.selected_file,
            max_files=payload.max_files,
        )
    except AgentError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/{analysis_id}/agent/apply", response_model=AgentApplyResponse)
def apply_code_change(
    analysis_id: str,
    payload: AgentApplyRequest,
    db: Session = Depends(get_db),
):
    analysis = get_analysis_or_404(analysis_id, db)
    agent = get_agent(analysis_id, db)
    try:
        return agent.apply(payload.edits, payload.summary, db, analysis)
    except AgentError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/{analysis_id}/agent/undo", response_model=AgentApplyResponse)
def undo_code_change(analysis_id: str, db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(analysis_id, db)
    agent = get_agent(analysis_id, db)
    try:
        return agent.undo_last(db, analysis)
    except AgentError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/{analysis_id}/changes", response_model=list[ChangeRecord])
def list_code_changes(analysis_id: str, db: Session = Depends(get_db)):
    analysis = get_analysis_or_404(analysis_id, db)
    records = (
        db.query(CodeChange)
        .filter(CodeChange.repository_id == analysis.repository_id)
        .order_by(CodeChange.created_at.desc())
        .limit(30)
        .all()
    )
    return [
        ChangeRecord(
            id=record.id,
            summary=record.summary,
            changes=record.changes or [],
            backup_dir=record.backup_dir,
            analysis_id=record.analysis_id,
            created_at=record.created_at,
        )
        for record in records
    ]


# Ensure the registry is imported for callers that introspect it in tests.
__all__ = ["router", "PROVIDER_SPECS"]
