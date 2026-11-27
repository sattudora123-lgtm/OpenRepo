import os
import re
from pathlib import Path
from typing import Any
from app.schemas.ai import SourceEvidence
from app.engine.parser.base import ParsedFile

class CodebaseRetriever:
    def __init__(self, repo_root: Path, parsed_files: dict[str, ParsedFile]):
        self.repo_root = repo_root
        self.parsed_files = parsed_files

    def search_relevant_files(self, query: str, top_k: int = 5) -> list[tuple[str, float]]:
        """Keyword & symbol search across file paths, symbols, imports, and exports."""
        query_terms = [t.lower() for t in re.findall(r"\w+", query) if len(t) > 2]
        if not query_terms:
            return [(k, 1.0) for k in list(self.parsed_files.keys())[:top_k]]

        scores: list[tuple[str, float]] = []

        for rel_path, parsed in self.parsed_files.items():
            score = 0.0
            path_lower = rel_path.lower()

            for term in query_terms:
                # Path matching
                if term in path_lower:
                    score += 5.0
                # Symbol matching
                for sym in parsed.symbols:
                    if term in sym.name.lower():
                        score += 8.0
                # Export matching
                for exp in parsed.exports:
                    if term in exp.name.lower():
                        score += 6.0
                # Import matching
                for imp in parsed.imports:
                    if term in imp.source.lower():
                        score += 2.0
                    for s in imp.symbols:
                        if term in s.lower():
                            score += 3.0

            if score > 0:
                scores.append((rel_path, score))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def extract_evidence(self, rel_path: str, query: str | None = None, max_lines: int = 25) -> SourceEvidence | None:
        """Extracts concrete snippet evidence from a file."""
        file_path = self.repo_root / rel_path
        if not file_path.exists() or not file_path.is_file():
            return None

        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return None

        lines = content.splitlines()
        if not lines:
            return None

        query_terms = [t.lower() for t in re.findall(r"\w+", query or "") if len(t) > 2]

        # Find best matching line
        best_line = 0
        best_score = -1

        for idx, line in enumerate(lines):
            score = 0
            line_lower = line.lower()
            for term in query_terms:
                if term in line_lower:
                    score += 1
            if score > best_score:
                best_score = score
                best_line = idx

        # Extract window around best line
        half_window = max_lines // 2
        start_idx = max(0, best_line - half_window)
        end_idx = min(len(lines), start_idx + max_lines)
        snippet_lines = lines[start_idx:end_idx]

        parsed = self.parsed_files.get(rel_path)
        symbol_name = parsed.symbols[0].name if parsed and parsed.symbols else None

        return SourceEvidence(
            file_path=rel_path,
            line_start=start_idx + 1,
            line_end=end_idx,
            symbol_name=symbol_name,
            snippet="\n".join(snippet_lines)
        )
