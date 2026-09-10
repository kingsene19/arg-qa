import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from argqa.loader import DebateLoader
from argqa.query_engine import QueryEngine


DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
DEBATE_ID = "an-individual-cannot-delegate-authority-to-others-that-they-do-not-have-22050"


def engine():
    graph = DebateLoader(DATA_DIR).load(DEBATE_ID)
    return QueryEngine(graph)


def test_openie_pattern_requires_all_requested_slots_and_returns_provenance():

    query_engine = engine()
    result = query_engine.triple_pattern_query(
        subject="baby",
        predicate_terms=["relies"],
        object="delegation of authority to others",
    )

    assert result.details["matching_triples"] == ["stmt3"]
    assert result.details["triple_query"]["triple_required"] is True
    assert result.details["triple_query"]["operations"] == [
        "subject_match",
        "predicate_token_match",
        "object_match",
        "contains_to_argument",
    ]

    evidence = result.details["triple_evidence"]
    assert evidence == [{
        "id": "stmt3",
        "subject": "baby",
        "predicate": "relies_on",
        "object": "delegation of authority to others",
        "predicate_type": "attribution",
        "derived_from": "arg2",
        "source_argument": {
            "id": "arg2",
            "text": "A baby as an individual does not have authority to change a diaper, but it relies on delegation of that authority to others.",
        },
        "match": "matched subject + predicate + object",
        "matched_slots": ["subject", "predicate", "object"],
    }]


    
    wrong_subject = query_engine.triple_pattern_query(
        subject="individual",
        predicate_terms=["relies"],
        object="delegation of authority to others",
    )
    assert wrong_subject.details["matching_triples"] == []


def test_argument_evidence_exposes_the_contains_provenance_chain():
    query_engine = engine()
    result = query_engine.argument_evidence_query("arg4")

    assert result.details["matching_triples"] == ["stmt6"]
    evidence = result.details["triple_evidence"][0]
    assert (evidence["subject"], evidence["predicate"], evidence["object"]) == (
        "authority",
        "is_a",
        "right to act in universally preferable way",
    )
    assert evidence["derived_from"] == "arg4"
    assert evidence["source_argument"]["id"] == "arg4"
    assert "Authority" in evidence["source_argument"]["text"]
    assert set(result.node_ids) >= {"arg4", "stmt6"}


def test_direct_openie_connection_has_no_unrelated_context_triples():
    query_engine = engine()
    result = query_engine.connection_evidence_query("authority", "power")


    
    assert result.details["direct_connection_triples"] == ["stmt20"]
    assert result.details["answer_triple_ids"] == ["stmt20"]
    assert result.details["context_triple_ids"] == ["stmt20"]
    assert result.details["matching_triples"] == ["stmt20"]
    assert result.details["arguments"] == ["arg13"]

    evidence = result.details["triple_evidence"]
    assert evidence[0]["id"] == "stmt20"
    assert evidence[0]["match"] == "mentions both concepts"
    assert evidence[0]["source_argument"]["id"] == "arg13"
