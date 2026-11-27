import os
from pathlib import Path
from app.engine.parser import parse_code_file
from app.engine.analyzer.dependency import DependencyAnalyzer

def test_cycle_and_orphan_detection():
    sample_dir = Path(__file__).resolve().parent.parent.parent / "sample_repos" / "sample-fullstack-app"
    assert sample_dir.exists(), "Sample directory must exist"

    parsed_files = {}
    for root, dirs, files in os.walk(sample_dir):
        for file in files:
            ext = os.path.splitext(file)[1].lower()
            if ext in (".py", ".ts", ".tsx", ".js", ".jsx"):
                abs_p = Path(root) / file
                rel_p = abs_p.relative_to(sample_dir).as_posix()
                parsed = parse_code_file(abs_p, rel_p)
                if parsed:
                    parsed_files[rel_p] = parsed

    analyzer = DependencyAnalyzer(sample_dir, parsed_files)
    result = analyzer.analyze()

    # Verify cycle between payment_service.py and order_service.py
    cycles = result["cycles"]
    assert len(cycles) > 0, "Should detect circular dependency"

    cycle_nodes = set(cycles[0]["nodes"])
    assert "backend/services/payment_service.py" in cycle_nodes
    assert "backend/services/order_service.py" in cycle_nodes

    # Verify disconnected modules
    disconnected = result["disconnected_nodes"]
    assert "backend/utils/legacy_calculator.py" in disconnected
    assert "frontend/src/utils/unused_math.ts" in disconnected
