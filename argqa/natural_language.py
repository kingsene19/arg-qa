from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .query_engine import QueryEngine, QueryResult
from .text_utils import norm_entity


SEMANTICS = ("grounded", "preferred", "complete", "stable", "ideal", "acceptable")

CATEGORY_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("prohibition", r"\b(?:prohibition|prohibitions|forbidden|cannot|can't|may not)\b"),
    ("permission", r"\b(?:permission|permissions|permitted|allowed|allowance)\b"),
    ("definitional", r"\b(?:definition|definitions|definitional|defined|define|meaning|mean)\b"),
    ("causal", r"\b(?:causal|caus(?:e|es|ed|ing)|lead(?:s|ing)? to|enable(?:s|d|ing)?)\b"),
    ("attribution", r"\b(?:attribution|rel(?:y|ies|ied|ying) on|deriv(?:e|es|ed|ing)|stem(?:s|med|ming) from)\b"),
)


INTENT_WORDS = {
    "a", "an", "and", "about", "all", "analyze", "argument", "arguments",
    "are", "as", "ask", "backed", "by", "can", "claim", "claims", "concept",
    "concepts", "debate", "describe", "does", "evidence", "explain", "find", "for",
    "from", "give", "graph", "how", "in", "is", "list", "me", "of", "on", "or",
    "please", "question", "related", "show", "statement", "statements", "tell", "the",
    "these", "those", "them", "ones", "only", "now", "then", "among", "these arguments",
    "this", "to", "what", "which", "with", "would", "you",
    "acceptable", "admissible", "attack", "attacks", "against", "complete", "credulous",
    "grounded", "preferred", "skeptical", "stable", "support", "supported", "supporting",
    "unsubstantiated", "ungrounded", "undefined", "definition", "definitions", "definitional",
    "permission", "permissions", "prohibition", "prohibitions", "causal", "attribution",
}


@dataclass(frozen=True)
class Interpretation:
    family: str
    topic: Optional[str] = None
    related_topic: Optional[str] = None
    evidence_topic: Optional[str] = None
    argument_id: Optional[str] = None
    semantics: Optional[str] = None
    mode: Optional[str] = None
    polarity: Optional[str] = None
    predicate_type: Optional[str] = None

    def to_dict(self) -> Dict[str, str]:
        return {
            key: value
            for key, value in {
                "family": self.family,
                "topic": self.topic,
                "related_topic": self.related_topic,
                "evidence_topic": self.evidence_topic,
                "argument_id": self.argument_id,
                "semantics": self.semantics,
                "mode": self.mode,
                "polarity": self.polarity,
                "predicate_type": self.predicate_type,
            }.items()
            if value is not None
        }


