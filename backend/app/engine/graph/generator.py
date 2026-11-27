import math
from pathlib import Path
from typing import Any
import networkx as nx
from app.engine.parser.base import ParsedFile

class GraphGenerator:
    def __init__(
        self,
        parsed_files: dict[str, ParsedFile],
        analysis_result: dict[str, Any]
    ):
        self.parsed_files = parsed_files
        self.nx_graph: nx.DiGraph = analysis_result["graph"]
        self.confirmed_edges = analysis_result["confirmed_edges"]
        self.cycles = analysis_result["cycles"]
        self.nodes_in_cycles = set(analysis_result["nodes_in_cycles"])
        self.disconnected_nodes = set(analysis_result["disconnected_nodes"])
        self.metrics = analysis_result["metrics"]

    def build_file_tree(self) -> dict[str, Any]:
        """Builds a hierarchical tree dictionary for the frontend file explorer."""
        tree = {"name": "root", "type": "directory", "children": {}}

        for path_str in sorted(self.parsed_files.keys()):
            parts = Path(path_str).parts
            current = tree
            for i, part in enumerate(parts):
                if i == len(parts) - 1:
                    parsed = self.parsed_files[path_str]
                    current["children"][part] = {
                        "name": part,
                        "type": "file",
                        "path": path_str,
                        "language": parsed.language,
                        "file_type": parsed.file_type,
                        "lines_of_code": parsed.lines_of_code,
                        "is_circular": path_str in self.nodes_in_cycles,
                        "is_disconnected": path_str in self.disconnected_nodes
                    }
                else:
                    if part not in current["children"]:
                        current["children"][part] = {
                            "name": part,
                            "type": "directory",
                            "children": {}
                        }
                    current = current["children"][part]

        def convert_to_list(node: dict[str, Any]) -> dict[str, Any]:
            if "children" in node:
                children_list = []
                # Sort: directories first, then files alphabetically
                sorted_keys = sorted(
                    node["children"].keys(),
                    key=lambda k: (0 if node["children"][k]["type"] == "directory" else 1, k.lower())
                )
                for k in sorted_keys:
                    children_list.append(convert_to_list(node["children"][k]))
                node["children"] = children_list
            return node

        return convert_to_list(tree)

    def generate_flow_data(self) -> dict[str, Any]:
        # Group nodes by directory cluster for structured layout
        clusters: dict[str, list[str]] = {}
        for path_str in self.parsed_files.keys():
            parent_dir = str(Path(path_str).parent).replace("\\", "/")
            if parent_dir == ".":
                parent_dir = "root"
            if parent_dir not in clusters:
                clusters[parent_dir] = []
            clusters[parent_dir].append(path_str)

        # Layout positioning: Assign coordinates by cluster groups in rows/grid
        nodes_data = []
        cluster_info = []

        cluster_x = 50
        cluster_y = 50
        max_col_height = 0
        col_count = 0

        # Sort clusters to keep related folders near each other
        sorted_cluster_names = sorted(clusters.keys())

        for c_idx, cluster_name in enumerate(sorted_cluster_names):
            node_ids = clusters[cluster_name]
            node_count = len(node_ids)

            # Grid dimensions for this cluster
            cols_in_cluster = max(1, min(3, math.ceil(math.sqrt(node_count))))
            node_w = 260
            node_h = 130
            spacing_x = 40
            spacing_y = 40

            cluster_w = cols_in_cluster * (node_w + spacing_x) + 40
            rows_in_cluster = math.ceil(node_count / cols_in_cluster)
            cluster_h = rows_in_cluster * (node_h + spacing_y) + 60

            # Wrap to next row of clusters if width gets very large
            if cluster_x > 1800 and col_count > 0:
                cluster_x = 50
                cluster_y += max_col_height + 80
                max_col_height = 0
                col_count = 0

            cluster_info.append({
                "id": f"cluster-{cluster_name}",
                "label": cluster_name,
                "x": cluster_x,
                "y": cluster_y,
                "width": cluster_w,
                "height": cluster_h,
                "file_count": node_count
            })

            # Position nodes inside cluster
            for n_idx, node_id in enumerate(node_ids):
                parsed = self.parsed_files[node_id]
                col = n_idx % cols_in_cluster
                row = n_idx // cols_in_cluster

                x = cluster_x + 20 + col * (node_w + spacing_x)
                y = cluster_y + 40 + row * (node_h + spacing_y)

                in_deg = self.nx_graph.in_degree(node_id) if node_id in self.nx_graph else 0
                out_deg = self.nx_graph.out_degree(node_id) if node_id in self.nx_graph else 0

                is_circ = node_id in self.nodes_in_cycles
                is_disc = node_id in self.disconnected_nodes

                node_entry = {
                    "id": node_id,
                    "type": "codeNode",
                    "position": {"x": round(x, 1), "y": round(y, 1)},
                    "data": {
                        "id": node_id,
                        "label": Path(node_id).name,
                        "path": node_id,
                        "relative_path": node_id,
                        "folder": cluster_name,
                        "type": parsed.file_type,
                        "language": parsed.language,
                        "lines_of_code": parsed.lines_of_code,
                        "complexity_score": parsed.complexity_score,
                        "in_degree": in_deg,
                        "out_degree": out_deg,
                        "is_circular": is_circ,
                        "is_disconnected": is_disc,
                        "exports": [exp.name for exp in parsed.exports],
                        "imports": [imp.source for imp in parsed.imports],
                        "summary": parsed.summary or f"{parsed.language} {parsed.file_type} with {parsed.lines_of_code} LOC"
                    }
                }
                nodes_data.append(node_entry)

            cluster_x += cluster_w + 60
            max_col_height = max(max_col_height, cluster_h)
            col_count += 1

        # Build edges with cycle annotation
        edges_data = []
        cycle_edges_set = set()
        for cycle in self.cycles:
            cycle_nodes = cycle["nodes"]
            for i in range(len(cycle_nodes)):
                u = cycle_nodes[i]
                v = cycle_nodes[(i + 1) % len(cycle_nodes)]
                cycle_edges_set.add((u, v))

        for idx, edge in enumerate(self.confirmed_edges):
            u = edge["source"]
            v = edge["target"]
            is_in_cycle = (u, v) in cycle_edges_set

            edge_id = f"e-{u}->{v}"
            edge_entry = {
                "id": edge_id,
                "source": u,
                "target": v,
                "type": "customEdge",
                "animated": is_in_cycle,
                "data": {
                    "is_circular": is_in_cycle,
                    "symbols": edge.get("symbols", []),
                    "type": edge.get("type", "confirmed")
                }
            }
            edges_data.append(edge_entry)

        return {
            "nodes": nodes_data,
            "edges": edges_data,
            "cycles": self.cycles,
            "clusters": cluster_info,
            "file_tree": self.build_file_tree(),
            "metrics": self.metrics
        }
