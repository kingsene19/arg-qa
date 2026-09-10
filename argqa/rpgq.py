from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

import networkx as nx

from .text_utils import norm_entity


def _stem(token: str) -> str:

    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("es") and len(token) > 4:
        return token[:-1]
    if token.endswith("s") and len(token) > 3:
        return token[:-1]
    return token


def property_contains(value: Any, query: str) -> bool:

    value_norm = norm_entity(str(value or ""))
    query_norm = norm_entity(query)
    if not value_norm or not query_norm:
        return False
    if query_norm in value_norm or value_norm in query_norm:
        return True

    query_tokens = query_norm.split()
    value_tokens = value_norm.split()
    return bool(query_tokens) and all(
        any(_stem(query_token) == _stem(value_token) for value_token in value_tokens)
        for query_token in query_tokens
    )


@dataclass(frozen=True)
class NodeCondition:


    labels: Tuple[str, ...] = ()
    ids: Optional[FrozenSet[str]] = None
    contains: Tuple[Tuple[str, str], ...] = ()
    any_property_contains: Optional[str] = None

    def matches(self, node_id: str, properties: Mapping[str, Any]) -> bool:
        if self.ids is not None and node_id not in self.ids:
            return False
        node_labels = set(properties.get("labels", ()))
        if self.labels and not set(self.labels).issubset(node_labels):
            return False
        if any(
            not property_contains(properties.get(property_name, ""), value)
            for property_name, value in self.contains
        ):
            return False
        if self.any_property_contains is not None:
            searchable = ("subject", "predicate", "object", "text", "name", "normalized")
            if not any(
                property_contains(properties.get(property_name, ""), self.any_property_contains)
                for property_name in searchable
            ):
                return False
        return True

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        if self.labels:
            result["labels"] = list(self.labels)
        if self.ids is not None:
            result["ids"] = sorted(self.ids)
        if self.contains:
            result["contains"] = [
                {"property": property_name, "value": value}
                for property_name, value in self.contains
            ]
        if self.any_property_contains is not None:
            result["any_property_contains"] = self.any_property_contains
        return result


@dataclass(frozen=True)
class EdgeStep:


    edge_types: Tuple[str, ...]
    direction: str = "out"
    min_hops: int = 1
    max_hops: int = 1

    def __post_init__(self) -> None:
        if self.direction not in {"out", "in", "either"}:
            raise ValueError("direction must be 'out', 'in', or 'either'")
        if self.min_hops < 0 or self.max_hops < self.min_hops:
            raise ValueError("edge-step hop bounds are invalid")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "edge_types": list(self.edge_types),
            "direction": self.direction,
            "min_hops": self.min_hops,
            "max_hops": self.max_hops,
        }


@dataclass(frozen=True)
class RegularPath:


    steps: Tuple[EdgeStep, ...]

    def to_dict(self) -> List[Dict[str, Any]]:
        return [step.to_dict() for step in self.steps]


@dataclass(frozen=True)
class PathConstraint:


    alias: str
    paths: Tuple[RegularPath, ...]
    terminal: NodeCondition

    def to_dict(self) -> Dict[str, Any]:
        return {
            "alias": self.alias,
            "paths": [path.to_dict() for path in self.paths],
            "terminal": self.terminal.to_dict(),
        }


@dataclass(frozen=True)
class RPGQQuery:


    anchor: NodeCondition
    constraints: Tuple[PathConstraint, ...]
    name: str = "cross_layer"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "dialect": "aag-rpgq-subset/v1",
            "name": self.name,
            "conjunction": "same_anchor",
            "anchor": self.anchor.to_dict(),
            "constraints": [constraint.to_dict() for constraint in self.constraints],
        }


@dataclass(frozen=True)
class PathMatch:


    node_ids: Tuple[str, ...]
    edges: Tuple[Mapping[str, Any], ...] = ()

    @property
    def terminal_id(self) -> str:
        return self.node_ids[-1]

    def to_dict(self) -> Dict[str, Any]:
        return {"nodes": list(self.node_ids), "edges": [dict(edge) for edge in self.edges]}


