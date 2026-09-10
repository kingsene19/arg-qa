from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from .graph_model import ArgumentNode, LayeredArgumentGraph, TripleNode
from .predicates import classify_predicate
from .text_utils import norm_entity


def load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_graph(argument_graph_path: str, triples_path: str) -> LayeredArgumentGraph:
    arg_data = load_json(argument_graph_path)
    triple_data = load_json(triples_path)

    return build_graph_data(arg_data, triple_data)


def build_graph_data(arg_data: dict, triple_data: dict) -> LayeredArgumentGraph:

    graph = LayeredArgumentGraph()
    graph.debate_name = arg_data.get("debate_name")
    graph.thesis_id = arg_data.get("thesis_id")


    texts = arg_data.get("texts", {})
    for arg_id, text in texts.items():
        graph.add_argument(ArgumentNode(id=arg_id, text=text))

    for src, dst, rel_type in arg_data.get("relations", []):
        graph.add_relation(src, dst, rel_type)


    statements = triple_data.get("statements", [])
    entity_occurrences: Dict[str, List[Tuple[str, str]]] = {}
    entity_names: Dict[str, str] = {}
    for stmt in statements:
        node = TripleNode(
            id=stmt["id"],
            subject=stmt.get("subject", ""),
            predicate=stmt.get("predicate", ""),
            object=stmt.get("object", ""),
            derived_from=stmt.get("derivedFrom"),
            predicate_type=classify_predicate(stmt.get("predicate", "")),
        )
        graph.add_triple(node)


        if node.derived_from and node.derived_from in texts:
            graph.add_contains(node.derived_from, node.id)


        

        
        for role, raw in (("subject", node.subject), ("object", node.object)):
            key = norm_entity(raw)
            if not key:
                continue
            entity_occurrences.setdefault(key, []).append((node.id, role))
            entity_names.setdefault(key, raw)

    for entity, occurrences in entity_occurrences.items():
        entity_id = graph.add_entity(entity, entity_names[entity])
        for statement_id, role in occurrences:
            graph.add_entity_reference(statement_id, entity_id, role)

    graph.entity_index = {
        entity: sorted({statement_id for statement_id, _ in occurrences})
        for entity, occurrences in entity_occurrences.items()
    }

    return graph
