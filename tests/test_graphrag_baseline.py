import csv
import os

from argqa.cross_evaluation import RESPONSE_FIELDS, create_response_template
from argqa.graphrag_baseline import GraphRAGBaseline
from argqa.loader import DebateLoader


DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
ROOT_DIR = os.path.join(os.path.dirname(__file__), "..")
AUTHORITY = "an-individual-cannot-delegate-authority-to-others-that-they-do-not-have-22050"


def test_local_graphrag_retrieves_graph_evidence_without_using_semantics():
    baseline = GraphRAGBaseline(DebateLoader(DATA_DIR).load(AUTHORITY))
    result = baseline.answer("Show the OpenIE evidence about change diapers.")

    assert result.mode == "local"
    assert "stmt2" in result.triple_ids
    assert "Retrieved OpenIE evidence" in result.answer_text


def test_semantic_question_is_explicitly_not_claimed_as_dung_reasoning():
    baseline = GraphRAGBaseline(DebateLoader(DATA_DIR).load(AUTHORITY))
    result = baseline.answer("Which arguments are grounded?")

    assert "does not calculate Dung extensions" in result.answer_text


def test_response_template_removes_self_evaluation_columns(tmp_path):
    output = tmp_path / "responses.csv"
    count = create_response_template(os.path.join(ROOT_DIR, "evaluation_queries.csv"), output)
    with output.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))

    assert count == 100
    assert list(rows[0]) == RESPONSE_FIELDS
    assert not {"expected_family", "expected_argument_ids", "expected_statement_ids", "validation_note"} & set(rows[0])
    assert rows[0]["aag_response"] == ""
    assert rows[0]["graphrag_response"] == ""
