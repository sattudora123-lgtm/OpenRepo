import os
import json
from pathlib import Path
from app.engine.ingestion import IGNORE_DIRS, IGNORE_EXTENSIONS

EXT_TO_LANGUAGE = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".json": "JSON",
    ".html": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".md": "Markdown",
    ".yml": "YAML",
    ".yaml": "YAML",
    ".sql": "SQL",
    ".sh": "Shell",
    ".bash": "Shell",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
}

def detect_languages_and_frameworks(repo_root: Path) -> tuple[dict[str, dict], list[str]]:
    language_counts: dict[str, dict] = {}
    total_loc = 0
    frameworks = set()

    # Traverse files
    for root, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]

        for file in files:
            ext = os.path.splitext(file)[1].lower()
            if ext in IGNORE_EXTENSIONS:
                continue
            
            lang = EXT_TO_LANGUAGE.get(ext)
            if not lang:
                continue

            file_path = Path(root) / file
            try:
                with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                    loc = sum(1 for line in f if line.strip())
            except Exception:
                loc = 0

            if lang not in language_counts:
                language_counts[lang] = {"files": 0, "lines": 0, "percentage": 0.0}
            
            language_counts[lang]["files"] += 1
            language_counts[lang]["lines"] += loc
            total_loc += loc

            # Framework detection from specific file names
            if file == "package.json":
                try:
                    with open(file_path, "r", encoding="utf-8", errors="ignore") as pf:
                        pkg = json.load(pf)
                        all_deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
                        if "next" in all_deps:
                            frameworks.add("Next.js")
                        if "react" in all_deps:
                            frameworks.add("React")
                        if "vue" in all_deps:
                            frameworks.add("Vue")
                        if "svelte" in all_deps:
                            frameworks.add("Svelte")
                        if "express" in all_deps:
                            frameworks.add("Express")
                        if "@nestjs/core" in all_deps:
                            frameworks.add("NestJS")
                        if "tailwindcss" in all_deps:
                            frameworks.add("Tailwind CSS")
                        if "@xyflow/react" in all_deps or "reactflow" in all_deps:
                            frameworks.add("React Flow")
                except Exception:
                    pass

            elif file in ("requirements.txt", "Pipfile", "pyproject.toml", "setup.py"):
                try:
                    with open(file_path, "r", encoding="utf-8", errors="ignore") as rf:
                        content = rf.read().lower()
                        if "fastapi" in content:
                            frameworks.add("FastAPI")
                        if "django" in content:
                            frameworks.add("Django")
                        if "flask" in content:
                            frameworks.add("Flask")
                        if "sqlalchemy" in content:
                            frameworks.add("SQLAlchemy")
                        if "pydantic" in content:
                            frameworks.add("Pydantic")
                        if "torch" in content:
                            frameworks.add("PyTorch")
                        if "pandas" in content:
                            frameworks.add("Pandas")
                except Exception:
                    pass

    # Calculate percentages
    if total_loc > 0:
        for lang, stats in language_counts.items():
            stats["percentage"] = round((stats["lines"] / total_loc) * 100, 1)

    return language_counts, sorted(list(frameworks))
