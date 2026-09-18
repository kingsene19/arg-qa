from __future__ import annotations

import argparse
import os
from functools import wraps
from inspect import signature
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from .query_engine import QueryEngine, QueryResult
from .solver import backend_info, capture_solver_calls

Semantics = Literal["grounded", "complete", "preferred", "stable", "ideal", "acceptable"]
Mode = Literal["credulous", "skeptical"]
Polarity = Literal["any", "support", "attack"]
Category = Literal["prohibition", "permission", "definitional", "causal", "attribution", "other"]
Term = Annotated[str, Field(min_length=1, max_length=500)]
Hops = Annotated[int, Field(ge=0, le=3)]


class GraphQueryTools:
    def __init__(self, engine: QueryEngine, previous_engine: QueryEngine | None = None):
        self.engine = engine
        self.previous_engine = previous_engine
        self.server = FastMCP("ArgQA graph queries")
        self.executions = []
        self._register()

    def _tool(self):
        def register(function):
            @wraps(function)
            def execute(*args, **kwargs):
                bound = signature(function).bind(*args, **kwargs)
                bound.apply_defaults()
                execution = {"name": function.__name__, "arguments": dict(bound.arguments),
                             "executed": True, "status": "completed", "is_error": False}
                self.executions.append(execution)
                started = perf_counter()
                with capture_solver_calls() as solver_calls:
                    execution["solver_calls"] = solver_calls
                    if function.__name__ in {"semantics", "cross", "rpgq_cross_layer"}:
                        execution["solver"] = backend_info()
                    try:
                        result = function(*args, **kwargs)
                    except Exception as error:
                        execution.update(status="failed", is_error=True, error=str(error)[:1200])
                        raise
                    finally:
                        execution["duration_ms"] = round((perf_counter() - started) * 1000, 2)
                result["details"]["execution"] = dict(execution)
                return result
            return self.server.tool()(execute)
        return register

    def _record(self, name, result, parameters=None):
        result.details = {**result.details, "tool": name, "parameters": parameters or {}}
        if name in {"semantics", "cross", "rpgq_cross_layer"}:
            result.details["solver"] = backend_info()
        return result.to_dict()

    def _argument_evidence(self, argument_id=None):
        arguments = self.engine.graph.arguments()
        if argument_id is not None:
            if argument_id not in arguments:
                raise ValueError("Argument ID is not in the current graph.")
            return self.engine.argument_evidence_query(argument_id)

        evidence = {}
        relations = set()
        for argument in arguments:
            result = self.engine.argument_evidence_query(argument)
            evidence.update((record["id"], record) for record in result.details["triple_evidence"])
            relations.update((relation["from"], relation["to"], relation["type"])
                             for relation in result.details["argument_relations"])
        triples = sorted(evidence)
        arguments = sorted(arguments)
        return QueryResult(
            query="argument_evidence:scope",
            answer_text=(f"The {len(arguments)} selected argument(s) have {len(triples)} extracted "
                         f"OpenIE statement(s) and {len(relations)} support/attack relation(s) within this scope."),
            node_ids=arguments + triples,
            details={
                "arguments": arguments,
                "matching_triples": triples,
                "triple_evidence": [evidence[triple] for triple in triples],
                "argument_relations": [{"from": source, "to": target, "type": kind}
                                       for source, target, kind in sorted(relations)],
                "answer_triple_ids": triples,
                "context_triple_ids": triples,
                "triple_query": {
                    "kind": "argument_provenance", "triple_required": True,
                    "plan": {"arguments": arguments},
                    "answer_triple_ids": triples, "context_triple_ids": triples,
                    "operations": ["contains_to_argument", "support_attack_neighbors"],
                },
            },
        )

    def _register(self):
        engine = self.engine

        @self._tool()
        def thesis() -> dict:
            """Return the debate's main claim and its extracted statements."""
            arg = engine.graph.thesis_id
            if not arg or arg not in engine.graph.g:
                result = QueryResult(query="thesis", answer_text="No thesis identified in this graph.")
            else:
                result = QueryResult(query="thesis", answer_text=engine.graph.node(arg).get("text", ""),
                                     node_ids=[arg] + engine.graph.triples_of_argument(arg))
            return self._record("thesis", result)

        @self._tool()
        def semantics(semantics: Semantics, mode: Mode = "credulous") -> dict:
            """Compute exact argumentation extensions using mu-toksia. Acceptable means preferred acceptance."""
            return self._record("semantics", engine.semantics_query(semantics, mode), dict(semantics=semantics, mode=mode))

        @self._tool()
        def topic(keyword: Term, polarity: Polarity = "any", predicate_type: Category | None = None) -> dict:
            """Find arguments about a topic, optionally supporting/attacking the thesis or with a claim category."""
            return self._record("topic", engine.topic_query(keyword, polarity, predicate_type=predicate_type),
                                dict(keyword=keyword, polarity=polarity, predicate_type=predicate_type))

        @self._tool()
        def concept(entity: Term, max_hops: Hops = 1, predicate_type: Category | None = None) -> dict:
            """Explore an entity and nearby extracted statements (bounded shared-entity hops)."""
            return self._record("concept", engine.concept_query(entity, max_hops, predicate_type),
                                dict(entity=entity, max_hops=max_hops, predicate_type=predicate_type))

        @self._tool()
        def triple_pattern(subject: Term | None = None, predicate_terms: list[Term] | None = None,
                           object: Term | None = None) -> dict:
            """Match subject, relation words and/or object of OpenIE triples. Use for who/what relation questions."""
            if not any((subject, predicate_terms, object)):
                raise ValueError("Provide at least one triple-pattern constraint.")
            return self._record("triple_pattern", engine.triple_pattern_query(subject, predicate_terms, object),
                                dict(subject=subject, predicate_terms=predicate_terms, object=object))

        @self._tool()
        def triple_evidence(keyword: Term, predicate_type: Category | None = None, max_hops: Hops = 0) -> dict:
            """Find extracted evidence about an entity and its source arguments. Use for 'which are evidenced by X'."""
            return self._record("triple_evidence", engine.evidence_query(keyword, predicate_type, max_hops),
                                dict(keyword=keyword, predicate_type=predicate_type, max_hops=max_hops))

        @self._tool()
        def triple_connection(first_entity: Term, second_entity: Term, max_hops: Hops = 3) -> dict:
            """Find statement paths connecting two entities, with source argument provenance."""
            return self._record("triple_connection", engine.connection_evidence_query(first_entity, second_entity, max_hops),
                                dict(first_entity=first_entity, second_entity=second_entity, max_hops=max_hops))

        @self._tool()
        def argument_evidence(argument_id: Term | None = None) -> dict:
            """Return extracted evidence for one argument ID, or omit the ID for all arguments in the current scope."""
            return self._record("argument_evidence", self._argument_evidence(argument_id), dict(argument_id=argument_id))

        @self._tool()
        def predicate_type(predicate_type: Category) -> dict:
            """List statements of a claim category, such as definitions, permissions or causal claims."""
            return self._record("predicate_type", engine.predicate_type_query(predicate_type), dict(predicate_type=predicate_type))

        @self._tool()
        def unsubstantiated() -> dict:
            """Find graph arguments lacking incoming support; this is structural, not a fact check."""
            return self._record("unsubstantiated", engine.unsubstantiated_claims())

        @self._tool()
        def ungrounded() -> dict:
            """Find concepts lacking definitional grounding in the extracted statements."""
            return self._record("ungrounded", engine.ungrounded_concepts())

        @self._tool()
        def cross(keyword: Term, semantics: Semantics, mode: Mode = "credulous",
                  polarity: Polarity = "any", predicate_type: Category | None = None) -> dict:
            """Intersect topic/polarity/category matching with argumentation acceptance."""
            return self._record("cross", engine.cross_query(keyword, polarity, semantics, mode, predicate_type),
                                dict(keyword=keyword, semantics=semantics, mode=mode, polarity=polarity, predicate_type=predicate_type))

        @self._tool()
        def rpgq_cross_layer(topic: Term, evidence: Term, semantics: Semantics = "preferred",
                             mode: Mode = "credulous", max_shared_entity_hops: Hops = 1,
                             evidence_slot: Literal["subject", "predicate", "object"] = "subject") -> dict:
            """Combine a topic, argumentation acceptance and a distinct evidence constraint in the same argument."""
            return self._record("rpgq_cross_layer", engine.rpgq_cross_layer_query(
                topic, evidence, semantics, mode, max_shared_entity_hops, evidence_slot),
                dict(topic=topic, evidence=evidence, semantics=semantics, mode=mode,
                     max_shared_entity_hops=max_shared_entity_hops, evidence_slot=evidence_slot))

        @self._tool()
        def restore_previous_graph() -> dict:
            """Undo the last graph-producing answer when the user rejects it or asks to go back. Do not run a new query."""
            if self.previous_engine is None:
                raise ValueError("There is no previous graph to restore.")
            return self._record("restore_previous_graph", QueryResult(
                query="restore_previous_graph", answer_text="Restored the previous graph. What would you like to change?",
                node_ids=list(self.previous_engine.graph.g), details={"action": "undo"}))


def main():
    from dotenv import load_dotenv
    from .loader import DebateLoader
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", interpolate=False)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--debate", required=True)
    parser.add_argument("--data-dir", default=os.environ.get("AAG_DATA_DIR", "data"))
    args = parser.parse_args()
    GraphQueryTools(QueryEngine(DebateLoader(args.data_dir).load(args.debate))).server.run(transport="stdio")


if __name__ == "__main__":
    main()
