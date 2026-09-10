import pytest
from fastapi import HTTPException
from argqa import api
from argqa.graph_model import LayeredArgumentGraph, ArgumentNode, TripleNode
from argqa.query_engine import QueryEngine


@pytest.fixture
def graph(monkeypatch):
    graph = LayeredArgumentGraph()
    for number in (1, 2):
        graph.add_argument(ArgumentNode(f"arg{number}", f"Claim {number}"))
        graph.add_triple(TripleNode(f"stmt{number}", "authority", "is", "power", f"arg{number}", "definitional"))
        graph.g.add_edge(f"arg{number}", f"stmt{number}", type="contains")
    graph.g.add_edge("arg2", "arg1", type="Attack")
    monkeypatch.setattr(api, "_state", {"debate_id": "test", "graph": graph, "engine": QueryEngine(graph)})
    return graph


def ask(nodes=None, question="Which of these are grounded?"):
    return api.natural_language_query(api.NaturalLanguageQuery(
        question=question, debate_id="test", context_node_ids=nodes))


def test_followup_recomputes_semantics_and_initial_graph_stays_intact(graph):
    initial = ask()
    assert "arg2" in initial["node_ids"] and "arg1" not in initial["node_ids"]
    followup = ask(["arg1", "stmt1"])
    assert set(followup["node_ids"]) == {"arg1", "stmt1"}
    assert followup["context"]["scope"] == "subgraph"
    assert ask()["node_ids"] == initial["node_ids"]
    assert len(graph.g) == 4


def test_empty_scope_does_not_fall_back_to_initial(graph):
    assert ask([])["subgraph"] == {"nodes": [], "edges": []}


def test_evidence_cannot_escape_scope(graph):
    result = ask(["arg1", "stmt1"], "Show definitions about authority")
    assert set(result["node_ids"]) <= {"arg1", "stmt1"}


def test_invalid_and_cross_debate_context_rejected(graph):
    with pytest.raises(HTTPException) as error:
        ask(["missing"])
    assert error.value.status_code == 422
    with pytest.raises(HTTPException) as error:
        api.natural_language_query(api.NaturalLanguageQuery(
            question="Which are preferred?", debate_id="other", context_node_ids=["arg1"]))
    assert error.value.status_code == 409


def test_context_requires_debate_identity(graph):
    with pytest.raises(HTTPException) as error:
        api.natural_language_query(api.NaturalLanguageQuery(question="Which are preferred?", context_node_ids=[]))
    assert error.value.status_code == 422


@pytest.mark.parametrize("followup", [
    "Which of these are evidenced by babies",
    "Which of these are backed by babies?",
    "Which of these have statements with evidence about babies?",
])
def test_acceptable_then_evidence_followup(monkeypatch, followup):
    from pathlib import Path
    from argqa.loader import DebateLoader

    debate_id = "an-individual-cannot-delegate-authority-to-others-that-they-do-not-have-22050"
    graph = DebateLoader(str(Path(__file__).resolve().parents[1] / "data")).load(debate_id)
    monkeypatch.setattr(api, "_state", {
        "debate_id": debate_id, "graph": graph, "engine": QueryEngine(graph),
    })
    initial = api.natural_language_query(api.NaturalLanguageQuery(
        question="What are the acceptable arguments in this debate", debate_id=debate_id,
    ))
    context = [node["id"] for node in initial["subgraph"]["nodes"]]
    result = api.natural_language_query(api.NaturalLanguageQuery(
        question=followup, debate_id=debate_id, context_node_ids=context,
    ))
    assert result["details"]["natural_language"]["interpretation"] == {
        "family": "triple_evidence", "evidence_topic": "baby",
    }
    assert result["details"]["arguments"] == ["arg3"]
    assert result["details"]["answer_triple_ids"] == ["stmt5"]
    assert set(result["node_ids"]) <= set(context)
    assert result["details"]["coreference_expanded_triples"] == []


    
    empty = api.natural_language_query(api.NaturalLanguageQuery(
        question=followup, debate_id=debate_id, context_node_ids=["arg1", "stmt1"],
    ))
    assert empty["node_ids"] == []
    assert empty["details"]["natural_language"]["interpretation"]["family"] == "triple_evidence"


def test_unknown_evidence_is_a_valid_empty_result(graph):
    result = ask(["arg1", "stmt1"], "Which of these are evidenced by unicorns?")
    assert result["node_ids"] == []
    assert result["details"]["natural_language"]["interpretation"] == {
        "family": "triple_evidence", "evidence_topic": "unicorns",
    }
