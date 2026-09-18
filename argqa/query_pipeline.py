"""Build the graph passed from one ordered query step to the next."""

from __future__ import annotations

from typing import Any

from .graph_model import EDGE_HAS_OBJECT, EDGE_HAS_SUBJECT, LayeredArgumentGraph
from .query_engine import QueryEngine, QueryResult


def _ids(value: Any) -> set[str]:
    if not isinstance(value, (list, tuple, set, frozenset)):
        return set()
    return {item for item in value if isinstance(item, str)}


def _matched_triples(result: QueryResult, graph: LayeredArgumentGraph) -> set[str]:
    """An explicit empty match list must not fall back to contextual nodes."""
    for key in ("answer_triple_ids", "matching_triples"):
        if key in result.details:
            return _ids(result.details[key]) & set(graph.triples())
    return _ids(result.node_ids) & set(graph.triples())


def _source_arguments(graph: LayeredArgumentGraph, triples: set[str]) -> set[str]:
    arguments = set(graph.arguments())
    return {
        source
        for triple in triples
        for source in [graph.argument_of_triple(triple) or graph.node(triple).get("derived_from")]
        if source in arguments
    }


def _connection_arguments(graph: LayeredArgumentGraph, result: QueryResult) -> set[str]:
    # Connection results also contain disconnected matches as display context.
    # Only successful answers and their recorded bridge paths are witnesses.
    if not any(key in result.details for key in ("answer_triple_ids", "matching_triples")):
        return set()
    answers = _matched_triples(result, graph)
    witnesses = set(answers)
    paths = result.details.get("coreference_connection_paths", {})
    if isinstance(paths, dict):
        for answer in answers:
            path = paths.get(answer, [])
            if not isinstance(path, list):
                continue
            for edge in path:
                if isinstance(edge, dict):
                    witnesses.update(_ids([edge.get("from"), edge.get("to")]))
    witnesses.intersection_update(graph.triples())
    return _source_arguments(graph, witnesses)


def build_step_scope(engine: QueryEngine, result: QueryResult, tool_name: str) -> QueryEngine:
    """Keep matched arguments and all their evidence within the current scope.

    Tool results may include contextual neighbours or just the statements that
    matched a predicate. Neither is the next argument universe: contextual
    arguments are excluded, while other evidence belonging to selected arguments
    stays available for subsequent filters. Rebuilding the engine also rebuilds
    the argumentation framework from the remaining induced attack edges.
    """
    graph = engine.graph
    arguments = set(graph.arguments())
    if tool_name == "triple_connection":
        selected_arguments = _connection_arguments(graph, result)
    elif "arguments" in result.details:
        selected_arguments = _ids(result.details["arguments"]) & arguments
    elif tool_name == "argument_evidence" and "argument" in result.details:
        selected_arguments = _ids([result.details["argument"]]) & arguments
    else:
        selected_arguments = (_ids(result.node_ids) & arguments) | _source_arguments(
            graph, _matched_triples(result, graph)
        )

    triples = set(graph.triples())
    selected_triples = {
        triple
        for argument in selected_arguments
        for triple in graph.triples_of_argument(argument)
        if triple in triples
    }
    selected_triples.update(
        triple for triple in triples
        if graph.node(triple).get("derived_from") in selected_arguments
    )
    entities = set(graph.entities())
    selected_entities = {
        target
        for triple in selected_triples
        for _, target, edge in graph.g.out_edges(triple, data=True)
        if edge.get("type") in {EDGE_HAS_SUBJECT, EDGE_HAS_OBJECT} and target in entities
    }
    selected = selected_arguments | selected_triples | selected_entities
    return QueryEngine(graph.induced_subgraph(sorted(selected)))


def step_counts(before: QueryEngine, after: QueryEngine) -> dict[str, int]:
    return {
        "input_node_count": len(before.graph.g),
        "output_node_count": len(after.graph.g),
        "input_argument_count": len(before.graph.arguments()),
        "output_argument_count": len(after.graph.arguments()),
    }
