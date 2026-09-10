import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from argqa.builder import build_graph
from argqa.loader import DebateLoader
from argqa.semantics import DungAF
from argqa.query_engine import QueryEngine

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
DEBATE_ID = "an-individual-cannot-delegate-authority-to-others-that-they-do-not-have-22050"
ARG_PATH = os.path.join(DATA_DIR, "graph", DEBATE_ID + ".json")
TRIPLES_PATH = os.path.join(DATA_DIR, "triples", DEBATE_ID + ".json")


def test_loader_discovers_debate():
    loader = DebateLoader(DATA_DIR)
    refs = loader.discover()
    ids = [r.id for r in refs]
    assert DEBATE_ID in ids


def test_loader_loads_debate_by_id():
    loader = DebateLoader(DATA_DIR)
    g = loader.load(DEBATE_ID)
    assert g.debate_name
    assert len(g.arguments()) == 18


def test_predicate_classification_is_stored_on_triple_nodes():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    from argqa.predicates import ALL_CATEGORIES
    for tid in g.triples():
        assert g.node(tid)["predicate_type"] in ALL_CATEGORIES

    predicate_types = {g.node(t)["predicate"]: g.node(t)["predicate_type"] for t in g.triples()}
    assert predicate_types["cannot_give"] == "prohibition"
    assert predicate_types["is_a"] == "definitional"
    assert predicate_types["relies_on"] == "attribution"


def test_build_graph():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    assert len(g.arguments()) == 18
    assert len(g.triples()) == 27

    assert len(g.edges_of_type("contains")) == 27


def test_grounded_extension_is_conflict_free():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    af = DungAF(g)
    grounded = af.grounded_extension()
    assert af.is_conflict_free(set(grounded))
    assert af.is_admissible(set(grounded))


def test_preferred_extensions_are_admissible_and_maximal():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    af = DungAF(g)
    preferred = af.preferred_extensions()
    assert len(preferred) >= 1
    for ext in preferred:
        assert af.is_admissible(set(ext))

        assert not any(ext < other for other in preferred)


def test_topic_query_finds_murder_arguments():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    qe = QueryEngine(g)
    res = qe.topic_query("murder", "any")
    assert res.node_ids  
    assert any(a in res.details["arguments"] for a in ("arg11", "arg16", "arg17", "arg18"))


def test_unsubstantiated_claims_returns_arguments():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    qe = QueryEngine(g)
    res = qe.unsubstantiated_claims()
    assert isinstance(res.details["arguments"], list)
    assert all(n.startswith("arg") for n in res.details["arguments"])

    assert all(n.startswith(("arg", "stmt")) for n in res.node_ids)


def test_ungrounded_concepts_returns_triples():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    qe = QueryEngine(g)
    res = qe.ungrounded_concepts()
    assert all(n.startswith("stmt") for n in res.node_ids)


def test_cross_query_subset_of_topic_and_semantics():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    qe = QueryEngine(g)
    topic = set(qe.topic_query("authority", "support").details["arguments"])
    sem = set(qe.semantics_query("grounded").details["arguments"])
    cross = qe.cross_query(keyword="authority", polarity="support", semantics="grounded")
    cross_args = set(cross.details["arguments"])
    assert cross_args <= topic
    assert cross_args <= sem


def test_semantics_query_propagates_to_triples():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    qe = QueryEngine(g)
    res = qe.semantics_query("grounded")
    args = set(res.details["arguments"])
    triples = set(res.details["triples"])
    assert triples  

    assert all(g.argument_of_triple(t) in args for t in triples)


def test_predicate_type_query_prohibition():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    qe = QueryEngine(g)
    res = qe.predicate_type_query("prohibition")
    assert res.details["matching_triples"]
    for t in res.details["matching_triples"]:
        assert g.node(t)["predicate_type"] == "prohibition"


def test_concept_query_expands_via_coreference():
    g = build_graph(ARG_PATH, TRIPLES_PATH)
    qe = QueryEngine(g)
    res = qe.concept_query("authority", max_hops=1)
    assert res.details["matching_triples"]
    assert res.details["arguments"]

    from argqa.predicates import ALL_CATEGORIES
    assert set(res.details["by_predicate_category"].keys()) <= set(ALL_CATEGORIES)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok  {name}")
    print("All tests passed.")