class DeterministicInterpreter:


    def __init__(self, engine: QueryEngine):
        self.engine = engine

    def answer(self, question: str) -> QueryResult:
        question = " ".join(question.split())
        if not question:
            return QueryResult(
                query="natural_language:empty",
                answer_text="Ask a question about the loaded debate.",
            )

        lowered = question.lower()
        topics = self._extract_topics(question)
        topic = topics[0] if topics else self._extract_topic(question)
        connection_entities = self._extract_connection_entities(question)
        evidence_topic = self._extract_evidence_constraint(question)
        semantics = self._extract_semantics(lowered)
        mode = self._extract_mode(lowered)
        polarity = self._extract_polarity(lowered)
        predicate_type = self._extract_predicate_type(lowered)
        argument_id = self._extract_argument_id(lowered)
        triple_pattern = self._extract_triple_pattern(lowered, topics)

        if self._is_thesis_question(lowered):
            result, interpretation = self._thesis_result(), Interpretation("thesis")
        elif argument_id and self._is_evidence_question(lowered):
            result = self.engine.argument_evidence_query(argument_id)
            interpretation = Interpretation("argument_evidence", argument_id=argument_id)
        elif self._is_unsubstantiated_question(lowered):
            result, interpretation = self.engine.unsubstantiated_claims(), Interpretation("unsubstantiated")
        elif self._is_ungrounded_question(lowered):
            result, interpretation = self.engine.ungrounded_concepts(), Interpretation("ungrounded")
        elif semantics and topic and evidence_topic:
            result = self.engine.rpgq_cross_layer_query(
                topic=topic,
                evidence=evidence_topic,
                semantics=semantics,
                mode=mode,
            )
            interpretation = Interpretation(
                "rpgq_cross_layer",
                topic=topic,
                evidence_topic=evidence_topic,
                semantics=semantics,
                mode=mode,
                polarity=polarity,
            )
        elif semantics and topic:
            result = self.engine.cross_query(
                topic, polarity, semantics, mode, predicate_type=predicate_type
            )
            interpretation = Interpretation(
                "cross", topic=topic, semantics=semantics, mode=mode, polarity=polarity,
                predicate_type=predicate_type,
            )
        elif evidence_topic and not semantics:

            

            

            result = self.engine.evidence_query(
                evidence_topic, predicate_type=predicate_type, max_hops=0
            )
            interpretation = Interpretation(
                "triple_evidence", evidence_topic=evidence_topic,
                predicate_type=predicate_type,
            )

        

        
        elif predicate_type == "definitional" and topic and self._is_evidence_question(lowered):
            result = self.engine.evidence_query(topic, predicate_type=predicate_type)
            interpretation = Interpretation(
                "triple_evidence", topic=topic, predicate_type=predicate_type
            )
        elif connection_entities:
            first_entity, second_entity = connection_entities
            result = self.engine.connection_evidence_query(first_entity, second_entity)
            interpretation = Interpretation(
                "triple_connection", topic=first_entity, related_topic=second_entity
            )
        elif triple_pattern:

            

            result = self.engine.triple_pattern_query(**triple_pattern)
            interpretation = Interpretation("triple_pattern", topic=topic)
        elif predicate_type and topic and self._is_concept_question(lowered):
            result = self.engine.concept_query(topic, predicate_type=predicate_type)
            interpretation = Interpretation("concept", topic=topic, predicate_type=predicate_type)
        elif predicate_type and topic:

            

            result = self.engine.topic_query(topic, polarity, predicate_type=predicate_type)
            interpretation = Interpretation(
                "topic", topic=topic, polarity=polarity, predicate_type=predicate_type
            )
        elif len(topics) >= 2 and self._is_connection_question(lowered):
            result = self.engine.connection_evidence_query(topics[0], topics[1])
            interpretation = Interpretation(
                "triple_connection", topic=topics[0], related_topic=topics[1]
            )
        elif topic and self._is_evidence_question(lowered):
            result = self.engine.evidence_query(topic, predicate_type=predicate_type)
            interpretation = Interpretation("triple_evidence", topic=topic, predicate_type=predicate_type)
        elif predicate_type:
            result = self.engine.predicate_type_query(predicate_type)
            interpretation = Interpretation("predicate_type", predicate_type=predicate_type)
        elif semantics:
            result = self.engine.semantics_query(semantics, mode)
            interpretation = Interpretation("semantics", semantics=semantics, mode=mode)
        elif topic:
            if self._is_concept_question(lowered):
                result = self.engine.concept_query(topic)
                interpretation = Interpretation("concept", topic=topic)
            else:
                result = self.engine.topic_query(topic, polarity)
                interpretation = Interpretation("topic", topic=topic, polarity=polarity)
        else:
            result = QueryResult(
                query="natural_language:unmatched",
                answer_text=(
                    "I could not identify a debate concept or supported query type. "
                    "Try asking about a concept in this debate, an argumentation semantics "
                    "(grounded, preferred, complete, stable, acceptable), a claim category, "
                    "or unsubstantiated claims."
                ),
            )
            interpretation = Interpretation("unmatched")

        return self._with_interpretation(result, question, interpretation)

    def _with_interpretation(
        self, result: QueryResult, question: str, interpretation: Interpretation
    ) -> QueryResult:
        details = dict(result.details)
        details["natural_language"] = {
            "question": question,
            "interpretation": interpretation.to_dict(),
        }
        return QueryResult(
            query=f"natural_language:{result.query}",
            answer_text=result.answer_text,
            node_ids=result.node_ids,
            details=details,
        )

    def _thesis_result(self) -> QueryResult:
        thesis_id = self.engine.graph.thesis_id
        if not thesis_id or thesis_id not in self.engine.graph.g.nodes:
            return QueryResult(query="thesis", answer_text="This debate has no identified thesis.")
        thesis = self.engine.graph.node(thesis_id)
        triples = self.engine.graph.triples_of_argument(thesis_id)
        return QueryResult(
            query="thesis",
            answer_text=f"The thesis is {thesis_id}: {thesis.get('text', '')}",
            node_ids=[thesis_id] + triples,
            details={"thesis_id": thesis_id, "triples": triples},
        )

    def _extract_topic(self, question: str) -> Optional[str]:

        topics = self._extract_topics(question)
        if topics:
            return topics[0]


        

        about = re.search(r"\babout\s+(.+?)(?:[?.!]|$)", question, flags=re.IGNORECASE)
        if about:
            phrase = self._clean_connection_phrase(about.group(1))
            if phrase:
                return phrase

        normalized_question = norm_entity(question)
        if not normalized_question:
            return None

        exact: List[Tuple[int, str]] = []
        for normalized, raw in self._entity_candidates():
            if normalized and re.search(rf"(?<!\w){re.escape(normalized)}(?!\w)", normalized_question):
                exact.append((len(normalized.split()), raw))
        if exact:
            return max(exact, key=lambda candidate: candidate[0])[1]

        words = [word for word in normalized_question.split() if word not in INTENT_WORDS]
        for width in range(min(4, len(words)), 0, -1):
            for start in range(len(words) - width + 1):
                phrase = " ".join(words[start:start + width])
                if self.engine._direct_matches(phrase):
                    return phrase
        return None

    def _extract_topics(self, question: str) -> List[str]:

        normalized_question = norm_entity(question)
        candidates = list(self._entity_candidates())
        exact_matches: List[Tuple[int, int, str, str]] = []
        for normalized, raw in candidates:
            for found in re.finditer(rf"(?<!\w){re.escape(normalized)}(?!\w)", normalized_question):
                exact_matches.append((found.start(), found.end(), raw, normalized))

        selected: List[Tuple[int, int, str, str]] = []
        selected_spans: List[Tuple[int, int]] = []
        for start, end, raw, normalized in sorted(
            exact_matches, key=lambda match: (match[0], -(match[1] - match[0]), match[2])
        ):
            if raw in {chosen[2] for chosen in selected}:
                continue
            if any(start < chosen_end and end > chosen_start for chosen_start, chosen_end in selected_spans):
                continue
            selected.append((start, end, raw, normalized))
            selected_spans.append((start, end))


        

        question_tokens = [
            (match.group(), match.start())
            for match in re.finditer(r"[a-z0-9]+", normalized_question)
            if match.group() not in INTENT_WORDS
        ]
        selected_normalized = {chosen[3] for chosen in selected}
        selected_raw = {chosen[2] for chosen in selected}
        for normalized, raw in candidates:
            if raw in selected_raw or normalized in selected_normalized:
                continue
            if any(normalized in chosen or chosen in normalized for chosen in selected_normalized):
                continue
            candidate_tokens = normalized.split()
            matched_tokens = {
                token
                for token, _ in question_tokens
                if any(self._entity_tokens_match(token, candidate) for candidate in candidate_tokens)
            }
            if len(matched_tokens) < 2:
                continue

            

            
            if any(
                any(
                    self._entity_tokens_match(token, selected_token)
                    for token in matched_tokens
                    for selected_token in chosen.split()
                )
                for chosen in selected_normalized
            ):
                continue
            matched_positions = [
                position for token, position in question_tokens if token in matched_tokens
            ]
            selected.append((min(matched_positions), min(matched_positions) + len(normalized), raw, normalized))
            selected_normalized.add(normalized)
            selected_raw.add(raw)

        return [raw for _, _, raw, _ in sorted(selected)]

    @staticmethod
    def _entity_tokens_match(first: str, second: str) -> bool:

        def singular(token: str) -> str:
            if token.endswith("ies") and len(token) > 4:
                return token[:-3] + "y"
            if token.endswith("es") and len(token) > 4:
                return token[:-1]
            if token.endswith("s") and len(token) > 3:
                return token[:-1]
            return token

        first, second = singular(first), singular(second)
        if first == second:
            return True
        if len(first) < 4 or len(second) < 4:
            return False
        return first[:4] == second[:4]

    def _resolve_entity_phrase(self, phrase: str) -> str:

        phrase = self._clean_connection_phrase(phrase)
        if self.engine._direct_matches(phrase):
            return phrase

        phrase_tokens = [token for token in norm_entity(phrase).split() if token not in INTENT_WORDS]
        if len(phrase_tokens) == 1:
            single_token = phrase_tokens[0]
            candidates = [
                (len(normalized.split()), raw)
                for normalized, raw in self._entity_candidates()
                if len(normalized.split()) == 1
                and self._entity_tokens_match(single_token, normalized)
            ]
            return min(candidates)[1] if candidates else phrase
        if len(phrase_tokens) < 2:
            return phrase

        best: Optional[Tuple[int, int, str]] = None
        for normalized, raw in self._entity_candidates():
            candidate_tokens = normalized.split()
            matched = sum(
                any(self._entity_tokens_match(token, candidate) for candidate in candidate_tokens)
                for token in phrase_tokens
            )
            if matched < 2 or matched * 2 < len(phrase_tokens):
                continue
            score = (matched, -len(candidate_tokens), raw)
            if best is None or score > best:
                best = score
        return best[2] if best else phrase

    @staticmethod
    def _clean_connection_phrase(phrase: str) -> str:
        phrase = phrase.strip(" .?!,;:")
        return re.sub(
            r"^(?:how\s+(?:is|are)|what\s+(?:is|are)|the\s+)?"
            r"(?:(?:extracted\s+)?(?:openie\s+)?(?:statements?|triples?|claims?)\s+(?:about\s+)?)?",
            "",
            phrase,
            flags=re.IGNORECASE,
        ).strip()

    def _extract_connection_entities(self, question: str) -> Optional[Tuple[str, str]]:

        patterns = (
            r"\b(?:link|links|linked|linking|connect|connects|connected|connecting)\s+"
            r"(?P<first>.+?)\s+(?:to|and|with)\s+(?P<second>.+?)(?:[?.!]|$)",
            r"\bbetween\s+(?P<first>.+?)\s+and\s+(?P<second>.+?)(?:[?.!]|$)",
            r"\b(?:claims?|statements?|triples?)\s+about\s+(?P<first>.+?)\s+"
            r"(?:concern|concerns|concerning)\s+(?P<second>.+?)(?:[?.!]|$)",
            r"\b(?P<first>.+?)\s+(?:connected|linked|related)\s+(?:to|with)\s+"
            r"(?P<second>.+?)(?:[?.!]|$)",
        )
        for pattern in patterns:
            match = re.search(pattern, question, flags=re.IGNORECASE)
            if not match:
                continue
            first = self._clean_connection_phrase(match.group("first"))
            second = self._clean_connection_phrase(match.group("second"))
            if first and second:
                return self._resolve_entity_phrase(first), self._resolve_entity_phrase(second)
        return None

    def _extract_evidence_constraint(self, question: str) -> Optional[str]:

        patterns = (
            r"\b(?:evidenced|backed|supported)\s+(?:by|from)\s+(?P<entity>.+?)(?:[?.!,;]|$)",
            r"\bwith\s+evidence\s+(?:about|of|from)\s+(?P<entity>.+?)(?:[?.!,;]|$)",
        )
        for pattern in patterns:
            match = re.search(pattern, question, flags=re.IGNORECASE)
            if match:
                phrase = self._clean_connection_phrase(match.group("entity"))
                return self._resolve_entity_phrase(phrase) if phrase else None
        return None

    def _entity_candidates(self) -> Iterable[Tuple[str, str]]:

        seen = set()
        for statement_id in self.engine.graph.triples():
            data = self.engine.graph.node(statement_id)
            for raw in (data.get("subject", ""), data.get("object", "")):
                normalized = norm_entity(raw)
                if normalized and normalized not in seen:
                    seen.add(normalized)
                    yield normalized, raw

    @staticmethod
    def _extract_semantics(question: str) -> Optional[str]:
        for semantics in SEMANTICS:
            if re.search(rf"\b{semantics}\b", question):
                return semantics
        if re.search(r"\badmissible\b", question):
            return "acceptable"
        return None

    @staticmethod
    def _extract_mode(question: str) -> str:
        skeptical = r"\b(?:skeptical(?:ly)?|sceptical(?:ly)?|necessarily|every preferred extension|all preferred extensions)\b"
        return "skeptical" if re.search(skeptical, question) else "credulous"

    @staticmethod
    def _extract_polarity(question: str) -> str:
        if re.search(r"\b(?:against|attack(?:s|ed|ing)?|oppos(?:e|es|ed|ing)|counterargument)\b", question):
            return "attack"
        if re.search(r"\b(?:in support of|support(?:s|ed|ing)?|in favou?r of|defend(?:s|ed|ing)?)\b", question):
            return "support"
        return "any"

    @staticmethod
    def _extract_predicate_type(question: str) -> Optional[str]:
        for category, pattern in CATEGORY_PATTERNS:
            if re.search(pattern, question):
                return category
        return None

    def _extract_relation_terms(self, question: str, topics: List[str]) -> List[str]:

        terms = []
        topic_words = {
            word
            for topic in topics
            for word in norm_entity(topic).split()
        }
        predicates = [self.engine.graph.node(tid).get("predicate", "") for tid in self.engine.graph.triples()]
        for word in re.findall(r"[a-z]+", question):
            if word in INTENT_WORDS or word in topic_words or word in terms:
                continue
            if any(self.engine._relation_tokens_match(word, predicate) for predicate in predicates):
                terms.append(word)
        return terms

    def _extract_triple_pattern(self, question: str, topics: List[str]) -> Optional[Dict[str, object]]:

        relation_terms = self._extract_relation_terms(question, topics)
        if not relation_terms or not topics:
            return None


        if re.match(r"^(?:who|which (?:person|people|entity|entities))\b", question):
            return {"predicate_terms": relation_terms, "object": topics[-1]}


        
        if re.search(r"\b(?:what|how|does|do)\b", question):
            return {"subject": topics[0], "predicate_terms": relation_terms}

        return None

    @staticmethod
    def _extract_argument_id(question: str) -> Optional[str]:
        match = re.search(r"\b(?:argument\s*|arg\s*)(\d+)\b", question)
        return f"arg{match.group(1)}" if match else None

    @staticmethod
    def _is_unsubstantiated_question(question: str) -> bool:
        return bool(re.search(
            r"\b(?:unsubstantiated|unsupported|not supported|lack(?:ing)? (?:any )?support)\b", question
        ))

    @staticmethod
    def _is_ungrounded_question(question: str) -> bool:
        return bool(re.search(
            r"\b(?:ungrounded|undefined|not defined|lack(?:ing)? (?:a )?definition)\b", question
        ))

    @staticmethod
    def _is_thesis_question(question: str) -> bool:
        return bool(re.search(r"\b(?:thesis|main claim|central claim)\b", question))

    @staticmethod
    def _is_evidence_question(question: str) -> bool:
        return bool(re.search(
            r"\b(?:openie|triple|triples|evidence|statement|statements|extracted|provenance|"
            r"backing|backed by|assert(?:s|ed|ing)?|connect(?:s|ed|ing)?|link(?:s|ed|ing)?|"
            r"shared entit(?:y|ies))\b",
            question,
        ))

    @classmethod
    def _is_connection_question(cls, question: str) -> bool:
        return cls._is_evidence_question(question) or bool(re.search(
            r"\b(?:between|concern(?:s|ed|ing)?|relat(?:e|es|ed|ing)|connection|effect(?:s)?)\b",
            question,
        ))

    @staticmethod
    def _is_concept_question(question: str) -> bool:
        return bool(re.search(
            r"\b(?:what does|tell me about|explain|describe|meaning of|what is|define)\b", question
        ))


class NaturalLanguageInterpreter:
    """Use a request-scoped provider, or the configured server/offline interpreter."""
    def __init__(self, engine, previous_engine=None, history=None, scope="initial", client=None):
        self.engine = engine
        self.previous_engine = previous_engine
        self.history = history
        self.scope = scope
        self.client = client

    def answer(self, question):
        if self.client is None and os.environ.get("ARGQA_INTERPRETER", "groq") == "deterministic":
            return DeterministicInterpreter(self.engine).answer(question)
        from .llm_interpreter import LLMInterpreter
        return LLMInterpreter(self.engine, self.previous_engine, self.history,
                              scope=self.scope, client=self.client).answer(question)