@dataclass(frozen=True)
class RPGQBinding:


    anchor_id: str
    witnesses: Mapping[str, Tuple[PathMatch, ...]]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "argument": self.anchor_id,
            "witnesses": {
                alias: [path.to_dict() for path in paths]
                for alias, paths in self.witnesses.items()
            },
        }


@dataclass(frozen=True)
class RPGQResult:
    query: RPGQQuery
    bindings: Tuple[RPGQBinding, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query.to_dict(),
            "bindings": [binding.to_dict() for binding in self.bindings],
        }


class RPGQEvaluator:


    def __init__(self, graph: nx.MultiDiGraph, max_paths_per_constraint: int = 500):
        self.graph = graph
        self.max_paths_per_constraint = max_paths_per_constraint

    def evaluate(self, query: RPGQQuery) -> RPGQResult:
        bindings: List[RPGQBinding] = []
        for anchor_id, properties in self.graph.nodes(data=True):
            if not query.anchor.matches(anchor_id, properties):
                continue
            witnesses: Dict[str, Tuple[PathMatch, ...]] = {}
            for constraint in query.constraints:
                matches = self._matches_from(anchor_id, constraint)
                if not matches:
                    break
                witnesses[constraint.alias] = tuple(matches)
            else:
                bindings.append(RPGQBinding(anchor_id=anchor_id, witnesses=witnesses))
        return RPGQResult(query=query, bindings=tuple(bindings))

    def _matches_from(self, start_id: str, constraint: PathConstraint) -> List[PathMatch]:
        matches: List[PathMatch] = []
        seen = set()
        for path in constraint.paths:
            for candidate in self._follow_regular_path(start_id, path):
                terminal = self.graph.nodes[candidate.terminal_id]
                if not constraint.terminal.matches(candidate.terminal_id, terminal):
                    continue
                signature = (candidate.node_ids, tuple(
                    (edge.get("from"), edge.get("to"), edge.get("type"), edge.get("key"))
                    for edge in candidate.edges
                ))
                if signature in seen:
                    continue
                seen.add(signature)
                matches.append(candidate)
                if len(matches) >= self.max_paths_per_constraint:
                    return matches
        return matches

    def _follow_regular_path(self, start_id: str, path: RegularPath) -> List[PathMatch]:
        states = [PathMatch(node_ids=(start_id,))]
        for step in path.steps:
            states = self._expand_step(states, step)
            if not states:
                break
        return states

    def _expand_step(self, states: Sequence[PathMatch], step: EdgeStep) -> List[PathMatch]:
        results: List[PathMatch] = []
        for initial in states:
            if step.min_hops == 0:
                results.append(initial)
            frontier = [initial]
            for hop in range(1, step.max_hops + 1):
                next_frontier: List[PathMatch] = []
                for state in frontier:
                    for neighbour, edge in self._next_edges(state.terminal_id, step):

                        

                        if neighbour in state.node_ids:
                            continue
                        next_frontier.append(PathMatch(
                            node_ids=state.node_ids + (neighbour,),
                            edges=state.edges + (edge,),
                        ))
                frontier = next_frontier
                if not frontier:
                    break
                if hop >= step.min_hops:
                    results.extend(frontier)
        return results

    def _next_edges(self, node_id: str, step: EdgeStep) -> Iterable[Tuple[str, Dict[str, Any]]]:
        wanted = {edge_type.lower() for edge_type in step.edge_types}
        seen = set()
        edge_groups = []
        if step.direction in {"out", "either"}:
            edge_groups.append(self.graph.out_edges(node_id, keys=True, data=True))
        if step.direction in {"in", "either"}:
            edge_groups.append(self.graph.in_edges(node_id, keys=True, data=True))

        for edges in edge_groups:
            for source, target, key, properties in edges:
                edge_type = str(properties.get("type", ""))
                if edge_type.lower() not in wanted:
                    continue
                neighbour = target if source == node_id else source
                signature = (neighbour, source, target, key)
                if signature in seen:
                    continue
                seen.add(signature)
                yield neighbour, {
                    "from": source,
                    "to": target,
                    "key": str(key),
                    "type": edge_type,
                    **({"entity": properties["entity"]} if properties.get("entity") else {}),
                    "traversed": "out" if source == node_id else "in",
                }
