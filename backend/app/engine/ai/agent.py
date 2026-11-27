"""Local code-editing agent.

The agent plans edits with a BYOK model, but never trusts the model blindly:
every path is normalised and confined to the imported repository, every edit is
size-limited, every overwritten file is backed up, and the whole write set is
rolled back if any part fails.

This module only writes inside ``storage/repos/<id>``. It never edits the
OpenRepo source tree or anything outside an imported repository.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import BACKUPS_DIR
from app.engine.ai.llm import LLMClient
from app.engine.ai.retrieval import CodebaseRetriever
from app.engine.ingestion import IGNORE_DIRS, is_safe_path
from app.engine.parser import parse_code_file
from app.engine.parser.base import ParsedFile
from app.models import Analysis, CodeChange, Repository
from app.schemas.agent import (
    AgentApplyResponse,
    AgentEdit,
    AgentPlanResponse,
    AppliedEdit,
    PlannedEdit,
)

MAX_EDIT_FILES = 8
MAX_FILE_BYTES = 300_000
MAX_TOTAL_BYTES = 900_000
MAX_CONTEXT_FILE_CHARS = 14_000
MAX_SELECTED_FILE_CHARS = 18_000

TEXT_EXTENSIONS = {
    ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts",
    ".json", ".md", ".mdx", ".txt", ".yml", ".yaml", ".toml", ".ini", ".cfg",
    ".css", ".scss", ".sass", ".less", ".html", ".vue", ".svelte", ".astro",
    ".go", ".rs", ".java", ".kt", ".kts", ".rb", ".php", ".cs", ".cpp", ".cc",
    ".c", ".h", ".hpp", ".sh", ".bash", ".ps1", ".sql", ".graphql", ".gql",
    ".dockerfile", ".tf", ".hcl", ".lua", ".r", ".swift", ".dart", ".ex", ".exs",
}

BLOCKED_NAMES = {
    ".env", ".env.local", ".env.development", ".env.production", ".gitignore",
    ".gitattributes", ".npmrc", ".pypirc", ".netrc",
}

BLOCKED_SUFFIXES = {
    ".pem", ".key", ".crt", ".cer", ".p12", ".pfx", ".jks", ".keystore",
    ".sqlite", ".db", ".db3", ".pkl", ".pickle", ".zip", ".tar", ".gz",
}

SYSTEM_PROMPT = (
    "You are OpenRepo's local code-editing agent. You modify an imported codebase "
    "inside a sandboxed local repository copy. "
    "You must return exactly one JSON object and nothing else. "
    "Never wrap the JSON in Markdown fences, never add commentary before or after it.\n\n"
    "Required JSON shape:\n"
    "{\n"
    '  "summary": "one or two sentences describing the change",\n'
    '  "steps": ["short reasoning step", "another step"],\n'
    '  "edits": [\n'
    '    {\n'
    '      "path": "relative/path/from/repo/root.py",\n'
    '      "action": "update",\n'
    '      "content": "the COMPLETE new file content",\n'
    '      "reason": "why this file changes"\n'
    "    }\n"
    "  ]\n"
    "}\n\n"
    "Hard rules:\n"
    "- Use forward slashes in paths and only paths that already exist in the file list, "
    "unless the task explicitly needs a new file.\n"
    "- action must be create, update, or delete.\n"
    "- For create and update, content must be the complete file content, not a snippet or diff.\n"
    "- Do not include placeholders such as '... rest of file unchanged ...'.\n"
    "- Prefer the smallest safe change. Usually edit one to three files.\n"
    "- Preserve existing style, imports, typing, and behaviour unless asked to change them.\n"
    "- Do not add third-party dependencies unless the user explicitly asks for them.\n"
    "- Do not delete files unless the user explicitly asks for deletion.\n"
    "- Never touch .env, credentials, keys, lockfiles, node_modules, .git, or generated folders.\n"
    "- If the request is ambiguous or impossible from the provided context, return an empty "
    "edits array and explain why in summary."
)


class AgentError(ValueError):
    """A safe, user-facing agent failure."""


def _normalize_action(value: str | None) -> str:
    action = (value or "update").strip().lower()
    aliases = {
        "create": "create",
        "add": "create",
        "new": "create",
        "update": "update",
        "modify": "update",
        "edit": "update",
        "rewrite": "update",
        "delete": "delete",
        "remove": "delete",
    }
    if action not in aliases:
        raise AgentError(f"Unsupported edit action '{value}'. Use create, update, or delete.")
    return aliases[action]


def _count_diff_lines(diff_text: str) -> tuple[int, int]:
    additions = 0
    deletions = 0
    for line in diff_text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            additions += 1
        elif line.startswith("-") and not line.startswith("---"):
            deletions += 1
    return additions, deletions


def _unified_diff(rel_path: str, old: str, new: str) -> str:
    diff_lines = difflib.unified_diff(
        old.splitlines(keepends=True),
        new.splitlines(keepends=True),
        fromfile=f"a/{rel_path}",
        tofile=f"b/{rel_path}",
        n=3,
    )
    return "".join(diff_lines)


def extract_json_object(text: str) -> dict[str, Any]:
    """Extract the first valid JSON object from a model response."""
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    decoder = json.JSONDecoder()
    attempts = 0
    for index, character in enumerate(cleaned):
        if character != "{":
            continue
        attempts += 1
        if attempts > 60:
            break
        try:
            value, _ = decoder.raw_decode(cleaned[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise AgentError(
        "The model did not return valid JSON. Try again, or use a stronger model for edit mode."
    )


class CodeAgent:
    def __init__(
        self,
        repo_root: Path,
        parsed_files: dict[str, ParsedFile],
        analysis_data: dict[str, Any],
    ):
        self.repo_root = repo_root.resolve()
        self.parsed_files = parsed_files
        self.analysis_data = analysis_data
        self.retriever = CodebaseRetriever(self.repo_root, parsed_files)

    # --- Path safety ------------------------------------------------------

    def normalize_path(self, raw_path: str) -> tuple[str, Path]:
        raw = (raw_path or "").strip().strip('"').strip("'")
        if not raw:
            raise AgentError("An edit is missing its file path.")
        if "\x00" in raw:
            raise AgentError("A file path contains an invalid character.")
        if re.match(r"^[A-Za-z]:", raw) or raw.startswith(("/", "\\")):
            raise AgentError(f"Absolute paths are not allowed: '{raw}'.")

        cleaned = raw.replace("\\", "/")
        parts = [part for part in cleaned.split("/") if part not in ("", ".")]
        if not parts:
            raise AgentError("An edit is missing its file path.")
        if any(part == ".." for part in parts):
            raise AgentError(f"Path traversal is not allowed: '{raw}'.")
        if any(part in IGNORE_DIRS for part in parts):
            raise AgentError(f"Edits inside ignored folders are not allowed: '{raw}'.")

        rel_path = "/".join(parts)
        name = parts[-1].lower()
        suffix = Path(rel_path).suffix.lower()

        if name in BLOCKED_NAMES or name.startswith(".env") or suffix in BLOCKED_SUFFIXES:
            raise AgentError(f"Editing sensitive file '{rel_path}' is blocked.")
        if suffix not in TEXT_EXTENSIONS:
            raise AgentError(
                f"'{rel_path}' is not a supported text source file. "
                "Only readable code and documentation files can be edited."
            )

        target = (self.repo_root / rel_path).resolve()
        if target == self.repo_root or not is_safe_path(self.repo_root, target):
            raise AgentError(f"Refusing to edit outside the repository: '{raw}'.")
        return rel_path, target

    def _prepare_edit(self, edit: AgentEdit) -> tuple[str, Path, str, str | None, bool, str]:
        rel_path, target = self.normalize_path(edit.path)
        action = _normalize_action(edit.action)
        exists = target.exists()
        is_file = target.is_file() if exists else False

        if exists and not is_file:
            raise AgentError(f"'{rel_path}' is not a regular file.")

        content = edit.content

        if action == "delete":
            if not exists:
                raise AgentError(f"Cannot delete missing file '{rel_path}'.")
            old = target.read_text(encoding="utf-8", errors="replace")
            return rel_path, target, action, None, exists, old

        if action == "create" and exists:
            raise AgentError(f"Cannot create '{rel_path}' because it already exists.")
        if action == "update" and not exists:
            raise AgentError(f"Cannot update missing file '{rel_path}'.")

        if content is None:
            raise AgentError(f"Edit for '{rel_path}' is missing its new content.")
        if not isinstance(content, str):
            raise AgentError(f"Edit for '{rel_path}' must provide content as text.")
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise AgentError(
                f"Edit for '{rel_path}' is too large "
                f"(limit {MAX_FILE_BYTES // 1000} KB per file)."
            )

        old = target.read_text(encoding="utf-8", errors="replace") if exists else ""
        return rel_path, target, action, content, exists, old

    # --- Prompting --------------------------------------------------------

    def _file_context(self, selected_file: str | None) -> str:
        paths = sorted(self.parsed_files.keys())
        listed = "\n".join(f"- {path}" for path in paths[:260])
        if len(paths) > 260:
            listed += f"\n- ... {len(paths) - 260} more files"

        blocks = [f"Repository files ({len(paths)} total):\n{listed or '- (none parsed)'}"]

        if selected_file:
            try:
                rel_path, target = self.normalize_path(selected_file)
                if target.exists() and target.is_file():
                    raw = target.read_text(encoding="utf-8", errors="replace")
                    if len(raw) > MAX_SELECTED_FILE_CHARS:
                        raw = raw[:MAX_SELECTED_FILE_CHARS] + "\n... (truncated)"
                    blocks.append(
                        f"Currently selected file: {rel_path}\n"
                        f"```\n{raw}\n```"
                    )
            except AgentError:
                pass

        metrics = self.analysis_data.get("metrics", {})
        blocks.append(
            "Repository metrics:\n"
            f"- files: {metrics.get('total_files', len(self.parsed_files))}\n"
            f"- lines: {metrics.get('total_lines', 0)}\n"
            f"- circular cycles: {len(self.analysis_data.get('cycles', []))}\n"
            f"- modularity: {metrics.get('modularity_score', 'n/a')}/100"
        )
        return "\n\n".join(blocks)

    def _build_prompt(
        self,
        instruction: str,
        selected_file: str | None,
        existing_edits: list[AgentEdit] | None = None,
    ) -> str:
        sections = [
            self._file_context(selected_file),
            "Relevant files and snippets:",
        ]

        matches = self.retriever.search_relevant_files(instruction, top_k=6)
        if not matches:
            sections.append("(no strong keyword matches; use the file list above)")
        else:
            for rel_path, score in matches:
                parsed = self.parsed_files.get(rel_path)
                symbols = ", ".join(symbol.name for symbol in parsed.symbols[:8]) if parsed else ""
                sections.append(
                    f"- {rel_path} (score {score:.1f})"
                    + (f" symbols: {symbols}" if symbols else "")
                )
                evidence = self.retriever.extract_evidence(rel_path, query=instruction, max_lines=40)
                if evidence:
                    snippet = evidence.snippet
                    if len(snippet) > MAX_CONTEXT_FILE_CHARS:
                        snippet = snippet[:MAX_CONTEXT_FILE_CHARS] + "\n... (truncated)"
                    sections.append(f"```\n{snippet}\n```")

        if existing_edits:
            sections.append(
                "The user already has these edits pending; refine them if the request is a revision:\n"
                + json.dumps(
                    [
                        {"path": edit.path, "action": edit.action, "content": edit.content}
                        for edit in existing_edits
                    ],
                    ensure_ascii=False,
                )
            )

        sections.append(f"User request:\n{instruction}")
        sections.append(
            "Respond with the JSON object only. Include the complete content for every create/update edit."
        )
        return "\n\n".join(sections)

    # --- Plan -------------------------------------------------------------

    def plan(
        self,
        instruction: str,
        llm: LLMClient,
        selected_file: str | None = None,
        max_files: int = 5,
    ) -> AgentPlanResponse:
        instruction = (instruction or "").strip()
        if len(instruction) < 3:
            raise AgentError("Describe the code change you want in a few more words.")

        limit = max(1, min(int(max_files or 5), MAX_EDIT_FILES))
        raw = llm.complete(
            SYSTEM_PROMPT,
            self._build_prompt(instruction, selected_file),
        )
        data = extract_json_object(raw)

        summary = str(data.get("summary") or "").strip()
        if not summary:
            summary = "Proposed code changes."

        raw_steps = data.get("steps") or []
        steps = [str(step).strip() for step in raw_steps if str(step).strip()][:10]

        raw_edits = data.get("edits")
        if raw_edits is None:
            raise AgentError("The model response did not contain an 'edits' list.")
        if not isinstance(raw_edits, list):
            raise AgentError("The model returned edits in an unsupported format.")
        if not raw_edits:
            note = summary or "The model did not propose any file changes."
            raise AgentError(f"No edits were proposed. {note}")
        if len(raw_edits) > limit:
            raise AgentError(
                f"The model proposed {len(raw_edits)} edits, above the limit of {limit}. "
                "Ask for a smaller change."
            )

        planned: list[PlannedEdit] = []
        seen: set[str] = set()
        total_additions = 0
        total_deletions = 0
        total_bytes = 0

        for item in raw_edits:
            if not isinstance(item, dict):
                raise AgentError("The model returned an edit that is not an object.")
            edit = AgentEdit(
                path=str(item.get("path") or ""),
                action=_normalize_action(item.get("action")),
                content=item.get("content"),
                reason=str(item.get("reason") or "").strip() or None,
            )
            rel_path, target, action, content, exists, old = self._prepare_edit(edit)
            if rel_path in seen:
                raise AgentError(f"The model proposed '{rel_path}' more than once.")
            seen.add(rel_path)

            new_content = "" if action == "delete" else (content or "")
            total_bytes += len(new_content.encode("utf-8"))
            if total_bytes > MAX_TOTAL_BYTES:
                raise AgentError(
                    f"The proposed change set is too large (limit {MAX_TOTAL_BYTES // 1000} KB)."
                )

            diff_text = _unified_diff(rel_path, old, new_content)
            additions, deletions = _count_diff_lines(diff_text)
            total_additions += additions
            total_deletions += deletions

            parsed = parse_code_file(target, rel_path) if target.exists() else None
            planned.append(
                PlannedEdit(
                    path=rel_path,
                    action=action,
                    content=content,
                    reason=edit.reason,
                    diff=diff_text,
                    additions=additions,
                    deletions=deletions,
                    exists=exists,
                    language=parsed.language if parsed else None,
                )
            )

        if all(not edit.diff for edit in planned):
            raise AgentError("The proposed edits would not change any file content.")

        return AgentPlanResponse(
            instruction=instruction,
            summary=summary,
            steps=steps,
            edits=planned,
            total_additions=total_additions,
            total_deletions=total_deletions,
            provider=llm.provider,
            model=llm.model,
        )

    # --- Apply ------------------------------------------------------------

    def apply(
        self,
        edits: list[AgentEdit],
        summary: str,
        db: Session,
        analysis: Analysis,
    ) -> AgentApplyResponse:
        if not edits:
            raise AgentError("There are no edits to apply.")
        if len(edits) > MAX_EDIT_FILES:
            raise AgentError(f"Too many files in one change set (limit {MAX_EDIT_FILES}).")

        repo = db.query(Repository).filter(Repository.id == analysis.repository_id).first()
        if not repo:
            raise AgentError("Repository not found.")
        if Path(repo.extracted_path).resolve() != self.repo_root:
            raise AgentError("Repository path does not match the workspace being edited.")

        prepared: list[tuple[str, Path, str, str | None, bool, str]] = []
        seen: set[str] = set()
        total_bytes = 0

        for edit in edits:
            rel_path, target, action, content, exists, old = self._prepare_edit(edit)
            if rel_path in seen:
                raise AgentError(f"'{rel_path}' appears more than once in this change set.")
            seen.add(rel_path)
            total_bytes += len((content or "").encode("utf-8"))
            if total_bytes > MAX_TOTAL_BYTES:
                raise AgentError("The change set is too large to apply safely.")
            prepared.append((rel_path, target, action, content, exists, old))

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup_dir = BACKUPS_DIR / repo.id / f"{stamp}-{uuid.uuid4().hex[:8]}"
        backup_dir.mkdir(parents=True, exist_ok=True)

        applied: list[AppliedEdit] = []
        written: list[tuple[Path, Path | None, bool]] = []
        total_additions = 0
        total_deletions = 0

        try:
            for rel_path, target, action, content, exists, old in prepared:
                backup_path: Path | None = None
                if exists:
                    backup_path = backup_dir / rel_path
                    backup_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, backup_path)

                if action == "delete":
                    target.unlink()
                    written.append((target, backup_path, exists))
                else:
                    if target.exists() and not target.is_file():
                        raise AgentError(f"'{rel_path}' is not a regular file.")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    self._write_bytes_atomic(target, (content or "").encode("utf-8"))
                    written.append((target, backup_path, exists))

                new_content = "" if action == "delete" else (content or "")
                diff_text = _unified_diff(rel_path, old, new_content)
                additions, deletions = _count_diff_lines(diff_text)
                total_additions += additions
                total_deletions += deletions
                applied.append(
                    AppliedEdit(
                        path=rel_path,
                        action=action,
                        additions=additions,
                        deletions=deletions,
                    )
                )
        except Exception:
            self._rollback(written)
            shutil.rmtree(backup_dir, ignore_errors=True)
            raise

        record = CodeChange(
            repository_id=repo.id,
            analysis_id=analysis.id,
            summary=(summary or "AI code change").strip()[:4000],
            changes=[edit.model_dump() for edit in applied],
            backup_dir=str(backup_dir),
        )
        db.add(record)
        db.commit()

        from app.engine.orchestrator import run_repository_analysis

        new_analysis_id: str | None = None
        reanalysis_error: str | None = None
        reanalyzed = False
        try:
            new_analysis_id = run_repository_analysis(repo.id, db)
            reanalyzed = True
        except Exception as exc:  # reanalysis must not erase a successful edit
            reanalysis_error = str(exc)

        return AgentApplyResponse(
            applied=applied,
            summary=record.summary,
            backup_dir=str(backup_dir),
            previous_analysis_id=analysis.id,
            analysis_id=new_analysis_id,
            repository_id=repo.id,
            reanalyzed=reanalyzed,
            reanalysis_error=reanalysis_error,
            total_additions=total_additions,
            total_deletions=total_deletions,
        )

    # --- Undo -------------------------------------------------------------

    def undo_last(self, db: Session, analysis: Analysis) -> AgentApplyResponse:
        repo = db.query(Repository).filter(Repository.id == analysis.repository_id).first()
        if not repo:
            raise AgentError("Repository not found.")

        record = (
            db.query(CodeChange)
            .filter(CodeChange.repository_id == repo.id)
            .order_by(CodeChange.created_at.desc())
            .first()
        )
        if not record:
            raise AgentError("There is no AI change to undo for this repository.")
        if not record.backup_dir:
            raise AgentError("This change has no backup and cannot be undone automatically.")

        backup_root = Path(record.backup_dir)
        if not backup_root.exists():
            raise AgentError("The backup for this change is missing from local storage.")

        restored: list[AppliedEdit] = []
        for change in record.changes or []:
            rel_path, target = self.normalize_path(str(change.get("path") or ""))
            action = str(change.get("action") or "update")

            if action == "create":
                if target.exists():
                    target.unlink()
                restored.append(
                    AppliedEdit(
                        path=rel_path,
                        action="delete",
                        additions=0,
                        deletions=int(change.get("additions") or 0),
                    )
                )
                continue

            backup_file = backup_root / rel_path
            if not backup_file.exists():
                raise AgentError(f"Backup for '{rel_path}' is missing; undo aborted.")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup_file, target)
            restored.append(
                AppliedEdit(
                    path=rel_path,
                    action="restore",
                    additions=0,
                    deletions=int(change.get("deletions") or 0),
                )
            )

        summary = record.summary
        db.delete(record)
        db.commit()

        from app.engine.orchestrator import run_repository_analysis

        new_analysis_id: str | None = None
        reanalysis_error: str | None = None
        reanalyzed = False
        try:
            new_analysis_id = run_repository_analysis(repo.id, db)
            reanalyzed = True
        except Exception as exc:
            reanalysis_error = str(exc)

        return AgentApplyResponse(
            applied=restored,
            summary=f"Undid: {summary}",
            backup_dir=str(backup_root),
            previous_analysis_id=analysis.id,
            analysis_id=new_analysis_id,
            repository_id=repo.id,
            reanalyzed=reanalyzed,
            reanalysis_error=reanalysis_error,
        )

    # --- Helpers ----------------------------------------------------------

    @staticmethod
    def _write_bytes_atomic(target: Path, data: bytes) -> None:
        temporary = target.with_name(f".{target.name}.openrepo-{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_bytes(data)
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass

    @staticmethod
    def _rollback(written: list[tuple[Path, Path | None, bool]]) -> None:
        for target, backup_path, existed in reversed(written):
            try:
                if existed and backup_path and backup_path.exists():
                    shutil.copy2(backup_path, target)
                elif not existed and target.exists():
                    target.unlink()
            except OSError:
                # Best-effort rollback; the backup folder remains on disk.
                pass
