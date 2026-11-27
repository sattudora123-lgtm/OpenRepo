import os
from pathlib import Path
from typing import Any
import networkx as nx
from app.engine.parser.base import ParsedFile

class DependencyAnalyzer:
    def __init__(self, repo_root: Path, parsed_files: dict[str, ParsedFile]):
        self.repo_root = repo_root
        self.parsed_files = parsed_files  # key: relative_path
        self.all_files_set = set(parsed_files.keys())
        self.graph = nx.DiGraph()

    def resolve_target_file(self, source_file: str, import_source: str) -> tuple[str | None, str]:
        """
        Resolves an import source string to a relative path in the repo.
        Returns: (resolved_relative_path or None, 'confirmed' | 'inferred' | 'external')
        """
        clean_import = import_source.strip().replace("\\", "/")
        source_dir = Path(source_file).parent

        # 1. Check relative imports (./ or ../)
        if clean_import.startswith("."):
            base_target = (source_dir / clean_import).as_posix()
            norm_target = os.path.normpath(base_target).replace("\\", "/")

            # Try exact match or extensions
            candidates = [
                norm_target,
                f"{norm_target}.ts",
                f"{norm_target}.tsx",
                f"{norm_target}.js",
                f"{norm_target}.jsx",
                f"{norm_target}.py",
                f"{norm_target}/index.ts",
                f"{norm_target}/index.tsx",
                f"{norm_target}/index.js",
                f"{norm_target}/index.jsx",
                f"{norm_target}/__init__.py",
            ]
            for cand in candidates:
                cand_clean = cand.lstrip("./")
                if cand_clean in self.all_files_set:
                    return cand_clean, "confirmed"

            return None, "inferred"

        # 2. Check TypeScript path alias '@/...' or '~/...'
        if clean_import.startswith("@/") or clean_import.startswith("~/"):
            suffix = clean_import[2:]
            candidates = [
                suffix,
                f"src/{suffix}",
                f"app/{suffix}",
                f"{suffix}.ts",
                f"{suffix}.tsx",
                f"src/{suffix}.ts",
                f"src/{suffix}.tsx",
                f"{suffix}.js",
                f"{suffix}.jsx",
                f"src/{suffix}.js",
                f"src/{suffix}.jsx",
                f"{suffix}/index.ts",
                f"{suffix}/index.tsx",
                f"src/{suffix}/index.ts",
                f"src/{suffix}/index.tsx",
            ]
            for cand in candidates:
                cand_clean = cand.lstrip("./")
                if cand_clean in self.all_files_set:
                    return cand_clean, "confirmed"
            return None, "inferred"

        # 3. Check Python module imports: e.g. services.order_service or app.models.user
        py_path = clean_import.replace(".", "/")
        py_candidates = [
            f"{py_path}.py",
            f"{py_path}/__init__.py",
            f"src/{py_path}.py",
            f"src/{py_path}/__init__.py",
            py_path
        ]

        # Also check relative to ancestors of source_file (e.g. source_dir is backend/services, ancestor is backend/)
        ancestor = source_dir
        while str(ancestor) not in (".", ""):
            py_candidates.append(f"{ancestor.as_posix()}/{py_path}.py")
            py_candidates.append(f"{ancestor.as_posix()}/{py_path}/__init__.py")
            ancestor = ancestor.parent

        # Also check any file ending with /{py_path}.py
        for existing in self.all_files_set:
            if existing.endswith(f"/{py_path}.py") or existing == f"{py_path}.py":
                return existing, "confirmed"

        for cand in py_candidates:
            cand_clean = cand.lstrip("./")
            if cand_clean in self.all_files_set:
                return cand_clean, "confirmed"

        # 4. Check if import directly matches any file or folder
        for cand in [clean_import, f"{clean_import}.py", f"{clean_import}.ts", f"{clean_import}.js"]:
            cand_clean = cand.lstrip("./")
            if cand_clean in self.all_files_set:
                return cand_clean, "confirmed"

        return None, "external"

    def analyze(self) -> dict[str, Any]:
        # Add all nodes
        for rel_path, parsed in self.parsed_files.items():
            self.graph.add_node(
                rel_path,
                label=Path(rel_path).name,
                language=parsed.language,
                lines_of_code=parsed.lines_of_code,
                complexity_score=parsed.complexity_score,
                file_type=parsed.file_type
            )

        confirmed_edges = []
        external_deps = set()
        inferred_unresolved = []

        # Resolve edges
        for rel_path, parsed in self.parsed_files.items():
            for imp in parsed.imports:
                target, status = self.resolve_target_file(rel_path, imp.source)
                if status == "confirmed" and target and target != rel_path:
                    self.graph.add_edge(rel_path, target, type="confirmed", symbols=imp.symbols, line=imp.line)
                    confirmed_edges.append({
                        "source": rel_path,
                        "target": target,
                        "symbols": imp.symbols,
                        "type": "confirmed"
                    })
                elif status == "external":
                    external_deps.add(imp.source.split("/")[0])
                else:
                    inferred_unresolved.append({
                        "source": rel_path,
                        "import_source": imp.source,
                        "type": "inferred"
                    })

        # 1. Circular dependency detection
        cycles = []
        try:
            # Find all elementary cycles
            raw_cycles = list(nx.simple_cycles(self.graph))
            # Limit to prevent excessive cycles in extreme spaghetti code
            raw_cycles = sorted(raw_cycles, key=len)[:50]
            for idx, cycle in enumerate(raw_cycles):
                cycles.append({
                    "cycle_id": f"cycle-{idx + 1}",
                    "nodes": cycle,
                    "length": len(cycle),
                    "severity": "critical" if len(cycle) <= 2 else "warning"
                })
        except Exception:
            cycles = []

        nodes_in_cycles = {node for cycle in cycles for node in cycle["nodes"]}

        # 2. Disconnected modules
        disconnected_nodes = []
        for node in self.graph.nodes:
            in_deg = self.graph.in_degree(node)
            out_deg = self.graph.out_degree(node)
            file_type = self.graph.nodes[node].get("file_type", "")
            # Disconnected: degree 0, or in-degree 0 for a module that is not an entrypoint/test/config
            if in_deg == 0 and out_deg == 0:
                disconnected_nodes.append(node)
            elif in_deg == 0 and file_type not in ("entrypoint", "test", "config"):
                disconnected_nodes.append(node)

        # 3. Graph metrics
        total_files = len(self.parsed_files)
        total_edges = len(confirmed_edges)
        total_lines = sum(p.lines_of_code for p in self.parsed_files.values())

        # Modularity calculation
        # A well-modularized codebase has low coupling, few circular dependencies, and reasonable component sizes
        cycle_penalty = min(len(cycles) * 5, 40)
        disconnected_penalty = min(len(disconnected_nodes) * 2, 20)
        avg_coupling = (total_edges / total_files) if total_files > 0 else 0
        coupling_penalty = min(int(avg_coupling * 4), 30)
        modularity_score = max(10, 100 - cycle_penalty - disconnected_penalty - coupling_penalty)

        return {
            "graph": self.graph,
            "confirmed_edges": confirmed_edges,
            "external_dependencies": sorted(list(external_deps)),
            "unresolved_imports": inferred_unresolved,
            "cycles": cycles,
            "nodes_in_cycles": list(nodes_in_cycles),
            "disconnected_nodes": disconnected_nodes,
            "metrics": {
                "total_files": total_files,
                "total_edges": total_edges,
                "total_lines": total_lines,
                "circular_dependencies_count": len(cycles),
                "disconnected_modules_count": len(disconnected_nodes),
                "modularity_score": modularity_score,
                "average_coupling": round(avg_coupling, 2)
            }
        }
