from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from .builder import build_graph
from .graph_model import LayeredArgumentGraph

GRAPH_SUBDIR = "graph"
TRIPLES_SUBDIR = "triples"


@dataclass
class DebateRef:
    id: str                
    display_name: str      
    graph_path: str
    triples_path: str


class DebateLoader:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.graph_dir = os.path.join(data_dir, GRAPH_SUBDIR)
        self.triples_dir = os.path.join(data_dir, TRIPLES_SUBDIR)

    def discover(self) -> List[DebateRef]:
        if not os.path.isdir(self.graph_dir) or not os.path.isdir(self.triples_dir):
            return []

        graph_files = {
            os.path.splitext(f)[0]: os.path.join(self.graph_dir, f)
            for f in os.listdir(self.graph_dir) if f.endswith(".json")
        }
        triple_files = {
            os.path.splitext(f)[0]: os.path.join(self.triples_dir, f)
            for f in os.listdir(self.triples_dir) if f.endswith(".json")
        }

        pairs = {
            stem: (graph_files[stem], triple_files[stem])
            for stem in set(graph_files) & set(triple_files)
        }

        unmatched_graphs = set(graph_files) - set(pairs)
        unmatched_triples = set(triple_files) - set(pairs)
        for graph_stem in sorted(unmatched_graphs):
            candidates = [
                triple_stem
                for triple_stem in unmatched_triples
                if self._compatible_numeric_stems(graph_stem, triple_stem)
            ]
            if len(candidates) == 1:
                triple_stem = candidates[0]
                pairs[graph_stem] = (graph_files[graph_stem], triple_files[triple_stem])
                unmatched_triples.remove(triple_stem)

        refs = []
        for stem in sorted(pairs):
            graph_path, triples_path = pairs[stem]
            display_name = stem
            try:
                with open(graph_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                    display_name = meta.get("debate_name") or stem
            except (OSError, json.JSONDecodeError):
                pass
            refs.append(DebateRef(
                id=stem,
                display_name=display_name,
                graph_path=graph_path,
                triples_path=triples_path,
            ))
        return refs

    @staticmethod
    def _compatible_numeric_stems(left: str, right: str) -> bool:

        left_match = re.match(r"^(.*?)(\d+)$", left)
        right_match = re.match(r"^(.*?)(\d+)$", right)
        if not left_match or not right_match or left_match.group(1) != right_match.group(1):
            return False
        left_number, right_number = left_match.group(2), right_match.group(2)
        return left_number.startswith(right_number) or right_number.startswith(left_number)

    def get(self, debate_id: str) -> Optional[DebateRef]:
        for ref in self.discover():
            if ref.id == debate_id:
                return ref
        return None

    def load(self, debate_id: str) -> LayeredArgumentGraph:
        ref = self.get(debate_id)
        if ref is None:
            raise KeyError(f"No debate '{debate_id}' found (need a matching file in both "
                            f"'{GRAPH_SUBDIR}/' and '{TRIPLES_SUBDIR}/').")
        graph = build_graph(ref.graph_path, ref.triples_path)

        if not graph.debate_name:
            graph.debate_name = ref.display_name
        return graph
