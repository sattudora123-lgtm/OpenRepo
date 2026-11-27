from dataclasses import dataclass, field
from typing import Any

@dataclass
class ParsedSymbol:
    name: str
    kind: str  # 'function', 'class', 'method', 'interface', 'type', 'variable'
    line_start: int
    line_end: int
    signature: str = ""
    docstring: str = ""

@dataclass
class ParsedImport:
    source: str
    symbols: list[str] = field(default_factory=list)
    is_relative: bool = False
    is_external: bool = False
    line: int = 1
    raw: str = ""

@dataclass
class ParsedExport:
    name: str
    kind: str = "variable"
    line: int = 1

@dataclass
class ParsedFile:
    relative_path: str
    absolute_path: str
    language: str
    lines_of_code: int = 0
    imports: list[ParsedImport] = field(default_factory=list)
    exports: list[ParsedExport] = field(default_factory=list)
    symbols: list[ParsedSymbol] = field(default_factory=list)
    file_type: str = "module"
    complexity_score: int = 1
    summary: str = ""
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "relative_path": self.relative_path,
            "language": self.language,
            "lines_of_code": self.lines_of_code,
            "file_type": self.file_type,
            "complexity_score": self.complexity_score,
            "imports": [
                {"source": imp.source, "symbols": imp.symbols, "is_relative": imp.is_relative, "is_external": imp.is_external, "line": imp.line}
                for imp in self.imports
            ],
            "exports": [
                {"name": exp.name, "kind": exp.kind, "line": exp.line}
                for exp in self.exports
            ],
            "symbols": [
                {"name": sym.name, "kind": sym.kind, "line_start": sym.line_start, "line_end": sym.line_end, "signature": sym.signature}
                for sym in self.symbols
            ],
            "summary": self.summary
        }
