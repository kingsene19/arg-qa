import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from argqa.loader import DebateLoader
from argqa.natural_language import NaturalLanguageInterpreter
from argqa.query_engine import QueryEngine


DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")


def ask(debate_id, question):
    graph = DebateLoader(DATA_DIR).load(debate_id)
    return NaturalLanguageInterpreter(QueryEngine(graph)).answer(question)


def test_two_concept_question_requires_both_openie_concepts():
    result = ask(
        "api-payloads-should-reflect-the-unit-system-preference-of-the-user-59146",
        "Which extracted statements link server-side conversion to caching?",
    )

    assert result.details["natural_language"]["interpretation"]["family"] == "triple_connection"
    assert result.details["matching_triples"] == ["stmt21", "stmt8"]
    assert result.details["triple_query"]["triple_required"] is True


def test_natural_phrase_variant_resolves_to_its_extracted_entity():
    result = ask(
        "api-payloads-should-reflect-the-unit-system-preference-of-the-user-59146",
        "How is API evolution connected to server-side conversion?",
    )

    interpretation = result.details["natural_language"]["interpretation"]
    assert interpretation["topic"] == "API to evolve without client updates"
    assert result.details["matching_triples"] == ["stmt3"]


def test_extracted_definition_question_preserves_raw_relations():
    result = ask(
        "an-individual-cannot-delegate-authority-to-others-that-they-do-not-have-22050",
        "How do extracted statements define authority and power?",
    )

    assert result.details["natural_language"]["interpretation"]["family"] == "triple_evidence"
    assert result.details["matching_triples"] == ["stmt20", "stmt6", "stmt7"]
    assert {item["predicate"] for item in result.details["triple_evidence"]} == {
        "is_a", "can_mean", "means"
    }


def test_who_question_uses_predicate_and_object_slots_not_category_search():
    result = ask(
        "an-individual-cannot-delegate-authority-to-others-that-they-do-not-have-22050",
        "Who relies on delegation of authority to others?",
    )

    assert result.details["natural_language"]["interpretation"]["family"] == "triple_pattern"
    assert result.details["matching_triples"] == ["stmt3"]
    assert result.details["triple_evidence"][0]["predicate"] == "relies_on"


def test_relation_question_keeps_raw_anonymity_predicates_visible():
    result = ask(
        "is-there-a-right-to-anonymity-5734",
        "What does anonymity enable or protect?",
    )

    assert result.details["natural_language"]["interpretation"]["family"] == "triple_pattern"
    assert result.details["matching_triples"] == ["stmt17", "stmt24", "stmt8"]
    assert {item["predicate"] for item in result.details["triple_evidence"]} == {
        "protects_dissenters_from", "is_needed_to_protect_people_from", "may_enable"
    }
