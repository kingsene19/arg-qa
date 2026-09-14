from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from .query_engine import QueryEngine, QueryResult
from .solver import backend_info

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
        self._register()

    def _record(self, name, result, parameters=None):
        result.details = {**result.details, "tool": name, "parameters": parameters or {}}
        if name in {"semantics", "cross", "rpgq_cross_layer"}:
            result.details["solver"] = backend_info()
        return result.to_dict()

    def _register(self):
        server, engine = self.server, self.engine

        @server.tool()
        def thesis() -> dict:
            """Return the debate's main claim and its extracted statements."""
            arg = engine.graph.thesis_id
            if not arg or arg not in engine.graph.g:
                result = QueryResult(query="thesis", answer_text="No thesis identified in this graph.")
            else:
                result = QueryResult(query="thesis", answer_text=engine.graph.node(arg).get("text", ""),
                                     node_ids=[arg] + engine.graph.triples_of_argument(arg))
            return self._record("thesis", result)

        @server.tool()
        def semantics(semantics: Semantics, mode: Mode = "credulous") -> dict:
            """Compute exact argumentation extensions using mu-toksia. Acceptable means preferred acceptance."""
            return self._record("semantics", engine.semantics_query(semantics, mode), dict(semantics=semantics, mode=mode))

        @server.tool()
        def topic(keyword: Term, polarity: Polarity = "any", predicate_type: Category | None = None) -> dict:
            """Find arguments about a topic, optionally supporting/attacking the thesis or with a claim category."""
            return self._record("topic", engine.topic_query(keyword, polarity, predicate_type=predicate_type),
                                dict(keyword=keyword, polarity=polarity, predicate_type=predicate_type))

        @server.tool()
        def concept(entity: Term, max_hops: Hops = 1, predicate_type: Category | None = None) -> dict:
            """Explore an entity and nearby extracted statements (bounded shared-entity hops)."""
            return self._record("concept", engine.concept_query(entity, max_hops, predicate_type),
                                dict(entity=entity, max_hops=max_hops, predicate_type=predicate_type))

        @server.tool()
        def triple_pattern(subject: Term | None = None, predicate_terms: list[Term] | None = None,
                           object: Term | None = None) -> dict:
            """Match subject, relation words and/or object of OpenIE triples. Use for who/what relation questions."""
            if not any((subject, predicate_terms, object)):
                raise ValueError("Provide at least one triple-pattern constraint.")
            return self._record("triple_pattern", engine.triple_pattern_query(subject, predicate_terms, object),
                                dict(subject=subject, predicate_terms=predicate_terms, object=object))

        @server.tool()
        def triple_evidence(keyword: Term, predicate_type: Category | None = None, max_hops: Hops = 0) -> dict:
            """Find extracted evidence about an entity and its source arguments. Use for 'which are evidenced by X'."""
            return self._record("triple_evidence", engine.evidence_query(keyword, predicate_type, max_hops),
                                dict(keyword=keyword, predicate_type=predicate_type, max_hops=max_hops))

        @server.tool()
        def triple_connection(first_entity: Term, second_entity: Term, max_hops: Hops = 3) -> dict:
            """Find statement paths connecting two entities, with source argument provenance."""
            return self._record("triple_connection", engine.connection_evidence_query(first_entity, second_entity, max_hops),
                                dict(first_entity=first_entity, second_entity=second_entity, max_hops=max_hops))

        @server.tool()
        def argument_evidence(argument_id: Term) -> dict:
            """Return extracted evidence for one exact argument ID in the current graph."""
            if argument_id not in engine.graph.arguments():
                raise ValueError("Argument ID is not in the current graph.")
            return self._record("argument_evidence", engine.argument_evidence_query(argument_id), dict(argument_id=argument_id))

        @server.tool()
        def predicate_type(predicate_type: Category) -> dict:
            """List statements of a claim category, such as definitions, permissions or causal claims."""
            return self._record("predicate_type", engine.predicate_type_query(predicate_type), dict(predicate_type=predicate_type))

        @server.tool()
        def unsubstantiated() -> dict:
            """Find graph arguments lacking incoming support; this is structural, not a fact check."""
            return self._record("unsubstantiated", engine.unsubstantiated_claims())

        @server.tool()
        def ungrounded() -> dict:
            """Find concepts lacking definitional grounding in the extracted statements."""
            return self._record("ungrounded", engine.ungrounded_concepts())

        @server.tool()
        def cross(keyword: Term, semantics: Semantics, mode: Mode = "credulous",
                  polarity: Polarity = "any", predicate_type: Category | None = None) -> dict:
            """Intersect topic/polarity/category matching with argumentation acceptance."""
            return self._record("cross", engine.cross_query(keyword, polarity, semantics, mode, predicate_type),
                                dict(keyword=keyword, semantics=semantics, mode=mode, polarity=polarity, predicate_type=predicate_type))

        @server.tool()
        def rpgq_cross_layer(topic: Term, evidence: Term, semantics: Semantics = "preferred",
                             mode: Mode = "credulous", max_shared_entity_hops: Hops = 1,
                             evidence_slot: Literal["subject", "predicate", "object"] = "subject") -> dict:
            """Combine a topic, argumentation acceptance and a distinct evidence constraint in the same argument."""
            return self._record("rpgq_cross_layer", engine.rpgq_cross_layer_query(
                topic, evidence, semantics, mode, max_shared_entity_hops, evidence_slot),
                dict(topic=topic, evidence=evidence, semantics=semantics, mode=mode,
                     max_shared_entity_hops=max_shared_entity_hops, evidence_slot=evidence_slot))

        @server.tool()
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
