import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from argqa.loader import DebateLoader
from argqa.natural_language import NaturalLanguageInterpreter
from argqa.query_engine import QueryEngine


DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
DEBATE_ID = "an-individual-cannot-delegate-authority-to-others-that-they-do-not-have-22050"


def interpreter():
    graph = DebateLoader(DATA_DIR).load(DEBATE_ID)
    return NaturalLanguageInterpreter(QueryEngine(graph))


def test_natural_language_routes_semantics_and_mode():
    result = interpreter().answer("Which arguments are skeptically preferred?")
    interpretation = result.details["natural_language"]["interpretation"]
    assert interpretation == {
        "family": "semantics",
        "semantics": "preferred",
        "mode": "skeptical",
    }
    assert result.node_ids


def test_natural_language_routes_topic_and_semantics_to_cross_query():
    result = interpreter().answer("Which acceptable arguments support authority?")
    interpretation = result.details["natural_language"]["interpretation"]
    assert interpretation["family"] == "cross"
    assert interpretation["topic"] == "authority"
    assert interpretation["semantics"] == "acceptable"
    assert interpretation["polarity"] == "support"


def test_natural_language_routes_grounding_and_predicate_questions():
    unsubstantiated = interpreter().answer("Which claims are unsubstantiated?")
    prohibition = interpreter().answer("Show prohibition statements about authority.")

    assert unsubstantiated.details["natural_language"]["interpretation"]["family"] == "unsubstantiated"
    assert prohibition.details["natural_language"]["interpretation"] == {
        "family": "topic",
        "topic": "authority",
        "predicate_type": "prohibition",
        "polarity": "any",
    }


def test_natural_language_returns_thesis():
    result = interpreter().answer("What is the main claim of this debate?")
    assert result.details["thesis_id"] == "arg1"
    assert result.node_ids[0] == "arg1"


def test_partial_entity_topic_in_debate_question():
    result = interpreter().answer("What does the debate say about diapers")
    assert result.details["natural_language"]["interpretation"] == {
        "family": "concept", "topic": "diapers",
    }
    assert "arg3" in result.details["arguments"]
    assert "stmt5" in result.details["matching_triples"]


def test_partial_entity_topic_without_about():
    result = interpreter().answer("Show diapers")
    assert result.details["natural_language"]["interpretation"]["topic"] == "diapers"
    assert "arg3" in result.details["arguments"]


def test_explicit_topic_absent_from_subgraph_is_empty_not_unrecognised():
    graph = interpreter().engine.graph.induced_subgraph(["arg1", "stmt1"])
    result = NaturalLanguageInterpreter(QueryEngine(graph)).answer(
        "What does the debate say about diapers?"
    )
    assert result.details["natural_language"]["interpretation"]["family"] == "concept"
    assert result.node_ids == []
