import shutil
from pathlib import Path
from app.database import SessionLocal, Base, engine
from app.models import Repository, Analysis, GraphData
from app.engine.orchestrator import run_repository_analysis

def test_full_analysis_orchestration(tmp_path):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    sample_src = Path(__file__).resolve().parent.parent.parent / "sample_repos" / "sample-fullstack-app"
    test_target = tmp_path / "test_repo"
    shutil.copytree(sample_src, test_target)

    repo = Repository(
        name="Test Fullstack App",
        extracted_path=str(test_target),
        source_type="zip",
        status="pending"
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)

    analysis_id = run_repository_analysis(repo.id, db)
    assert analysis_id is not None

    db.refresh(repo)
    assert repo.status == "completed"

    analysis = db.query(Analysis).filter(Analysis.id == analysis_id).first()
    assert analysis is not None
    assert "Python" in analysis.languages
    assert "TypeScript" in analysis.languages

    graph_data = db.query(GraphData).filter(GraphData.analysis_id == analysis_id).first()
    assert graph_data is not None
    assert len(graph_data.nodes) > 5
    assert len(graph_data.edges) > 0
    assert len(graph_data.cycles) > 0
    assert graph_data.file_tree["type"] == "directory"

    db.close()
