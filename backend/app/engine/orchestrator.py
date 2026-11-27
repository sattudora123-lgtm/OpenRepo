import os
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy.orm import Session

from app.models import Repository, Analysis, GraphData
from app.engine.detector import detect_languages_and_frameworks
from app.engine.parser import parse_code_file
from app.engine.analyzer.dependency import DependencyAnalyzer
from app.engine.graph.generator import GraphGenerator
from app.engine.ingestion import IGNORE_DIRS, IGNORE_EXTENSIONS

def run_repository_analysis(repo_id: str, db: Session) -> str:
    """
    Executes full static analysis pipeline synchronously or via background task.
    Returns analysis_id.
    """
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise ValueError(f"Repository with id {repo_id} not found.")

    repo.status = "processing"
    db.commit()

    repo_path = Path(repo.extracted_path)
    if not repo_path.exists():
        repo.status = "failed"
        repo.error_message = f"Repository path {repo.extracted_path} does not exist."
        db.commit()
        raise FileNotFoundError(repo.error_message)

    try:
        # 1. Language & Framework Detection
        languages, frameworks = detect_languages_and_frameworks(repo_path)

        # 2. Parse all code files
        parsed_files = {}
        for root, dirs, files in os.walk(repo_path):
            dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                if ext in IGNORE_EXTENSIONS:
                    continue

                abs_path = Path(root) / file
                rel_path = abs_path.relative_to(repo_path).as_posix()

                parsed = parse_code_file(abs_path, rel_path)
                if parsed:
                    parsed_files[rel_path] = parsed

        # 3. Dependency Analysis & Cycle Detection
        analyzer = DependencyAnalyzer(repo_path, parsed_files)
        analysis_result = analyzer.analyze()

        # 4. React Flow Graph & File Tree Generation
        generator = GraphGenerator(parsed_files, analysis_result)
        flow_data = generator.generate_flow_data()

        # 5. Persist to Database
        analysis = Analysis(
            repository_id=repo.id,
            status="completed",
            languages=languages,
            frameworks=frameworks,
            metrics=analysis_result["metrics"],
            dependency_summary={
                "confirmed_count": len(analysis_result["confirmed_edges"]),
                "external_dependencies": analysis_result["external_dependencies"],
                "cycles_count": len(analysis_result["cycles"]),
                "disconnected_count": len(analysis_result["disconnected_nodes"])
            },
            completed_at=datetime.now(timezone.utc)
        )
        db.add(analysis)
        db.flush()

        graph_data_record = GraphData(
            analysis_id=analysis.id,
            nodes=flow_data["nodes"],
            edges=flow_data["edges"],
            cycles=flow_data["cycles"],
            clusters=flow_data["clusters"],
            file_tree=flow_data["file_tree"]
        )
        db.add(graph_data_record)

        repo.status = "completed"
        repo.error_message = None
        db.commit()

        return analysis.id

    except Exception as e:
        db.rollback()
        repo.status = "failed"
        repo.error_message = str(e)
        db.commit()
        raise
