import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from argqa.graph_model import (
    EDGE_CONTAINS,
    EDGE_HAS_SUBJECT,
    ArgumentNode,
    LayeredArgumentGraph,
    TripleNode,
)
from argqa.loader import DebateLoader
from argqa.natural_language import NaturalLanguageInterpreter
from argqa.query_engine import QueryEngine
from argqa.text_utils import norm_entity


DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
DEBATE_ID = "an-individual-cannot-delegate-authority-to-others-that-they-do-not-have-22050"


def authority_engine():
    return QueryEngine(DebateLoader(DATA_DIR).load(DEBATE_ID))


def test_cross_layer_natural_query_preserves_every_constraint():
    result = NaturalLanguageInterpreter(authority_engine()).answer(
        "What are the preferred arguments that are related to authority and evidenced by babies"
    )

    assert result.details["natural_language"]["interpretation"] == {
        "family": "rpgq_cross_layer",
        "topic": "authority",
        "evidence_topic": "baby",
        "semantics": "preferred",
        "mode": "credulous",
        "polarity": "any",
    }
    assert result.details["arguments"] == ["arg3"]
    assert result.details["answer_triple_ids"] == ["stmt5"]
    assert "arg2" not in result.details["arguments"]

    plan = result.details["rpgq"]
    assert plan["dialect"] == "aag-rpgq-subset/v1"
    assert plan["conjunction"] == "same_anchor"
    assert plan["dropped_constraints"] == []
    assert plan["resolved_entities"] == {"topic": "authority", "evidence": "baby"}

    binding = result.details["rpgq_bindings"][0]
    assert binding["argument"] == "arg3"
    assert binding["witnesses"]["evidence"][0]["nodes"] == ["arg3", "stmt5"]
    topic_targets = {
        path["nodes"][-1] for path in binding["witnesses"]["topic_relation"]
    }
    assert {"stmt2", "stmt3"} <= topic_targets


def test_shared_entity_hop_is_explicit_not_silently_broadened():
    query_engine = authority_engine()
    direct_only = query_engine.rpgq_cross_layer_query(
        topic="authority", evidence="baby", max_shared_entity_hops=0
    )
    one_hop = query_engine.rpgq_cross_layer_query(
        topic="authority", evidence="baby", max_shared_entity_hops=1
    )

    assert direct_only.details["arguments"] == []
    assert one_hop.details["arguments"] == ["arg3"]


def test_property_graph_reifies_entities_and_avoids_pairwise_coreference_edges():
    graph = DebateLoader(DATA_DIR).load(DEBATE_ID)
    baby_entity_id = graph.entity_node_index[norm_entity("baby")]

    assert graph.node(baby_entity_id)["labels"] == ("Entity",)
    assert graph.node(baby_entity_id)["normalized"] == "baby"
    assert any(
        target == baby_entity_id and edge.get("type") == EDGE_HAS_SUBJECT
        for _, target, edge in graph.g.out_edges("stmt5", data=True)
    )
    assert graph.edges_of_type("co_reference") == []
    assert graph.stats()["n_entity_reference_edges"] == 54


def test_constraints_cannot_join_evidence_from_different_arguments():
    graph = LayeredArgumentGraph()
    graph.add_argument(ArgumentNode("arg1", "authority evidence"))
    graph.add_argument(ArgumentNode("arg2", "baby evidence"))
    graph.add_triple(TripleNode("stmt1", "authority", "is_a", "a right", "arg1"))
    graph.add_triple(TripleNode("stmt2", "baby", "lacks", "diapers", "arg2"))
    graph.add_contains("arg1", "stmt1")
    graph.add_contains("arg2", "stmt2")


    
    result = QueryEngine(graph).rpgq_cross_layer_query("authority", "baby")
    assert result.details["semantic_arguments"] == ["arg1", "arg2"]
    assert result.details["arguments"] == []
    assert result.details["rpgq"]["same_argument"] is True


def test_structured_rpgq_endpoint_exposes_the_same_plan():
    from fastapi.testclient import TestClient
    from argqa.api import app

    with TestClient(app) as client:
        assert client.post(f"/api/debates/{DEBATE_ID}/load").status_code == 200
        response = client.post("/api/query/rpgq/cross-layer", json={
            "topic": "authority",
            "evidence": "babies",
            "semantics": "preferred",
            "shared_entity_hops": 1,
        })

    assert response.status_code == 200
    details = response.json()["details"]
    assert details["arguments"] == ["arg3"]
    assert details["rpgq"]["resolved_entities"]["evidence"] == "babies"
    assert details["rpgq"]["conjunction"] == "same_anchor"
