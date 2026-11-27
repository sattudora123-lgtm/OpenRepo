import json
import shutil
from pathlib import Path

import pytest

from app.config import BACKUPS_DIR
from app.database import Base, SessionLocal, engine
from app.engine.ai.agent import AgentError, CodeAgent, extract_json_object
from app.engine.parser import parse_code_file
from app.models import Analysis, CodeChange, Repository
from app.schemas.agent import AgentEdit


class FakeLLM:
    provider = "openai"
    model = "fake-model"

    def __init__(self, payload):
        self.payload = payload

    def complete(self, system_prompt, user_prompt):
        return json.dumps(self.payload)


def build_agent(tmp_path: Path, files: dict[str, str]) -> CodeAgent:
    for rel_path, content in files.items():
        target = tmp_path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    parsed = {
        rel_path: parse_code_file(tmp_path / rel_path, rel_path)
        for rel_path in files
    }
    parsed = {key: value for key, value in parsed.items() if value}
    analysis_data = {
        "metrics": {
            "total_files": len(parsed),
            "total_lines": sum(file.lines_of_code for file in parsed.values()),
            "modularity_score": 91,
        },
        "cycles": [],
        "graph": None,
    }
    return CodeAgent(tmp_path, parsed, analysis_data)


def test_extract_json_object_handles_fences():
    assert extract_json_object('```json\n{"summary": "ok"}\n```') == {"summary": "ok"}


def test_plan_builds_diff_and_rejects_traversal(tmp_path):
    agent = build_agent(tmp_path, {"app.py": "def hello():\n    return 1\n"})

    new_content = 'def hello():\n    """Return one."""\n    return 1\n'
    llm = FakeLLM(
        {
            "summary": "Document hello",
            "steps": ["Read app.py", "Add a docstring"],
            "edits": [
                {
                    "path": "app.py",
                    "action": "update",
                    "content": new_content,
                    "reason": "Adds missing documentation.",
                }
            ],
        }
    )

    plan = agent.plan("Add a docstring to hello", llm, selected_file="app.py")
    assert plan.edits[0].path == "app.py"
    assert plan.edits[0].additions >= 1
    assert '"""Return one."""' in plan.edits[0].diff
    assert plan.total_additions >= 1

    traversal = FakeLLM(
        {
            "summary": "escape",
            "steps": [],
            "edits": [
                {"path": "../evil.py", "action": "create", "content": "print('x')"}
            ],
        }
    )
    with pytest.raises(AgentError):
        agent.plan("escape the repo", traversal)


def test_apply_creates_backup_and_undo_restores(tmp_path):
    Base.metadata.create_all(bind=engine)
    agent = build_agent(tmp_path, {"app.py": "def hello():\n    return 1\n"})

    db = SessionLocal()
    repo = Repository(
        name="Agent Test Repo",
        extracted_path=str(tmp_path),
        source_type="zip",
        status="pending",
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)
    analysis = Analysis(repository_id=repo.id, status="completed")
    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    try:
        edit = AgentEdit(
            path="app.py",
            action="update",
            content="def hello():\n    return 2\n",
            reason="Change return value",
        )
        result = agent.apply([edit], "Change return value", db, analysis)

        assert result.applied[0].path == "app.py"
        assert result.backup_dir is not None
        assert (tmp_path / "app.py").read_text(encoding="utf-8").endswith("return 2\n")
        assert Path(result.backup_dir, "app.py").exists()
        assert db.query(CodeChange).filter(CodeChange.repository_id == repo.id).count() == 1

        undo = agent.undo_last(db, analysis)
        assert (tmp_path / "app.py").read_text(encoding="utf-8").endswith("return 1\n")
        assert undo.applied[0].path == "app.py"
        assert db.query(CodeChange).filter(CodeChange.repository_id == repo.id).count() == 0
    finally:
        db.delete(repo)
        db.commit()
        db.close()
        shutil.rmtree(BACKUPS_DIR / repo.id, ignore_errors=True)


def test_apply_rejects_path_outside_repository(tmp_path):
    Base.metadata.create_all(bind=engine)
    agent = build_agent(tmp_path, {"app.py": "print('safe')\n"})

    db = SessionLocal()
    repo = Repository(
        name="Agent Traversal Test",
        extracted_path=str(tmp_path),
        source_type="zip",
        status="pending",
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)
    analysis = Analysis(repository_id=repo.id, status="completed")
    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    try:
        with pytest.raises(AgentError):
            agent.apply(
                [AgentEdit(path="../outside.py", action="create", content="bad")],
                "escape",
                db,
                analysis,
            )
        assert not (tmp_path.parent / "outside.py").exists()
    finally:
        db.delete(repo)
        db.commit()
        db.close()
