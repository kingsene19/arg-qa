from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Protocol, Sequence, Set

from .graph_model import EDGE_ATTACK, EDGE_CONTAINS, EDGE_SUPPORT, LayeredArgumentGraph
from .text_utils import norm_entity


_STOPWORDS = {
    "a", "an", "and", "are", "argument", "arguments", "as", "at", "back", "by",
    "can", "could", "do", "does", "evidence", "for", "from", "give", "how", "in",
    "is", "it", "me", "of", "on", "openie", "or", "please", "query", "related",
    "show", "statement", "statements", "the", "to", "what", "which", "with", "you",
    "acceptable", "complete", "credulous", "grounded", "preferred", "skeptical",
    "skeptically", "stable", "supported", "semantics",
}
_SEMANTICS_WORDS = {"acceptable", "complete", "grounded", "preferred", "stable"}
_BROAD_QUESTION_WORDS = {"all", "compare", "main", "overall", "summarize", "summary", "themes"}


@dataclass(frozen=True)
class GraphRAGAnswer:


    answer_text: str
    mode: str
    triple_ids: List[str] = field(default_factory=list)
    argument_ids: List[str] = field(default_factory=list)
    entity_ids: List[str] = field(default_factory=list)
    component_ids: List[List[str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "answer_text": self.answer_text,
            "mode": self.mode,
            "triple_ids": self.triple_ids,
            "argument_ids": self.argument_ids,
            "entity_ids": self.entity_ids,
            "component_ids": self.component_ids,
        }


class ResponseGenerator(Protocol):


    def generate(self, question: str, context: Mapping[str, object], mode: str) -> str:
        ...


class DeterministicResponseGenerator:


    def generate(self, question: str, context: Mapping[str, object], mode: str) -> str:
        triples = list(context.get("triples", []))
        arguments = list(context.get("arguments", []))
        semantic_question = bool(context.get("semantic_question"))

        if semantic_question:
            limitation = (
                "This GraphRAG baseline does not calculate Dung extensions; it retrieves "
                "graph context for the question instead."
            )
        else:
            limitation = ""

        if mode == "global":
            summaries = list(context.get("component_summaries", []))
            body = " ".join(summaries[:2]) or "No connected argument component was retrieved."
            return " ".join(part for part in (limitation, body) if part)

        triple_text = "; ".join(str(item["text"]) for item in triples[:4])
        argument_text = "; ".join(str(item["text"]) for item in arguments[:3])
        if triples and ("statement" in question.lower() or "evidence" in question.lower() or "triple" in question.lower()):
            body = f"Retrieved OpenIE evidence: {triple_text}."
        elif arguments:
            body = f"Retrieved argument context: {argument_text}."
            if triple_text:
                body += f" Supporting triples: {triple_text}."
        elif triples:
            body = f"Retrieved graph evidence: {triple_text}."
        else:
            body = "No relevant graph context was retrieved."
        return " ".join(part for part in (limitation, body) if part)


class GraphRAGBaseline:


    def __init__(
        self,
        graph: LayeredArgumentGraph,
        generator: ResponseGenerator | None = None,
        max_entities: int = 4,
        max_triples: int = 8,
        max_arguments: int = 4,
    ):
        self.graph = graph
        self.generator = generator or DeterministicResponseGenerator()
        self.max_entities = max_entities
        self.max_triples = max_triples
        self.max_arguments = max_arguments

    def answer(self, question: str) -> GraphRAGAnswer:
        terms = self._query_terms(question)
        semantic_question = bool(terms & _SEMANTICS_WORDS) or bool(
            set(re.findall(r"[a-z]+", question.lower())) & _SEMANTICS_WORDS
        )
        mode = "global" if terms & _BROAD_QUESTION_WORDS else "local"
        if mode == "global":
            return self._answer_global(question, terms, semantic_question)
        return self._answer_local(question, terms, semantic_question)

    def _answer_local(self, question: str, terms: Set[str], semantic_question: bool) -> GraphRAGAnswer:
        entity_scores = self._rank_entities(terms)
        entity_ids = [entity_id for entity_id, score in entity_scores[: self.max_entities] if score > 0]
        direct_scores = self._rank_triples(terms)
        candidate_ids: Set[str] = {triple_id for triple_id, score in direct_scores if score > 0}


        
        for entity_id in entity_ids:
            for statement_id, _, edge in self.graph.g.in_edges(entity_id, data=True):
                if edge.get("type") in {"has_subject", "has_object"}:
                    candidate_ids.add(statement_id)
        if not candidate_ids and direct_scores:
            candidate_ids.add(direct_scores[0][0])
        if not candidate_ids and self.graph.thesis_id:
            candidate_ids.update(self.graph.triples_of_argument(self.graph.thesis_id))

        triple_scores = {triple_id: self._triple_score(triple_id, terms) for triple_id in candidate_ids}
        triples = sorted(candidate_ids, key=lambda item: (-triple_scores[item], item))[: self.max_triples]
        arguments = self._rank_arguments(triples, terms)
        context = {
            "triples": [self._triple_record(triple_id) for triple_id in triples],
            "arguments": [self._argument_record(argument_id) for argument_id in arguments],
            "semantic_question": semantic_question,
        }
        return GraphRAGAnswer(
            answer_text=self.generator.generate(question, context, "local"),
            mode="local",
            triple_ids=triples,
            argument_ids=arguments,
            entity_ids=entity_ids,
        )

    def _answer_global(self, question: str, terms: Set[str], semantic_question: bool) -> GraphRAGAnswer:
        components = self._argument_components()
        ranked = sorted(
            components,
            key=lambda component: (-self._component_score(component, terms), tuple(component)),
        )[:2]
        summaries = [self._component_summary(component) for component in ranked]
        context = {
            "component_summaries": summaries,
            "semantic_question": semantic_question,
        }
        return GraphRAGAnswer(
            answer_text=self.generator.generate(question, context, "global"),
            mode="global",
            component_ids=ranked,
        )

    @staticmethod
    def _query_terms(question: str) -> Set[str]:
        return {
            token for token in re.findall(r"[a-z0-9]+", norm_entity(question))
            if token not in _STOPWORDS
        }

    @staticmethod
    def _score_text(text: str, terms: Set[str]) -> float:
        if not terms:
            return 0.0
        tokens = set(re.findall(r"[a-z0-9]+", norm_entity(text)))
        return len(tokens & terms) / len(terms)

    def _rank_entities(self, terms: Set[str]) -> List[tuple[str, float]]:
        ranked = [
            (entity_id, self._score_text(self.graph.node(entity_id).get("name", ""), terms))
            for entity_id in self.graph.entities()
        ]
        return sorted(ranked, key=lambda item: (-item[1], item[0]))

    def _triple_score(self, triple_id: str, terms: Set[str]) -> float:
        triple = self.graph.node(triple_id)
        text = " ".join((triple.get("subject", ""), triple.get("predicate", ""), triple.get("object", "")))
        return self._score_text(text, terms)

    def _rank_triples(self, terms: Set[str]) -> List[tuple[str, float]]:
        return sorted(
            [(triple_id, self._triple_score(triple_id, terms)) for triple_id in self.graph.triples()],
            key=lambda item: (-item[1], item[0]),
        )

    def _rank_arguments(self, triple_ids: Iterable[str], terms: Set[str]) -> List[str]:
        candidates: Set[str] = set()
        for triple_id in triple_ids:
            argument_id = self.graph.argument_of_triple(triple_id)
            if not argument_id:
                continue
            candidates.add(argument_id)
            for _, target, edge in self.graph.g.out_edges(argument_id, data=True):
                if edge.get("type") in {EDGE_SUPPORT, EDGE_ATTACK}:
                    candidates.add(target)
            for source, _, edge in self.graph.g.in_edges(argument_id, data=True):
                if edge.get("type") in {EDGE_SUPPORT, EDGE_ATTACK}:
                    candidates.add(source)
        return sorted(
            candidates,
            key=lambda argument_id: (-self._score_text(self.graph.node(argument_id).get("text", ""), terms), argument_id),
        )[: self.max_arguments]

    def _argument_components(self) -> List[List[str]]:
        remaining = set(self.graph.arguments())
        components: List[List[str]] = []
        while remaining:
            root = min(remaining)
            remaining.remove(root)
            component = {root}
            frontier = [root]
            while frontier:
                current = frontier.pop()
                neighbours = set()
                for source, target, edge in self.graph.g.in_edges(current, data=True):
                    if edge.get("type") in {EDGE_SUPPORT, EDGE_ATTACK}:
                        neighbours.add(source)
                for source, target, edge in self.graph.g.out_edges(current, data=True):
                    if edge.get("type") in {EDGE_SUPPORT, EDGE_ATTACK}:
                        neighbours.add(target)
                for neighbour in sorted(neighbours & remaining):
                    remaining.remove(neighbour)
                    component.add(neighbour)
                    frontier.append(neighbour)
            components.append(sorted(component))
        return components

    def _component_score(self, component: Sequence[str], terms: Set[str]) -> float:
        return sum(self._score_text(self.graph.node(argument_id).get("text", ""), terms) for argument_id in component)

    def _component_summary(self, component: Sequence[str]) -> str:
        triples = sorted({triple_id for argument_id in component for triple_id in self.graph.triples_of_argument(argument_id)})
        entities = []
        for triple_id in triples:
            triple = self.graph.node(triple_id)
            for value in (triple.get("subject", ""), triple.get("object", "")):
                if value and value not in entities:
                    entities.append(value)
        concepts = ", ".join(entities[:4]) or "no extracted concepts"
        return f"Component with {len(component)} argument(s) and {len(triples)} statement(s) centres on {concepts}."

    def _triple_record(self, triple_id: str) -> Dict[str, str]:
        triple = self.graph.node(triple_id)
        return {
            "id": triple_id,
            "text": f"{triple.get('subject', '')} {triple.get('predicate', '')} {triple.get('object', '')}",
        }

    def _argument_record(self, argument_id: str) -> Dict[str, str]:
        return {"id": argument_id, "text": self.graph.node(argument_id).get("text", "")}
