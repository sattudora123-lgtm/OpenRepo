import re
from pathlib import Path
from app.engine.parser.base import ParsedFile, ParsedImport, ParsedExport, ParsedSymbol

class TypeScriptParser:
    def parse_file(self, file_path: Path, relative_path: str) -> ParsedFile:
        norm_rel_path = relative_path.replace("\\", "/")
        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            return ParsedFile(
                relative_path=norm_rel_path,
                absolute_path=str(file_path),
                language="TypeScript" if norm_rel_path.endswith((".ts", ".tsx")) else "JavaScript",
                error=str(e)
            )

        lang = "TypeScript" if norm_rel_path.endswith((".ts", ".tsx")) else "JavaScript"
        lines = content.splitlines()
        loc = sum(1 for line in lines if line.strip())

        parsed = ParsedFile(
            relative_path=norm_rel_path,
            absolute_path=str(file_path),
            language=lang,
            lines_of_code=loc
        )

        self._extract_imports(content, lines, parsed)
        self._extract_exports_and_symbols(content, lines, parsed)
        self._estimate_complexity(content, parsed)
        self._classify_file(parsed, content)

        return parsed

    def _extract_imports(self, content: str, lines: list[str], parsed: ParsedFile):
        # 1. ES import statements: import ... from '...'
        # Matches:
        # import defaultExport from 'module-name';
        # import * as name from 'module-name';
        # import { export1, export2 as alias } from 'module-name';
        # import defaultExport, { export1 } from 'module-name';
        # import 'module-name';
        import_regex = re.compile(
            r"""(?:^|\n)\s*import\s*(?:type\s+)?(?:([a-zA-Z_$][\w$]*)\s*,?\s*)?(?:(?:\*\s*as\s+([a-zA-Z_$][\w$]*))|\{([^}]*)\})?\s*(?:from\s*)?['"]([^'"]+)['"]""",
            re.MULTILINE
        )

        for match in import_regex.finditer(content):
            def_spec = match.group(1)
            star_spec = match.group(2)
            named_spec = match.group(3)
            source = match.group(4)

            # Find line number
            start_pos = match.start()
            line_no = content.count('\n', 0, start_pos) + 1

            symbols = []
            if def_spec:
                symbols.append(def_spec.strip())
            if star_spec:
                symbols.append(f"* as {star_spec.strip()}")
            if named_spec:
                for sym in named_spec.split(","):
                    clean = sym.strip()
                    if clean:
                        clean = re.sub(r"\s+as\s+.*", "", clean)
                        clean = re.sub(r"^type\s+", "", clean)
                        symbols.append(clean)

            is_rel = source.startswith(".")
            is_ext = not is_rel and not source.startswith("@/") and not source.startswith("~/")

            parsed.imports.append(
                ParsedImport(
                    source=source,
                    symbols=symbols,
                    is_relative=is_rel,
                    is_external=is_ext,
                    line=line_no,
                    raw=match.group(0).strip()
                )
            )

        # 2. CommonJS require: const ... = require('...')
        require_regex = re.compile(
            r"""(?:(?:const|let|var)\s+(?:\{([^}]+)\}|([a-zA-Z_$][\w$]*))\s*=\s*)?require\s*\(\s*['"]([^'"]+)['"]\s*\)"""
        )
        for match in require_regex.finditer(content):
            named_spec = match.group(1)
            def_spec = match.group(2)
            source = match.group(3)

            start_pos = match.start()
            line_no = content.count('\n', 0, start_pos) + 1

            symbols = []
            if def_spec:
                symbols.append(def_spec.strip())
            elif named_spec:
                for sym in named_spec.split(","):
                    clean = sym.strip()
                    if clean:
                        clean = re.sub(r":.*", "", clean)
                        symbols.append(clean)

            is_rel = source.startswith(".")
            is_ext = not is_rel and not source.startswith("@/") and not source.startswith("~/")

            parsed.imports.append(
                ParsedImport(
                    source=source,
                    symbols=symbols,
                    is_relative=is_rel,
                    is_external=is_ext,
                    line=line_no,
                    raw=match.group(0).strip()
                )
            )

        # 3. Dynamic import: import('...')
        dyn_regex = re.compile(r"""import\s*\(\s*['"]([^'"]+)['"]\s*\)""")
        for match in dyn_regex.finditer(content):
            source = match.group(1)
            line_no = content.count('\n', 0, match.start()) + 1
            parsed.imports.append(
                ParsedImport(
                    source=source,
                    symbols=["dynamic"],
                    is_relative=source.startswith("."),
                    is_external=not source.startswith(".") and not source.startswith("@/"),
                    line=line_no
                )
            )

    def _extract_exports_and_symbols(self, content: str, lines: list[str], parsed: ParsedFile):
        # Functions: function foo(...)
        func_regex = re.compile(r"""(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*([a-zA-Z_$][\w$]*)?\s*\(([^)]*)\)""")
        for match in func_regex.finditer(content):
            name = match.group(1) or "default"
            args = match.group(2)
            line_no = content.count('\n', 0, match.start()) + 1
            sig = f"function {name}({args})"
            
            parsed.symbols.append(
                ParsedSymbol(name=name, kind="function", line_start=line_no, line_end=line_no, signature=sig)
            )
            if "export" in match.group(0):
                parsed.exports.append(ParsedExport(name=name, kind="function", line=line_no))

        # Arrow functions or constants: (export )?(const|let) foo = ...
        const_func_regex = re.compile(
            r"""(?:export\s+)?(?:const|let)\s+([a-zA-Z_$][\w$]*)\s*(?::\s*[^=]+)?\s*=\s*(?:async\s*)?(?:\(([^)]*)\)|([a-zA-Z_$][\w$]*))\s*=>"""
        )
        for match in const_func_regex.finditer(content):
            name = match.group(1)
            line_no = content.count('\n', 0, match.start()) + 1
            parsed.symbols.append(
                ParsedSymbol(name=name, kind="function", line_start=line_no, line_end=line_no, signature=f"const {name} = () =>")
            )
            if "export" in match.group(0):
                parsed.exports.append(ParsedExport(name=name, kind="function", line=line_no))

        # Classes: class Foo
        class_regex = re.compile(r"""(?:export\s+)?(?:default\s+)?class\s+([a-zA-Z_$][\w$]*)(?:\s+extends\s+([a-zA-Z_$][\w$]*))?""")
        for match in class_regex.finditer(content):
            name = match.group(1)
            extends = match.group(2)
            line_no = content.count('\n', 0, match.start()) + 1
            sig = f"class {name} extends {extends}" if extends else f"class {name}"
            parsed.symbols.append(
                ParsedSymbol(name=name, kind="class", line_start=line_no, line_end=line_no, signature=sig)
            )
            if "export" in match.group(0):
                parsed.exports.append(ParsedExport(name=name, kind="class", line=line_no))

        # TypeScript interfaces and types
        type_regex = re.compile(r"""(?:export\s+)?(?:interface|type)\s+([a-zA-Z_$][\w$]*)""")
        for match in type_regex.finditer(content):
            name = match.group(1)
            line_no = content.count('\n', 0, match.start()) + 1
            parsed.symbols.append(
                ParsedSymbol(name=name, kind="type", line_start=line_no, line_end=line_no, signature=f"type {name}")
            )
            if "export" in match.group(0):
                parsed.exports.append(ParsedExport(name=name, kind="type", line=line_no))

        # export default something
        default_regex = re.compile(r"""(?:^|\n)\s*export\s+default\s+([a-zA-Z_$][\w$]*);?""")
        for match in default_regex.finditer(content):
            name = match.group(1)
            line_no = content.count('\n', 0, match.start()) + 1
            if not any(exp.name == name for exp in parsed.exports):
                parsed.exports.append(ParsedExport(name=name, kind="default", line=line_no))

    def _estimate_complexity(self, content: str, parsed: ParsedFile):
        # Rough cyclomatic complexity count: if, else if, for, while, catch, case, &&, ||, ??, ternary
        patterns = [
            r"\bif\b", r"\bfor\b", r"\bwhile\b", r"\bcatch\b", r"\bcase\b",
            r"&&", r"\|\|", r"\?\?", r"\?[^:?]+:"
        ]
        score = 1
        for pat in patterns:
            score += len(re.findall(pat, content))
        parsed.complexity_score = min(score, 100)

    def _classify_file(self, parsed: ParsedFile, content: str):
        path_lower = parsed.relative_path.lower()
        filename = Path(parsed.relative_path).name.lower()

        # Check for JSX elements
        has_jsx = bool(re.search(r"<\s*[A-Z][a-zA-Z0-9]*|<\s*[a-z]+(?:\s+[^>]*)?>.*<\/[a-z]+>", content))
        is_tsx_or_jsx = parsed.relative_path.endswith((".tsx", ".jsx"))

        if filename in ("page.tsx", "page.jsx", "layout.tsx", "layout.jsx", "index.tsx", "index.ts", "index.js", "main.tsx", "main.ts", "server.ts", "server.js", "app.tsx", "app.ts"):
            parsed.file_type = "entrypoint"
        elif "test" in path_lower or ".spec." in filename or ".test." in filename or "__tests__" in path_lower:
            parsed.file_type = "test"
        elif "component" in path_lower or (is_tsx_or_jsx and has_jsx):
            parsed.file_type = "component"
        elif "api" in path_lower or "service" in path_lower or "router" in path_lower or "action" in path_lower or "controller" in path_lower:
            parsed.file_type = "service"
        elif "model" in path_lower or "type" in path_lower or "interface" in path_lower or "schema" in path_lower or filename.endswith((".d.ts", "types.ts")):
            parsed.file_type = "model"
        elif "util" in path_lower or "lib" in path_lower or "helper" in path_lower or "hook" in path_lower or "common" in path_lower:
            parsed.file_type = "util"
        elif "config" in path_lower or filename in ("next.config.js", "next.config.mjs", "tailwind.config.js", "vite.config.ts", "tsconfig.json"):
            parsed.file_type = "config"
        else:
            parsed.file_type = "module"
