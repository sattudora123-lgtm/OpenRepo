from pathlib import Path
from app.engine.parser.base import ParsedFile
from app.engine.parser.python_parser import PythonParser
from app.engine.parser.ts_parser import TypeScriptParser

python_parser = PythonParser()
ts_parser = TypeScriptParser()

def parse_code_file(file_path: Path, relative_path: str) -> ParsedFile | None:
    norm_rel = relative_path.replace("\\", "/")
    ext = file_path.suffix.lower()

    if ext == ".py":
        return python_parser.parse_file(file_path, norm_rel)
    elif ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        return ts_parser.parse_file(file_path, norm_rel)
    return None
