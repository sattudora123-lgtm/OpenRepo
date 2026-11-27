import logging
from pathlib import Path
from typing import Any

from app.schemas.ai import AIAnswerResponse, ExplainArchitectureResponse, SourceEvidence
from app.engine.parser.base import ParsedFile
from app.engine.ai.retrieval import CodebaseRetriever
from app.engine.ai.llm import LLMClient, LLMError

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are OpenRepo, a codebase intelligence assistant. "
    "You answer questions about a repository using the static-analysis context supplied by the user. "
    "Rules:\n"
    "- Ground every claim in the provided files, symbols, snippets, or metrics. If the context does not "
    "contain the answer, say so plainly instead of guessing.\n"
    "- Reference concrete file paths and symbol names.\n"
    "- Be concise and use short Markdown sections or bullet points.\n"
    "- Never invent APIs, files, or behaviour that is not supported by the context."
)

MAX_FILE_CHARS = 9000
MAX_FILE_LINES = 220
MAX_SNIPPET_CHARS = 1800


class AIService:
    def __init__(
        self,
        repo_root: Path,
        parsed_files: dict[str, ParsedFile],
        analysis_data: dict[str, Any]
    ):
        self.repo_root = repo_root
        self.parsed_files = parsed_files
        self.analysis_data = analysis_data
        self.retriever = CodebaseRetriever(repo_root, parsed_files)

    # --- Architecture (always deterministic) -----------------------------

    def explain_architecture(self) -> ExplainArchitectureResponse:
        metrics = self.analysis_data.get("metrics", {})
        cycles = self.analysis_data.get("cycles", [])
        languages = self.analysis_data.get("languages", {})
        frameworks = self.analysis_data.get("frameworks", [])

        # Find entrypoints
        entrypoints = [
            path for path, p in self.parsed_files.items()
            if p.file_type == "entrypoint" or Path(path).name in ("main.py", "app.py", "index.ts", "page.tsx", "server.ts")
        ]

        # Classify key component layers
        components = []
        services = []
        models = []
        utils = []

        for path, p in self.parsed_files.items():
            if p.file_type == "component":
                components.append(path)
            elif p.file_type == "service":
                services.append(path)
            elif p.file_type == "model":
                models.append(path)
            elif p.file_type == "util":
                utils.append(path)

        # Overview synthesis
        lang_str = ", ".join([f"{k} ({v.get('percentage', 0)}%)" for k, v in languages.items()])
        fw_str = ", ".join(frameworks) if frameworks else "Custom architecture"
        total_files = metrics.get("total_files", len(self.parsed_files))
        total_loc = metrics.get("total_lines", 0)

        overview = (
            f"This codebase comprises {total_files} files and approximately {total_loc:,} lines of code. "
            f"It is primarily written in {lang_str or 'Python/TypeScript'} using {fw_str}. "
            f"The architecture is organized into clear functional layers with a calculated modularity score of {metrics.get('modularity_score', 80)}/100."
        )

        key_components = []
        if entrypoints:
            key_components.append({
                "layer": "Application Entrypoints",
                "files": ", ".join(entrypoints[:5]),
                "description": "Initializes the application, sets up routing and middleware."
            })
        if services:
            key_components.append({
                "layer": "Services & API Layer",
                "files": ", ".join(services[:5]),
                "description": "Handles API request endpoints, business logic orchestration, and controllers."
            })
        if models:
            key_components.append({
                "layer": "Data Models & Schemas",
                "files": ", ".join(models[:5]),
                "description": "Defines domain entities, database tables, and validation schemas."
            })
        if components:
            key_components.append({
                "layer": "UI Components",
                "files": ", ".join(components[:5]),
                "description": "Reusable interface views and stateful interactive widgets."
            })

        patterns = []
        if "FastAPI" in frameworks or any("api" in p for p in self.parsed_files):
            patterns.append("FastAPI RESTful Layered Architecture")
        if "Next.js" in frameworks or "React" in frameworks:
            patterns.append("Component-Driven Frontend / Next.js Routing")
        if models and services:
            patterns.append("Service-Repository Data Pattern")
        if not patterns:
            patterns.append("Modular File Organization")

        data_flow = (
            "Requests and execution begin at top-level entrypoints, dispatching to services and routes. "
            "Services interact with data models and utility libraries to transform data and return structured outputs."
        )

        potential_hotspots = []
        if cycles:
            potential_hotspots.append(f"{len(cycles)} circular dependency loops detected that may lead to runtime coupling issues.")
        disconnected_count = metrics.get("disconnected_modules_count", 0)
        if disconnected_count > 0:
            potential_hotspots.append(f"{disconnected_count} potentially disconnected/orphan modules detected.")

        # Extract evidence from top entrypoint
        evidences = []
        if entrypoints:
            ev = self.retriever.extract_evidence(entrypoints[0])
            if ev:
                evidences.append(ev)

        return ExplainArchitectureResponse(
            overview=overview,
            key_components=key_components,
            patterns=patterns,
            entrypoints=entrypoints,
            data_flow=data_flow,
            potential_hotspots=potential_hotspots,
            evidences=evidences
        )

    # --- File explanation -------------------------------------------------

    def explain_file(self, rel_path: str, llm: LLMClient | None = None) -> AIAnswerResponse:
        static_answer = self._static_explain_file(rel_path)
        if llm is None:
            return static_answer

        parsed = self.parsed_files.get(rel_path)
        if not parsed:
            return static_answer

        try:
            prompt = self._build_file_prompt(rel_path, parsed)
            text = llm.complete(SYSTEM_PROMPT, prompt)
        except LLMError as exc:
            return self._with_fallback_note(static_answer, exc)
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected LLM failure while explaining %s", rel_path)
            return self._with_fallback_note(static_answer, exc)

        return AIAnswerResponse(
            question=static_answer.question,
            answer=text,
            confidence="high" if static_answer.evidences else "medium",
            evidences=static_answer.evidences,
            related_files=static_answer.related_files,
            key_symbols=static_answer.key_symbols,
        )

    def _static_explain_file(self, rel_path: str) -> AIAnswerResponse:
        parsed = self.parsed_files.get(rel_path)
        if not parsed:
            return AIAnswerResponse(
                question=f"Explain {rel_path}",
                answer=f"File '{rel_path}' was not found in the parsed repository.",
                confidence="inferred"
            )

        # Extract incoming and outgoing dependencies from graph
        nx_graph = self.analysis_data.get("graph")
        in_deps = []
        out_deps = []
        if nx_graph and rel_path in nx_graph:
            in_deps = list(nx_graph.predecessors(rel_path))
            out_deps = list(nx_graph.successors(rel_path))

        sym_names = [f"`{s.name}` ({s.kind})" for s in parsed.symbols[:10]]
        export_names = [f"`{e.name}`" for e in parsed.exports[:10]]
        import_sources = [f"`{i.source}`" for i in parsed.imports[:10]]

        explanation_parts = [
            f"**File:** `{rel_path}` ({parsed.language})",
            f"**Classification:** `{parsed.file_type}` | **Lines of Code:** {parsed.lines_of_code} | **Complexity Score:** {parsed.complexity_score}",
            "",
            "### Responsibilities & Symbols",
            f"This file defines {len(parsed.symbols)} key code symbols:" if parsed.symbols else "This file acts primarily as a module/configuration file.",
            "- " + "\n- ".join(sym_names) if sym_names else "- No public top-level functions or classes.",
            "",
            "### Dependency Context",
            f"- **Dependencies (calls out to {len(out_deps)} files):** " + (", ".join([f"`{d}`" for d in out_deps[:5]]) if out_deps else "None (self-contained)"),
            f"- **Dependents (called by {len(in_deps)} files):** " + (", ".join([f"`{d}`" for d in in_deps[:5]]) if in_deps else "None (entrypoint or isolated)"),
        ]

        if parsed.exports:
            explanation_parts.extend([
                "",
                f"### Exports",
                ", ".join(export_names)
            ])

        evidences = []
        ev = self.retriever.extract_evidence(rel_path)
        if ev:
            evidences.append(ev)

        return AIAnswerResponse(
            question=f"Explain {rel_path}",
            answer="\n".join(explanation_parts),
            confidence="high",
            evidences=evidences,
            related_files=in_deps + out_deps,
            key_symbols=[s.name for s in parsed.symbols]
        )

    # --- Question answering ----------------------------------------------

    def answer_question(
        self,
        query: str,
        selected_node_id: str | None = None,
        llm: LLMClient | None = None,
    ) -> AIAnswerResponse:
        query_lower = query.lower()

        # If a node is selected and the question is asking to explain it
        if selected_node_id and any(w in query_lower for w in ("this", "selected", "file", "explain")):
            return self.explain_file(selected_node_id, llm=llm)

        static_answer = self._static_answer(query)
        if llm is None:
            return static_answer

        try:
            prompt = self._build_question_prompt(query, static_answer)
            text = llm.complete(SYSTEM_PROMPT, prompt)
        except LLMError as exc:
            return self._with_fallback_note(static_answer, exc)
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected LLM failure while answering a question")
            return self._with_fallback_note(static_answer, exc)

        return AIAnswerResponse(
            question=query,
            answer=text,
            confidence="high" if static_answer.evidences else "medium",
            evidences=static_answer.evidences,
            related_files=static_answer.related_files,
            key_symbols=static_answer.key_symbols,
        )

    def _static_answer(self, query: str) -> AIAnswerResponse:
        query_lower = query.lower()

        # Retrieve relevant files
        matches = self.retriever.search_relevant_files(query, top_k=5)
        top_files = [m[0] for m in matches]

        evidences = []
        for file_path in top_files[:3]:
            ev = self.retriever.extract_evidence(file_path, query=query)
            if ev:
                evidences.append(ev)

        # Grounded answer synthesis
        if not top_files:
            return AIAnswerResponse(
                question=query,
                answer="No directly matching files, symbols, or references were identified in the repository for this query.",
                confidence="inferred"
            )

        answer_lines = [
            f"Based on static code analysis of the repository, the most relevant files for **\"{query}\"** are:",
            ""
        ]

        key_symbols = []
        for f in top_files:
            parsed = self.parsed_files.get(f)
            if parsed:
                syms = [s.name for s in parsed.symbols[:4]]
                key_symbols.extend(syms)
                sym_str = f" (Symbols: {', '.join([f'`{s}`' for s in syms])})" if syms else ""
                answer_lines.append(f"- **`{f}`** — {parsed.language} {parsed.file_type} [{parsed.lines_of_code} LOC]{sym_str}")

        if any(term in query_lower for term in ("auth", "login", "jwt", "user", "token")):
            answer_lines.extend([
                "",
                "### Authentication Flow Evidence",
                "The authentication system implements token-based authentication with credential verification, password hashing, and route protection decorators/dependencies."
            ])
        elif any(term in query_lower for term in ("db", "database", "model", "schema", "table")):
            answer_lines.extend([
                "",
                "### Data Persistence Evidence",
                "The repository manages state using declarative schema models and transactional session handlers."
            ])
        elif any(term in query_lower for term in ("circular", "cycle", "loop", "dependency")):
            cycles = self.analysis_data.get("cycles", [])
            answer_lines.extend([
                "",
                f"### Dependency Cycle Evidence",
                f"Static analysis detected {len(cycles)} circular dependency loops. Review the cycle warning tags in the architecture graph to inspect mutual import chains."
            ])

        return AIAnswerResponse(
            question=query,
            answer="\n".join(answer_lines),
            confidence="high" if evidences else "medium",
            evidences=evidences,
            related_files=top_files,
            key_symbols=list(set(key_symbols))[:8]
        )

    # --- Prompt construction ---------------------------------------------

    def _repo_summary(self) -> str:
        metrics = self.analysis_data.get("metrics", {})
        languages = self.analysis_data.get("languages", {})
        frameworks = self.analysis_data.get("frameworks", [])
        cycles = self.analysis_data.get("cycles", [])

        lang_str = ", ".join(
            f"{name} {info.get('percentage', 0)}%" for name, info in languages.items()
        ) or "unknown"
        fw_str = ", ".join(frameworks) or "none detected"

        return (
            f"- Files: {metrics.get('total_files', len(self.parsed_files))}\n"
            f"- Lines of code: {metrics.get('total_lines', 0)}\n"
            f"- Languages: {lang_str}\n"
            f"- Frameworks: {fw_str}\n"
            f"- Circular dependency cycles: {len(cycles)}\n"
            f"- Modularity score: {metrics.get('modularity_score', 'n/a')}/100"
        )

    def _evidence_block(self, response: AIAnswerResponse) -> str:
        blocks = []
        for ev in response.evidences:
            snippet = ev.snippet
            if len(snippet) > MAX_SNIPPET_CHARS:
                snippet = snippet[:MAX_SNIPPET_CHARS] + "\n... (truncated)"
            location = f"{ev.file_path}"
            if ev.line_start:
                location += f":{ev.line_start}-{ev.line_end}"
            symbol = f" (symbol: {ev.symbol_name})" if ev.symbol_name else ""
            blocks.append(f"### {location}{symbol}\n```\n{snippet}\n```")
        return "\n\n".join(blocks) or "(no source snippets were retrieved)"

    def _build_question_prompt(self, query: str, static_answer: AIAnswerResponse) -> str:
        file_lines = []
        for path in static_answer.related_files[:8]:
            parsed = self.parsed_files.get(path)
            if not parsed:
                continue
            symbols = ", ".join(s.name for s in parsed.symbols[:8]) or "none"
            file_lines.append(
                f"- {path} ({parsed.language}, {parsed.file_type}, {parsed.lines_of_code} LOC; symbols: {symbols})"
            )

        return (
            "Repository summary:\n"
            f"{self._repo_summary()}\n\n"
            "Candidate relevant files:\n"
            f"{chr(10).join(file_lines) or '(none matched)'}\n\n"
            "Source snippets:\n"
            f"{self._evidence_block(static_answer)}\n\n"
            f"Question: {query}\n\n"
            "Answer the question using only the context above. Mention the relevant file paths, "
            "explain how the pieces fit together, and note anything the context cannot confirm."
        )

    def _build_file_prompt(self, rel_path: str, parsed: ParsedFile) -> str:
        nx_graph = self.analysis_data.get("graph")
        in_deps = list(nx_graph.predecessors(rel_path)) if nx_graph and rel_path in nx_graph else []
        out_deps = list(nx_graph.successors(rel_path)) if nx_graph and rel_path in nx_graph else []

        content = ""
        try:
            file_path = self.repo_root / rel_path
            if file_path.exists():
                raw = file_path.read_text(encoding="utf-8", errors="ignore")
                raw_lines = raw.splitlines()[:MAX_FILE_LINES]
                content = "\n".join(raw_lines)
                if len(content) > MAX_FILE_CHARS:
                    content = content[:MAX_FILE_CHARS] + "\n... (truncated)"
        except Exception:
            content = ""

        symbols = ", ".join(f"{s.name} ({s.kind})" for s in parsed.symbols[:12]) or "none"

        return (
            "Repository summary:\n"
            f"{self._repo_summary()}\n\n"
            f"File: {rel_path}\n"
            f"Language: {parsed.language}\n"
            f"Classification: {parsed.file_type}\n"
            f"Lines of code: {parsed.lines_of_code}\n"
            f"Complexity score: {parsed.complexity_score}\n"
            f"Symbols: {symbols}\n"
            f"Dependencies (imports): {', '.join(list(parsed.imports)[:10]) if parsed.imports else 'none'}\n"
            f"Calls out to: {', '.join(out_deps[:10]) or 'none'}\n"
            f"Called by: {', '.join(in_deps[:10]) or 'none'}\n\n"
            "File content:\n"
            f"```\n{content or '(content unavailable)'}\n```\n\n"
            f"Explain what this file is responsible for, how it works, and what other parts of the codebase depend on it."
        )

    @staticmethod
    def _with_fallback_note(response: AIAnswerResponse, exc: Exception) -> AIAnswerResponse:
        reason = str(exc).strip() or exc.__class__.__name__
        response.answer = (
            f"_Live model unavailable ({reason}). Showing local static analysis instead._\n\n"
            f"{response.answer}"
        )
        return response
