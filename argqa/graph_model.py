from __future__ import annotations

import json
import hashlib
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

import networkx as nx

from .text_utils import norm_entity


ARGUMENT_LAYER = "argument"
TRIPLE_LAYER = "triple"
ENTITY_LAYER = "entity"

EDGE_SUPPORT = "Support"
EDGE_ATTACK = "Attack"
EDGE_CONTAINS = "contains"


EDGE_COREFERENCE = "co_reference"
EDGE_HAS_SUBJECT = "has_subject"
EDGE_HAS_OBJECT = "has_object"
EDGE_SELECTS = "SELECTS"


@dataclass
class ArgumentNode:
    id: str
    text: str
    layer: str = ARGUMENT_LAYER


@dataclass
class TripleNode:
    id: str
    subject: str
    predicate: str
    object: str
    derived_from: Optional[str]
    predicate_type: str = "other"
    layer: str = TRIPLE_LAYER

    @property
    def as_sentence(self) -> str:
        return f"{self.subject} {self.predicate} {self.object}"


@dataclass
class EntityNode:


    id: str
    normalized: str
    name: str
    layer: str = ENTITY_LAYER


class LayeredArgumentGraph:


    def __init__(self):
        self.g = nx.MultiDiGraph()
        self.thesis_id: Optional[str] = None
        self.debate_name: Optional[str] = None
        self.entity_index: Dict[str, List[str]] = {}
        self.entity_node_index: Dict[str, str] = {}

    def induced_subgraph(self, node_ids: List[str]) -> "LayeredArgumentGraph":

        selected = set(node_ids)
        if selected - self.g.nodes:
            raise ValueError("The query context contains unknown graph nodes.")
        graph = LayeredArgumentGraph()
        graph.g = self.g.subgraph(selected).copy()
        graph.debate_name = self.debate_name
        graph.thesis_id = self.thesis_id if self.thesis_id in selected else None
        graph.entity_index = {
            key: [node for node in nodes if node in selected]
            for key, nodes in self.entity_index.items()
            if any(node in selected for node in nodes)
        }
        graph.entity_node_index = {
            key: node for key, node in self.entity_node_index.items() if node in selected
        }
        return graph


    

    def add_argument(self, node: ArgumentNode) -> None:
        self.g.add_node(
            node.id,
            layer=node.layer,
            text=node.text,
            kind="argument",
            labels=("Argument",),
        )

    def add_triple(self, node: TripleNode) -> None:
        self.g.add_node(
            node.id,
            layer=node.layer,
            subject=node.subject,
            predicate=node.predicate,
            object=node.object,
            derived_from=node.derived_from,
            predicate_type=node.predicate_type,
            kind="triple",
            text=node.as_sentence,
            labels=("OpenIEStatement",),
            normalized_subject=norm_entity(node.subject),
            normalized_object=norm_entity(node.object),
        )

    @staticmethod
    def _entity_id(normalized: str) -> str:
        digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]
        return f"entity:{digest}"

    def add_entity(self, normalized: str, name: str) -> str:

        if normalized in self.entity_node_index:
            return self.entity_node_index[normalized]
        entity_id = self._entity_id(normalized)
        self.g.add_node(
            entity_id,
            layer=ENTITY_LAYER,
            kind="entity",
            labels=("Entity",),
            normalized=normalized,
            name=name,
            text=name,
        )
        self.entity_node_index[normalized] = entity_id
        return entity_id

    def add_entity_reference(self, stmt_id: str, entity_id: str, role: str) -> None:

        if role not in {"subject", "object"}:
            raise ValueError("entity reference role must be 'subject' or 'object'")
        edge_type = EDGE_HAS_SUBJECT if role == "subject" else EDGE_HAS_OBJECT
        self.g.add_edge(
            stmt_id,
            entity_id,
            key=f"{edge_type}:{stmt_id}:{entity_id}",
            type=edge_type,
            role=role,
        )

    def add_relation(self, src: str, dst: str, rel_type: str) -> None:
        self.g.add_edge(src, dst, key=rel_type, type=rel_type)

    def add_contains(self, arg_id: str, stmt_id: str) -> None:
        self.g.add_edge(arg_id, stmt_id, key=EDGE_CONTAINS, type=EDGE_CONTAINS)

    def add_coreference(self, stmt_a: str, stmt_b: str, entity: str) -> None:

        
        self.g.add_edge(stmt_a, stmt_b, key=f"{EDGE_COREFERENCE}:{entity}",
                         type=EDGE_COREFERENCE, entity=entity)


    

    def arguments(self) -> List[str]:
        return [n for n, d in self.g.nodes(data=True) if d.get("layer") == ARGUMENT_LAYER]

    def triples(self) -> List[str]:
        return [n for n, d in self.g.nodes(data=True) if d.get("layer") == TRIPLE_LAYER]

    def entities(self) -> List[str]:
        return [n for n, d in self.g.nodes(data=True) if d.get("layer") == ENTITY_LAYER]

    def node(self, node_id: str) -> Dict[str, Any]:
        return dict(self.g.nodes[node_id])

    def edges_of_type(self, rel_type: str) -> List[Tuple[str, str]]:
        return [
            (u, v) for u, v, d in self.g.edges(data=True) if d.get("type") == rel_type
        ]

    def attackers_of(self, arg_id: str) -> List[str]:
        return [u for u, v, d in self.g.in_edges(arg_id, data=True) if d.get("type") == EDGE_ATTACK]

    def supporters_of(self, arg_id: str) -> List[str]:
        return [u for u, v, d in self.g.in_edges(arg_id, data=True) if d.get("type") == EDGE_SUPPORT]

    def attacks_by(self, arg_id: str) -> List[str]:
        return [v for u, v, d in self.g.out_edges(arg_id, data=True) if d.get("type") == EDGE_ATTACK]

    def supports_by(self, arg_id: str) -> List[str]:
        return [v for u, v, d in self.g.out_edges(arg_id, data=True) if d.get("type") == EDGE_SUPPORT]

    def triples_of_argument(self, arg_id: str) -> List[str]:
        return [v for u, v, d in self.g.out_edges(arg_id, data=True) if d.get("type") == EDGE_CONTAINS]

    def argument_of_triple(self, stmt_id: str) -> Optional[str]:
        for u, v, d in self.g.in_edges(stmt_id, data=True):
            if d.get("type") == EDGE_CONTAINS:
                return u
        return None

    def triples_with_predicate_type(self, predicate_type: str) -> List[str]:
        return [n for n in self.triples() if self.node(n).get("predicate_type") == predicate_type]

    def coreferenced_triples(self, stmt_id: str) -> List[str]:

        return sorted({neighbor for neighbor, _ in self.shared_entity_neighbors(stmt_id)})

    def shared_entity_neighbors(self, stmt_id: str) -> List[Tuple[str, str]]:

        neighbors: Dict[str, str] = {}
        for u, v, d in self.g.out_edges(stmt_id, data=True):
            if d.get("type") == EDGE_COREFERENCE:
                neighbors.setdefault(v, d.get("entity", "shared entity"))
        for u, v, d in self.g.in_edges(stmt_id, data=True):
            if d.get("type") == EDGE_COREFERENCE:
                neighbors.setdefault(u, d.get("entity", "shared entity"))

        for _, entity_id, edge in self.g.out_edges(stmt_id, data=True):
            if edge.get("type") not in {EDGE_HAS_SUBJECT, EDGE_HAS_OBJECT}:
                continue
            entity = self.g.nodes[entity_id]
            normalized = entity.get("normalized", entity.get("name", "shared entity"))
            for other_id, _, other_edge in self.g.in_edges(entity_id, data=True):
                if other_id == stmt_id or other_edge.get("type") not in {EDGE_HAS_SUBJECT, EDGE_HAS_OBJECT}:
                    continue
                if self.g.nodes[other_id].get("layer") == TRIPLE_LAYER:
                    neighbors.setdefault(other_id, normalized)
        return sorted(neighbors.items())

    def property_graph_view(
        self, semantic_name: str, mode: str, argument_ids: Iterable[str]
    ) -> Tuple[nx.MultiDiGraph, str]:

        view = self.g.copy()
        semantic_id = f"semantics:{semantic_name}:{mode}"
        view.add_node(
            semantic_id,
            layer="derived",
            kind="semantics_run",
            labels=("SemanticsRun",),
            name=semantic_name,
            mode=mode,
            text=f"{semantic_name} ({mode})",
        )
        for argument_id in argument_ids:
            if argument_id not in view or view.nodes[argument_id].get("layer") != ARGUMENT_LAYER:
                continue
            view.add_edge(
                semantic_id,
                argument_id,
                key=f"{EDGE_SELECTS}:{argument_id}",
                type=EDGE_SELECTS,
                semantics=semantic_name,
                mode=mode,
            )
        return view, semantic_id


    

    def to_vis_json(self, node_ids: Optional[List[str]] = None,
                     edge_filter: Optional[List[str]] = None) -> Dict[str, Any]:

        nodes = []
        wanted = set(node_ids) if node_ids is not None else None

        for n, d in self.g.nodes(data=True):
            if wanted is not None and n not in wanted:
                continue
            nodes.append({
                "id": n,
                "layer": d.get("layer"),
                "label": self._short_label(n, d),
                "title": d.get("text", ""),
                "raw": {k: v for k, v in d.items() if k != "text"} | {"text": d.get("text", "")},
            })

        edges = []
        for u, v, d in self.g.edges(data=True):
            if wanted is not None and (u not in wanted or v not in wanted):
                continue
            etype = d.get("type")
            if edge_filter is not None and etype not in edge_filter:
                continue
            edges.append({
                "from": u,
                "to": v,
                "type": etype,
                "label": etype if etype != EDGE_COREFERENCE else d.get("entity", "shared entity"),
            })

        return {"nodes": nodes, "edges": edges}

    @staticmethod
    def _short_label(node_id: str, data: Dict[str, Any]) -> str:
        if data.get("layer") == ARGUMENT_LAYER:
            text = data.get("text", "")
            return f"{node_id}: " + (text[:40] + "..." if len(text) > 40 else text)
        elif data.get("layer") == ENTITY_LAYER:
            text = data.get("name", data.get("text", "?"))
            return f"entity: " + (text[:36] + "..." if len(text) > 36 else text)
        else:
            return f"{data.get('subject','?')} | {data.get('predicate','?')} | {data.get('object','?')}"

    def full_vis_json(self) -> Dict[str, Any]:
        return self.to_vis_json()

    def stats(self) -> Dict[str, Any]:
        logical_shared_pairs = sum(
            len(statement_ids) * (len(statement_ids) - 1) // 2
            for statement_ids in self.entity_index.values()
        )
        return {
            "n_arguments": len(self.arguments()),
            "n_triples": len(self.triples()),
            "n_entities": len(self.entities()),
            "n_support_edges": len(self.edges_of_type(EDGE_SUPPORT)),
            "n_attack_edges": len(self.edges_of_type(EDGE_ATTACK)),
            "n_contains_edges": len(self.edges_of_type(EDGE_CONTAINS)),
            "n_entity_reference_edges": (
                len(self.edges_of_type(EDGE_HAS_SUBJECT)) + len(self.edges_of_type(EDGE_HAS_OBJECT))
            ),
            "n_coreference_edges": len(self.edges_of_type(EDGE_COREFERENCE)) + logical_shared_pairs,
            "debate_name": self.debate_name,
            "thesis_id": self.thesis_id,
        }
