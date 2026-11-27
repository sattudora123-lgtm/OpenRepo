from pathlib import Path
from app.engine.parser.python_parser import PythonParser
from app.engine.parser.ts_parser import TypeScriptParser

def test_python_parser(tmp_path):
    code = """
import os
from math import sqrt
from ..models import User

class OrderProcessor:
    def process(self, order_id: str):
        if order_id:
            return True
        return False
"""
    test_file = tmp_path / "processor.py"
    test_file.write_text(code, encoding="utf-8")

    parser = PythonParser()
    parsed = parser.parse_file(test_file, "services/processor.py")

    assert parsed.language == "Python"
    assert parsed.lines_of_code > 0
    assert any(sym.name == "OrderProcessor" and sym.kind == "class" for sym in parsed.symbols)
    assert any(imp.source == "os" for imp in parsed.imports)
    assert any(imp.is_relative for imp in parsed.imports)

def test_typescript_parser(tmp_path):
    code = """
import React, { useState } from 'react';
import { UserProfile } from '../types';
import './styles.css';

export interface CardProps {
    title: string;
}

export const UserCard: React.FC<CardProps> = ({ title }) => {
    const [count, setCount] = useState(0);
    return <div className="card">{title}</div>;
};

export default UserCard;
"""
    test_file = tmp_path / "UserCard.tsx"
    test_file.write_text(code, encoding="utf-8")

    parser = TypeScriptParser()
    parsed = parser.parse_file(test_file, "components/UserCard.tsx")

    assert parsed.language == "TypeScript"
    assert parsed.file_type == "component"
    assert any(imp.source == "react" for imp in parsed.imports)
    assert any(sym.name == "UserCard" for sym in parsed.symbols)
    assert any(exp.name == "UserCard" for exp in parsed.exports)
