import ast
from pathlib import Path
from app.engine.parser.base import ParsedFile, ParsedImport, ParsedExport, ParsedSymbol

class PythonParser:
    def parse_file(self, file_path: Path, relative_path: str) -> ParsedFile:
        norm_rel_path = relative_path.replace("\\", "/")
        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            return ParsedFile(
                relative_path=norm_rel_path,
                absolute_path=str(file_path),
                language="Python",
                error=str(e)
            )

        loc = sum(1 for line in content.splitlines() if line.strip())
        parsed = ParsedFile(
            relative_path=norm_rel_path,
            absolute_path=str(file_path),
            language="Python",
            lines_of_code=loc
        )

        try:
            tree = ast.parse(content, filename=str(file_path))
        except SyntaxError:
            # Fallback to regex-based lightweight extraction if syntax error
            self._fallback_parse(content, parsed)
            self._classify_file(parsed, content)
            return parsed

        complexity = 1
        has_main_block = False

        for node in ast.walk(tree):
            # Complexity estimate
            if isinstance(node, (ast.If, ast.For, ast.While, ast.ExceptHandler, ast.With, ast.Assert)):
                complexity += 1
            elif isinstance(node, ast.BoolOp):
                complexity += len(node.values) - 1

            # Imports
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parsed.imports.append(
                        ParsedImport(
                            source=alias.name,
                            symbols=[alias.asname or alias.name],
                            is_relative=False,
                            is_external=not alias.name.startswith("."),
                            line=node.lineno
                        )
                    )
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                is_relative = node.level > 0
                symbols = [alias.name for alias in node.names]
                raw_source = ("." * node.level) + module
                parsed.imports.append(
                    ParsedImport(
                        source=raw_source,
                        symbols=symbols,
                        is_relative=is_relative,
                        is_external=not is_relative and not module.startswith("app"),
                        line=node.lineno
                    )
                )

            # Check if __name__ == '__main__'
            if isinstance(node, ast.If):
                if isinstance(node.test, ast.Compare):
                    if any(isinstance(comp, ast.Constant) and comp.value == "__main__" for comp in node.test.comparators):
                        has_main_block = True

        # Extract top-level symbols and exports
        for item in tree.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args_list = [arg.arg for arg in item.args.args]
                sig = f"def {item.name}({', '.join(args_list)})"
                doc = ast.get_docstring(item) or ""
                parsed.symbols.append(
                    ParsedSymbol(
                        name=item.name,
                        kind="function",
                        line_start=item.lineno,
                        line_end=getattr(item, "end_lineno", item.lineno),
                        signature=sig,
                        docstring=doc
                    )
                )
                if not item.name.startswith("_"):
                    parsed.exports.append(ParsedExport(name=item.name, kind="function", line=item.lineno))

            elif isinstance(item, ast.ClassDef):
                bases = []
                for base in item.bases:
                    if isinstance(base, ast.Name):
                        bases.append(base.id)
                    elif isinstance(base, ast.Attribute):
                        bases.append(base.attr)
                sig = f"class {item.name}({', '.join(bases)})" if bases else f"class {item.name}"
                doc = ast.get_docstring(item) or ""
                parsed.symbols.append(
                    ParsedSymbol(
                        name=item.name,
                        kind="class",
                        line_start=item.lineno,
                        line_end=getattr(item, "end_lineno", item.lineno),
                        signature=sig,
                        docstring=doc
                    )
                )
                if not item.name.startswith("_"):
                    parsed.exports.append(ParsedExport(name=item.name, kind="class", line=item.lineno))

            elif isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name) and target.id == "__all__":
                        if isinstance(item.value, (ast.List, ast.Tuple)):
                            for elt in item.value.elts:
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                    parsed.exports.append(ParsedExport(name=elt.value, kind="symbol", line=item.lineno))

        parsed.complexity_score = complexity
        self._classify_file(parsed, content, has_main_block)
        return parsed

    def _fallback_parse(self, content: str, parsed: ParsedFile):
        import re
        for line_no, line in enumerate(content.splitlines(), start=1):
            line_str = line.strip()
            # match: from x import y
            from_match = re.match(r"^from\s+([.\w]+)\s+import\s+(.+)$", line_str)
            if from_match:
                source = from_match.group(1)
                symbols = [s.strip() for s in from_match.group(2).split(",")]
                parsed.imports.append(ParsedImport(source=source, symbols=symbols, is_relative=source.startswith("."), line=line_no))
                continue
            # match: import x
            imp_match = re.match(r"^import\s+([.\w]+)$", line_str)
            if imp_match:
                source = imp_match.group(1)
                parsed.imports.append(ParsedImport(source=source, symbols=[source], is_relative=False, line=line_no))
                continue
            # match: def foo(...)
            def_match = re.match(r"^(?:async\s+)?def\s+([a-zA-Z_]\w*)", line_str)
            if def_match:
                name = def_match.group(1)
                parsed.symbols.append(ParsedSymbol(name=name, kind="function", line_start=line_no, line_end=line_no, signature=f"def {name}()"))
                if not name.startswith("_"):
                    parsed.exports.append(ParsedExport(name=name, kind="function", line=line_no))
            # match: class Foo
            class_match = re.match(r"^class\s+([a-zA-Z_]\w*)", line_str)
            if class_match:
                name = class_match.group(1)
                parsed.symbols.append(ParsedSymbol(name=name, kind="class", line_start=line_no, line_end=line_no, signature=f"class {name}"))
                if not name.startswith("_"):
                    parsed.exports.append(ParsedExport(name=name, kind="class", line=line_no))

    def _classify_file(self, parsed: ParsedFile, content: str, has_main_block: bool = False):
        path_lower = parsed.relative_path.lower()
        filename = Path(parsed.relative_path).name.lower()

        if has_main_block or filename in ("main.py", "app.py", "manage.py", "__main__.py", "wsgi.py", "asgi.py"):
            parsed.file_type = "entrypoint"
        elif "test" in path_lower or filename.startswith("test_") or filename.endswith("_test.py"):
            parsed.file_type = "test"
        elif "model" in path_lower or "schema" in path_lower or "entities" in path_lower:
            parsed.file_type = "model"
        elif "api" in path_lower or "route" in path_lower or "endpoint" in path_lower or "controller" in path_lower:
            parsed.file_type = "service"
        elif "service" in path_lower or "business" in path_lower:
            parsed.file_type = "service"
        elif "util" in path_lower or "helper" in path_lower or "common" in path_lower:
            parsed.file_type = "util"
        elif "config" in path_lower or "setting" in path_lower or filename in ("settings.py", "config.py"):
            parsed.file_type = "config"
        else:
            parsed.file_type = "module"
