import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from argqa.graph_model import ArgumentNode, EDGE_ATTACK, LayeredArgumentGraph
from argqa.loader import DebateLoader
from argqa.natural_language import NaturalLanguageInterpreter
from argqa.query_engine import QueryEngine
from argqa.semantics import DungAF


DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")


def test_loader_discovers_all_debates_despite_one_unambiguous_numeric_suffix_mismatch():
    refs = DebateLoader(DATA_DIR).discover()
    anonymity = next(ref for ref in refs if "right-to-anonymity" in ref.id)

    assert len(refs) == 10
    assert anonymity.id.endswith("5734")
    assert anonymity.triples_path.endswith("is-there-a-right-to-anonymity-573.json")


def test_extensions_combine_exactly_across_independent_attack_components():
    graph = LayeredArgumentGraph()
    for argument_id in "abcde":
        graph.add_argument(ArgumentNode(argument_id, argument_id))
    for source, target in (("a", "b"), ("b", "a"), ("c", "d"), ("d", "c")):
        graph.add_relation(source, target, EDGE_ATTACK)

    af = DungAF(graph)
    preferred = {frozenset(extension) for extension in af.preferred_extensions()}
    expected = {
        frozenset({"a", "c", "e"}),
        frozenset({"a", "d", "e"}),
        frozenset({"b", "c", "e"}),
        frozenset({"b", "d", "e"}),
    }

    assert preferred == expected
    assert len(af.complete_extensions()) == 9
    assert {frozenset(extension) for extension in af.stable_extensions()} == expected


def test_natural_language_thesis_query_works_for_every_discovered_debate():
    loader = DebateLoader(DATA_DIR)
    for ref in loader.discover():
        graph = loader.load(ref.id)
        result = NaturalLanguageInterpreter(QueryEngine(graph)).answer(
            "What is the thesis of this debate?"
        )

        assert result.details["natural_language"]["interpretation"]["family"] == "thesis"
        assert result.node_ids[0] == graph.thesis_id
