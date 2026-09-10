from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Dict, Iterable, List, Sequence

from .graphrag_baseline import GraphRAGBaseline
from .loader import DebateLoader
from .natural_language import NaturalLanguageInterpreter
from .query_engine import QueryEngine


RESPONSE_FIELDS = [
    "id", "category", "dataset_id", "dataset_label", "query",
    "aag_response", "graphrag_response", "annotator_notes",
]


def create_response_template(source_path: str | Path, output_path: str | Path) -> int:

    with Path(source_path).open(newline="", encoding="utf-8") as stream:
        source_rows = list(csv.DictReader(stream))
    rows = [
        {
            "id": row["id"],
            "category": row["category"],
            "dataset_id": row["dataset_id"],
            "dataset_label": row.get("dataset_label", ""),
            "query": row["query"],
            "aag_response": "",
            "graphrag_response": "",
            "annotator_notes": "",
        }
        for row in source_rows
    ]
    _write_rows(output_path, rows)
    return len(rows)


def populate_responses(
    input_path: str | Path,
    output_path: str | Path,
    data_dir: str | Path = "data",
    systems: Sequence[str] = ("aag", "graphrag"),
) -> int:

    unknown = set(systems) - {"aag", "graphrag"}
    if unknown:
        raise ValueError(f"Unsupported systems: {', '.join(sorted(unknown))}")
    with Path(input_path).open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    if set(RESPONSE_FIELDS) - set(rows[0] if rows else RESPONSE_FIELDS):
        raise ValueError("Input must be a response-only CSV created by create_response_template.")

    loader = DebateLoader(str(data_dir))
    engines: Dict[str, QueryEngine] = {}
    graphrag: Dict[str, GraphRAGBaseline] = {}
    for row in rows:
        dataset_id = row["dataset_id"]
        if dataset_id not in engines:
            graph = loader.load(dataset_id)
            engines[dataset_id] = QueryEngine(graph)
            graphrag[dataset_id] = GraphRAGBaseline(graph)
        if "aag" in systems:
            row["aag_response"] = NaturalLanguageInterpreter(engines[dataset_id]).answer(row["query"]).answer_text
        if "graphrag" in systems:
            row["graphrag_response"] = graphrag[dataset_id].answer(row["query"]).answer_text
    _write_rows(output_path, rows)
    return len(rows)


def _write_rows(path: str | Path, rows: Iterable[Dict[str, str]]) -> None:
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=RESPONSE_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description='Create and populate response-only CSVs for AAG versus GraphRAG evaluation.')
    commands = parser.add_subparsers(dest="command", required=True)
    template = commands.add_parser("template", help="Create an empty response-only CSV.")
    template.add_argument("--source", default="evaluation_queries.csv")
    template.add_argument("--output", default="cross_evaluation_responses.csv")

    respond = commands.add_parser("respond", help="Fill selected response columns.")
    respond.add_argument("--input", default="cross_evaluation_responses.csv")
    respond.add_argument("--output", default="cross_evaluation_responses.csv")
    respond.add_argument("--data-dir", default="data")
    respond.add_argument("--systems", default="aag,graphrag")

    args = parser.parse_args()
    if args.command == "template":
        count = create_response_template(args.source, args.output)
    else:
        systems = tuple(part.strip() for part in args.systems.split(",") if part.strip())
        count = populate_responses(args.input, args.output, args.data_dir, systems)
    print(f"Processed {count} evaluation rows.")


if __name__ == "__main__":
    main()
