from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from .graph_model import (
    EDGE_HAS_OBJECT,
    EDGE_HAS_SUBJECT,
    EDGE_CONTAINS,
    EDGE_SELECTS,
    LayeredArgumentGraph,
)
from .predicates import ALL_CATEGORIES
from .rpgq import EdgeStep, NodeCondition, PathConstraint, RPGQEvaluator, RPGQQuery, RegularPath, property_contains
from .semantics import DungAF
from .solver import backend_info
from .text_utils import norm_entity


@dataclass
class QueryResult:
    query: str
    answer_text: str
    node_ids: List[str] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "answer_text": self.answer_text,
            "node_ids": self.node_ids,
            "details": self.details,
        }


class QueryEngine:
    def __init__(self, graph: LayeredArgumentGraph):
        self.graph = graph
        self.af = DungAF(graph)


    

    def _triples_of_arguments(self, arg_ids: List[str]) -> List[str]:
        triples: Set[str] = set()
        for a in arg_ids:
            triples.update(self.graph.triples_of_argument(a))
        return sorted(triples)

    def _coreference_paths(self, source_ids: Set[str], max_hops: int = 2) -> Dict[str, List[Dict[str, str]]]:

        paths: Dict[str, List[Dict[str, str]]] = {source_id: [] for source_id in source_ids}
        frontier = list(source_ids)
        for _ in range(max_hops):
            next_frontier: List[str] = []
            for current in frontier:
                for target, entity in self.graph.shared_entity_neighbors(current):
                    if target in paths:
                        continue
                    paths[target] = paths[current] + [{
                        "from": current, "to": target, "entity": entity,
                    }]
                    next_frontier.append(target)
            if not next_frontier:
                break
            frontier = next_frontier
        return paths

    def _matching_slots(self, triple_id: str, terms: List[str]) -> List[str]:

        triple = self.graph.node(triple_id)
        slots = []
        for slot in ("subject", "predicate", "object"):
            field_value = triple.get(slot, "")
            if any(self._field_matches(term, field_value) for term in terms):
                slots.append(slot)
        return slots

    def _triple_evidence_records(self, triple_ids: List[str], direct_ids: Set[str],
                                 matched_roles: Optional[Dict[str, str]] = None,
                                 matched_slots: Optional[Dict[str, List[str]]] = None) -> List[Dict[str, Any]]:
        records = []
        for triple_id in triple_ids:
            triple = self.graph.node(triple_id)
            source_id = self.graph.argument_of_triple(triple_id)
            records.append({
                "id": triple_id,
                "subject": triple.get("subject", ""),
                "predicate": triple.get("predicate", ""),
                "object": triple.get("object", ""),
                "predicate_type": triple.get("predicate_type", "other"),
                "derived_from": source_id,
                "source_argument": {
                    "id": source_id,
                    "text": self.graph.node(source_id).get("text", "") if source_id else "",
                } if source_id else None,
                "match": (matched_roles or {}).get(
                    triple_id, "direct" if triple_id in direct_ids else "shared entity"
                ),
                "matched_slots": (matched_slots or {}).get(triple_id, ["text"]),
            })
        return records

    def evidence_query(self, keyword: str, predicate_type: Optional[str] = None,
                       max_hops: int = 2) -> QueryResult:

        direct_ids = set(self._direct_matches(keyword))
        paths = self._coreference_paths(direct_ids, max_hops=max_hops)
        matched_ids = set(paths)
        if predicate_type:
            matched_ids = {
                triple_id for triple_id in matched_ids
                if self.graph.node(triple_id).get("predicate_type") == predicate_type
            }

        direct_matches = sorted(direct_ids & matched_ids)
        expanded_matches = sorted(matched_ids - direct_ids)
        triples = sorted(matched_ids)
        arguments = sorted({
            self.graph.argument_of_triple(triple_id)
            for triple_id in triples
            if self.graph.argument_of_triple(triple_id)
        })
        path_node_ids = {
            step["from"]
            for triple_id in expanded_matches
            for step in paths[triple_id]
        } | {
            step["to"]
            for triple_id in expanded_matches
            for step in paths[triple_id]
        }
        node_ids = sorted(set(arguments) | set(triples) | path_node_ids)
        category_note = f" '{predicate_type}'" if predicate_type else ""
        text = (f"OpenIE evidence for '{keyword}': {len(direct_matches)} direct{category_note} statement(s) "
                f"and {len(expanded_matches)} statement(s) reached through shared entities, "
                f"with provenance in {len(arguments)} argument(s).")
        roles = {
            **{triple_id: "direct entity match" for triple_id in direct_matches},
            **{triple_id: "linked through shared entity" for triple_id in expanded_matches},
        }
        slots_by_triple = {
            **{triple_id: self._matching_slots(triple_id, [keyword]) for triple_id in direct_matches},
            **{triple_id: ["shared-entity path"] for triple_id in expanded_matches},
        }

        return QueryResult(
            query=f"evidence:{keyword}" + (f":{predicate_type}" if predicate_type else ""),
            answer_text=text,
            node_ids=node_ids,
            details={
                "arguments": arguments,
                "matching_triples": triples,
                "answer_triple_ids": triples,
                "context_triple_ids": triples,
                "direct_triples": direct_matches,
                "coreference_expanded_triples": expanded_matches,
                "coreference_paths": {
                    triple_id: paths[triple_id]
                    for triple_id in expanded_matches
                },
                "triple_evidence": self._triple_evidence_records(
                    triples, set(direct_matches), roles, slots_by_triple
                ),
                "predicate_type": predicate_type,
                "triple_query": {
                    "kind": "entity_evidence",
                    "triple_required": True,
                    "plan": {
                        "entity": keyword,
                        "predicate_type": predicate_type,
                        "shared_entity_hops": max_hops,
                    },
                    "answer_triple_ids": triples,
                    "context_triple_ids": triples,
                    "operations": [
                        "match_subject_predicate_or_object",
                        "exact_normalized_shared_entity_expand",
                        "contains_to_argument",
                    ],
                },
            },
        )

    def connection_evidence_query(self, first_entity: str, second_entity: str,
                                  max_hops: int = 3) -> QueryResult:

        first_direct = set(self._direct_matches(first_entity))
        second_direct = set(self._direct_matches(second_entity))
        shared_triples = sorted(first_direct & second_direct)
        paths = self._coreference_paths(first_direct, max_hops=max_hops)

        

        bridge_targets = [] if shared_triples else sorted(
            triple_id for triple_id in second_direct
            if triple_id in paths and paths[triple_id]
        )
        bridge_node_ids = {
            step["from"]
            for triple_id in bridge_targets
            for step in paths[triple_id]
        } | {
            step["to"]
            for triple_id in bridge_targets
            for step in paths[triple_id]
        }
        answer_triples = sorted(set(shared_triples) | set(bridge_targets))
        context_triples = sorted(
            set(shared_triples)
            if shared_triples
            else first_direct | second_direct | bridge_node_ids
        )
        arguments = sorted({
            self.graph.argument_of_triple(triple_id)
            for triple_id in context_triples
            if self.graph.argument_of_triple(triple_id)
        })
        direct_ids = first_direct | second_direct
        slots_by_triple = {
            triple_id: self._matching_slots(triple_id, [first_entity, second_entity])
            for triple_id in shared_triples
        }
        text = (f"OpenIE connection between '{first_entity}' and '{second_entity}': "
                f"{len(shared_triples)} statement(s) mention both concepts directly and "
                f"{len(bridge_targets)} statement(s) are reached through shared-entity paths "
                f"across {len(arguments)} argument(s).")
        return QueryResult(
            query=f"connection_evidence:{first_entity}:{second_entity}",
            answer_text=text,
            node_ids=sorted(set(arguments) | set(context_triples)),
            details={
                "arguments": arguments,
                "matching_triples": answer_triples,
                "answer_triple_ids": answer_triples,
                "context_triple_ids": context_triples,
                "direct_connection_triples": shared_triples,
                "coreference_connection_paths": {
                    triple_id: paths[triple_id]
                    for triple_id in bridge_targets
                },
                "triple_evidence": self._triple_evidence_records(
                    answer_triples,
                    direct_ids,
                    {
                        **{triple_id: "mentions both concepts" for triple_id in shared_triples},
                        **{triple_id: "connected through shared entities" for triple_id in bridge_targets},
                    },
                    {
                        **slots_by_triple,
                        **{triple_id: ["shared-entity path"] for triple_id in bridge_targets},
                    },
                ),
                "entities": [first_entity, second_entity],
                "triple_query": {
                    "kind": "connection",
                    "triple_required": True,
                    "plan": {
                        "first_entity": first_entity,
                        "second_entity": second_entity,
                        "shared_entity_hops": max_hops,
                    },
                    "answer_triple_ids": answer_triples,
                    "context_triple_ids": context_triples,
                    "operations": [
                        "match_both_concepts_in_subject_predicate_or_object",
                        "exact_normalized_shared_entity_path_if_needed",
                        "contains_to_argument",
                    ],
                },
            },
        )

    def argument_evidence_query(self, argument_id: str) -> QueryResult:

        if argument_id not in self.graph.g.nodes or self.graph.node(argument_id).get("layer") != "argument":
            return QueryResult(
                query=f"argument_evidence:{argument_id}",
                answer_text=f"I could not find argument '{argument_id}' in this debate.",
            )

        triples = sorted(self.graph.triples_of_argument(argument_id))
        relations = []
        neighbours: Set[str] = set()
        for source, target, edge in self.graph.g.in_edges(argument_id, data=True):
            if edge.get("type") in {"Support", "Attack"}:
                relations.append({"from": source, "to": target, "type": edge["type"]})
                neighbours.add(source)
        for source, target, edge in self.graph.g.out_edges(argument_id, data=True):
            if edge.get("type") in {"Support", "Attack"}:
                relations.append({"from": source, "to": target, "type": edge["type"]})
                neighbours.add(target)
        text = (f"{argument_id} is grounded in {len(triples)} extracted OpenIE statement(s) and has "
                f"{len(relations)} support/attack relation(s) to other arguments.")
        return QueryResult(
            query=f"argument_evidence:{argument_id}",
            answer_text=text,
            node_ids=sorted({argument_id, *triples, *neighbours}),
            details={
                "argument": argument_id,
                "matching_triples": triples,
                "triple_evidence": self._triple_evidence_records(
                    triples,
                    set(triples),
                    {triple_id: "contained in this argument" for triple_id in triples},
                    {triple_id: ["source argument"] for triple_id in triples},
                ),
                "argument_relations": relations,
                "answer_triple_ids": triples,
                "context_triple_ids": triples,
                "triple_query": {
                    "kind": "argument_provenance",
                    "triple_required": True,
                    "plan": {"argument": argument_id},
                    "answer_triple_ids": triples,
                    "context_triple_ids": triples,
                    "operations": ["contains_to_argument", "support_attack_neighbors"],
                },
            },
        )

    @staticmethod
    def _relation_tokens_match(query_term: str, predicate: str) -> bool:

        query_tokens = [token for token in re.split(r"[_\s]+", norm_entity(query_term)) if token]
        predicate_tokens = [token for token in re.split(r"[_\s]+", predicate.lower()) if token]
        if not query_tokens or not predicate_tokens:
            return False

        def stem(token: str) -> str:
            if token.endswith("ies") and len(token) > 4:
                return token[:-3] + "y"
            if token.endswith("es") and len(token) > 4:
                return token[:-1]
            if token.endswith("s") and len(token) > 3:
                return token[:-1]
            return token

        return all(
            any(
                stem(query_token) == stem(predicate_token)
                or (len(stem(query_token)) >= 4 and stem(predicate_token).startswith(stem(query_token)))
                or (len(stem(predicate_token)) >= 4 and stem(query_token).startswith(stem(predicate_token)))
                for predicate_token in predicate_tokens
            )
            for query_token in query_tokens
        )

    @staticmethod
    def _field_matches(query_value: str, field_value: str) -> bool:
        query_normalized = norm_entity(query_value)
        field_normalized = norm_entity(field_value)
        return bool(
            query_normalized and field_normalized
            and (query_normalized in field_normalized or field_normalized in query_normalized)
        )

    def triple_pattern_query(self, subject: Optional[str] = None,
                             predicate_terms: Optional[List[str]] = None,
                             object: Optional[str] = None) -> QueryResult:

        predicate_terms = predicate_terms or []
        if not any((subject, predicate_terms, object)):
            return QueryResult(
                query="triple_pattern:empty",
                answer_text="Supply a subject, relation, or object to search OpenIE statements.",
            )

        matching = []
        roles: Dict[str, str] = {}
        slots_by_triple: Dict[str, List[str]] = {}
        for triple_id in self.graph.triples():
            triple = self.graph.node(triple_id)
            if subject and not self._field_matches(subject, triple.get("subject", "")):
                continue
            if object and not self._field_matches(object, triple.get("object", "")):
                continue
            if predicate_terms and not any(
                self._relation_tokens_match(term, triple.get("predicate", ""))
                for term in predicate_terms
            ):
                continue
            matching.append(triple_id)
            matched_slots = []
            if subject:
                matched_slots.append("subject")
            if predicate_terms:
                matched_slots.append("predicate")
            if object:
                matched_slots.append("object")
            roles[triple_id] = "matched " + " + ".join(matched_slots)
            slots_by_triple[triple_id] = matched_slots

        arguments = sorted({
            self.graph.argument_of_triple(triple_id)
            for triple_id in matching
            if self.graph.argument_of_triple(triple_id)
        })
        filters = []
        if subject:
            filters.append(f"subject '{subject}'")
        if predicate_terms:
            filters.append("relation " + " / ".join(predicate_terms))
        if object:
            filters.append(f"object '{object}'")
        text = (f"OpenIE triple pattern ({', '.join(filters)}): found {len(matching)} statement(s) "
                f"with provenance in {len(arguments)} argument(s).")
        return QueryResult(
            query="triple_pattern:" + ":".join(filter for filter in (subject, *predicate_terms, object) if filter),
            answer_text=text,
            node_ids=arguments + sorted(matching),
            details={
                "arguments": arguments,
                "matching_triples": sorted(matching),
                "answer_triple_ids": sorted(matching),
                "triple_evidence": self._triple_evidence_records(
                    sorted(matching), set(matching), roles, slots_by_triple
                ),
                "triple_pattern": {
                    "subject": subject,
                    "predicate_terms": predicate_terms,
                    "object": object,
                },
                "triple_query": {
                    "kind": "pattern",
                    "triple_required": True,
                    "plan": {
                        "subject": subject,
                        "predicate_terms": predicate_terms,
                        "object": object,
                    },
                    "answer_triple_ids": sorted(matching),
                    "context_triple_ids": sorted(matching),
                    "operations": [
                        *( ["subject_match"] if subject else [] ),
                        *( ["predicate_token_match"] if predicate_terms else [] ),
                        *( ["object_match"] if object else [] ),
                        "contains_to_argument",
                    ],
                },
            },
        )

    def _semantic_argument_ids(self, semantics: str, mode: str) -> List[str]:

        semantics = semantics.lower()
        if semantics == "grounded":
            return sorted(self.af.grounded_extension())
        if semantics == "ideal":
            return sorted(self.af.ideal_extension())
        if semantics in {"preferred", "acceptable"}:
            return sorted(self.af.acceptable_arguments(mode))
        if semantics == "complete":
            return self._extension_arguments(self.af.complete_extensions(), mode)
        if semantics == "stable":
            return self._extension_arguments(self.af.stable_extensions(), mode)
        raise ValueError(f"Unknown semantics '{semantics}'.")

    def _property_graph_matching_slots(self, triple_id: str, entity: str) -> List[str]:

        triple = self.graph.node(triple_id)
        return [
            slot for slot in ("subject", "predicate", "object")
            if property_contains(triple.get(slot, ""), entity)
        ]

    def rpgq_cross_layer_query(
        self,
        topic: str,
        evidence: str,
        semantics: str = "preferred",
        mode: str = "credulous",
        max_shared_entity_hops: int = 1,
        evidence_slot: str = "subject",
    ) -> QueryResult:

        if max_shared_entity_hops < 0 or max_shared_entity_hops > 3:
            raise ValueError("max_shared_entity_hops must be between 0 and 3")
        if evidence_slot not in {"subject", "predicate", "object"}:
            raise ValueError("evidence_slot must be subject, predicate, or object")

        semantic_arguments = self._semantic_argument_ids(semantics, mode)
        property_graph, semantic_node_id = self.graph.property_graph_view(
            semantics, mode, semantic_arguments
        )

        direct_topic_path = RegularPath((
            EdgeStep((EDGE_CONTAINS,), direction="out"),
        ))
        topic_paths = [direct_topic_path]
        for hops in range(1, max_shared_entity_hops + 1):
            steps = [EdgeStep((EDGE_CONTAINS,), direction="out")]
            for _ in range(hops):
                steps.extend((
                    EdgeStep((EDGE_HAS_SUBJECT, EDGE_HAS_OBJECT), direction="out"),
                    EdgeStep((EDGE_HAS_SUBJECT, EDGE_HAS_OBJECT), direction="in"),
                ))
            topic_paths.append(RegularPath(tuple(steps)))

        query = RPGQQuery(
            name="semantic_topic_evidence",
            anchor=NodeCondition(labels=("Argument",)),
            constraints=(
                PathConstraint(
                    alias="semantic_membership",
                    paths=(RegularPath((EdgeStep((EDGE_SELECTS,), direction="in"),)),),
                    terminal=NodeCondition(
                        labels=("SemanticsRun",), ids=frozenset({semantic_node_id})
                    ),
                ),
                PathConstraint(
                    alias="topic_relation",
                    paths=tuple(topic_paths),
                    terminal=NodeCondition(
                        labels=("OpenIEStatement",), any_property_contains=topic
                    ),
                ),
                PathConstraint(
                    alias="evidence",
                    paths=(RegularPath((EdgeStep((EDGE_CONTAINS,), direction="out"),)),),
                    terminal=NodeCondition(
                        labels=("OpenIEStatement",), contains=((evidence_slot, evidence),)
                    ),
                ),
            ),
        )
        evaluated = RPGQEvaluator(property_graph).evaluate(query)

        answer_arguments = sorted(binding.anchor_id for binding in evaluated.bindings)
        answer_triples: Set[str] = set()
        context_triples: Set[str] = set()
        witness_nodes: Set[str] = set(answer_arguments)
        bindings = []
        for binding in evaluated.bindings:
            serialized = binding.to_dict()
            bindings.append(serialized)
            for path in binding.witnesses.get("evidence", ()):
                answer_triples.add(path.terminal_id)
            for paths in binding.witnesses.values():
                for path in paths:
                    for node_id in path.node_ids:
                        if node_id in self.graph.g:
                            witness_nodes.add(node_id)
                            if self.graph.node(node_id).get("layer") == "triple":
                                context_triples.add(node_id)

        evidence_triples = set(answer_triples)
        topic_triples = context_triples - evidence_triples
        roles = {
            **{triple_id: f"evidence {evidence_slot} match" for triple_id in evidence_triples},
            **{triple_id: "topic relationship witness" for triple_id in topic_triples},
        }
        slots_by_triple = {
            **{triple_id: [evidence_slot] for triple_id in evidence_triples},
            **{
                triple_id: self._property_graph_matching_slots(triple_id, topic)
                for triple_id in topic_triples
            },
        }
        all_triples = sorted(context_triples)
        answer_triple_ids = sorted(answer_triples)
        if answer_arguments:
            text = (
                f"{len(answer_arguments)} {semantics} argument(s) satisfy both property-graph constraints: "
                f"related to '{topic}' and evidenced by '{evidence}' in the same argument."
            )
        else:
            text = (
                f"No {semantics} arguments satisfy both property-graph constraints: "
                f"related to '{topic}' and evidenced by '{evidence}' in the same argument."
            )

        rpgq_plan = {
            **evaluated.query.to_dict(),
            "semantics": {
                "name": semantics,
                "mode": mode,
                "semantic_run": semantic_node_id,
                "selected_argument_ids": semantic_arguments,
            },
            "resolved_entities": {"topic": topic, "evidence": evidence},
            "same_argument": True,
            "dropped_constraints": [],
            "answer_argument_ids": answer_arguments,
            "answer_triple_ids": answer_triple_ids,
            "context_triple_ids": all_triples,
        }
        return QueryResult(
            query=f"rpgq:{semantics}:{mode}:{topic}:{evidence}",
            answer_text=text,
            node_ids=sorted(witness_nodes),
            details={
                "arguments": answer_arguments,
                "matching_triples": all_triples,
                "answer_triple_ids": answer_triple_ids,
                "context_triple_ids": all_triples,
                "semantic_arguments": semantic_arguments,
                "topic": topic,
                "evidence": evidence,
                "rpgq": rpgq_plan,
                "rpgq_bindings": bindings,
                "triple_evidence": self._triple_evidence_records(
                    all_triples, evidence_triples, roles, slots_by_triple
                ),
                "triple_query": {
                    "kind": "rpgq_cross_layer",
                    "triple_required": True,
                    "plan": {
                        "semantics": semantics,
                        "mode": mode,
                        "topic": topic,
                        "evidence": evidence,
                        "evidence_slot": evidence_slot,
                        "shared_entity_hops": max_shared_entity_hops,
                    },
                    "answer_triple_ids": answer_triple_ids,
                    "context_triple_ids": all_triples,
                    "operations": [
                        "SemanticsRun_SELECTS_Argument",
                        "Argument_CONTAINS_OpenIEStatement",
                        "Statement_Entity_Statement_shared_entity_join",
                        "same_argument_conjunction",
                    ],
                },
            },
        )


    

    @staticmethod
    def _extension_arguments(extensions, mode):
        if not extensions:
            return []
        if mode == "skeptical":
            return sorted(set(extensions[0]).intersection(*extensions[1:]))
        return sorted(set().union(*extensions))

    def semantics_query(self, semantics: str, mode: str = "credulous") -> QueryResult:
        semantics = semantics.lower()
        if semantics == "ideal":
            args = sorted(self.af.ideal_extension())
            text = f"The ideal extension contains {len(args)} argument(s)."
        elif semantics == "grounded":
            args = sorted(self.af.grounded_extension())
            text = f"The grounded extension contains {len(args)} argument(s)."
        elif semantics == "preferred":
            exts = self.af.preferred_extensions()
            args = sorted(self.af.acceptable_arguments(mode))
            text = (f"There are {len(exts)} preferred extension(s). "
                    f"{'Union' if mode == 'credulous' else 'Intersection'} "
                    f"({mode}) contains {len(args)} argument(s).")
        elif semantics == "complete":
            exts = self.af.complete_extensions()
            args = self._extension_arguments(exts, mode)
            text = f"There are {len(exts)} complete extension(s), {len(args)} argument(s) are selected ({mode})."
        elif semantics == "stable":
            exts = self.af.stable_extensions()
            args = self._extension_arguments(exts, mode)
            text = f"There are {len(exts)} stable extension(s), {len(args)} argument(s) are selected ({mode})."
        elif semantics == "acceptable":
            args = sorted(self.af.acceptable_arguments(mode))
            text = f"{len(args)} argument(s) are {mode}ly acceptable (in {'some' if mode=='credulous' else 'every'} preferred extension)."
        else:
            return QueryResult(query=semantics, answer_text=f"Unknown semantics '{semantics}'.", node_ids=[])


        

        
        triples = self._triples_of_arguments(args)
        text += f" These arguments are backed by {len(triples)} OpenIE statement(s)."

        return QueryResult(
            query=f"{semantics} ({mode})",
            answer_text=text,
            node_ids=args + triples,
            details={
                "semantics": semantics, "mode": mode,
                "arguments": args, "triples": triples,
                "extensions_full": {
                    ("preferred_extensions" if semantics == "acceptable" else
                     f"{semantics}_extension" if semantics in {"grounded", "ideal"} else
                     f"{semantics}_extensions"):
                    args if semantics in {"grounded", "ideal"} else
                    [sorted(ext) for ext in (self.af.preferred_extensions() if semantics == "acceptable" else exts)]
                },
                "solver": backend_info(),
            },
        )

    def acceptable_arguments(self, mode: str = "credulous") -> QueryResult:
        return self.semantics_query("acceptable", mode)


    

    def _direct_matches(self, keyword: str) -> List[str]:
        kw_norm = norm_entity(keyword)
        kw_raw = keyword.lower().strip()
        hits = []
        for tid in self.graph.triples():
            d = self.graph.node(tid)
            subj, pred, obj = d.get("subject", ""), d.get("predicate", ""), d.get("object", "")
            haystack_raw = f"{subj} {pred} {obj}".lower()
            haystack_norm = f"{norm_entity(subj)} {norm_entity(obj)}"
            if kw_raw in haystack_raw or (kw_norm and kw_norm in haystack_norm):
                hits.append(tid)
        return hits

    def _matching_triples(self, keyword: str, expand_coreference: bool = True,
                          max_hops: int = 1,
                          predicate_type: Optional[str] = None) -> List[str]:

        direct = self._direct_matches(keyword)
        if not expand_coreference or not direct:
            matches = direct
        else:
            visited: Set[str] = set(direct)
            frontier: Set[str] = set(direct)
            for _ in range(max_hops):
                next_frontier: Set[str] = set()
                for tid in frontier:
                    for neighbor in self.graph.coreferenced_triples(tid):
                        if neighbor not in visited:
                            visited.add(neighbor)
                            next_frontier.add(neighbor)
                frontier = next_frontier
                if not frontier:
                    break
            matches = sorted(visited)

        if predicate_type is None:
            return sorted(matches)
        return sorted(
            tid for tid in matches
            if self.graph.node(tid).get("predicate_type") == predicate_type
        )

    def topic_query(self, keyword: str, polarity: str = "any", expand_coreference: bool = True,
                    predicate_type: Optional[str] = None) -> QueryResult:

        matching_triples = self._matching_triples(
            keyword, expand_coreference=expand_coreference, predicate_type=predicate_type
        )
        direct_triples = {
            tid for tid in self._direct_matches(keyword)
            if predicate_type is None or self.graph.node(tid).get("predicate_type") == predicate_type
        }
        parent_args: Set[str] = set()
        for tid in matching_triples:
            parent = self.graph.argument_of_triple(tid)
            if parent:
                parent_args.add(parent)

        if polarity == "any":
            selected = parent_args
        else:
            selected = set()
            for a in parent_args:
                targets = (self.graph.supports_by(a) if polarity == "support" else self.graph.attacks_by(a))
                if targets:
                    selected.add(a)
                sources = (self.graph.supporters_of(a) if polarity == "support" else self.graph.attackers_of(a))
                selected.update(sources)
            if not selected:
                selected = parent_args

        related_triples = sorted(m for m in matching_triples if self.graph.argument_of_triple(m) in selected)
        node_ids = sorted(selected) + related_triples

        expanded_count = len(matching_triples) - len(direct_triples & set(matching_triples))
        pol_text = {"support": "in support of", "attack": "against", "any": "related to"}[polarity]
        text = f"Found {len(selected)} argument(s) {pol_text} '{keyword}', backed by {len(related_triples)} statement(s)"
        if expand_coreference and expanded_count > 0:
            text += f" ({expanded_count} found only via shared normalised entities)."
        else:
            text += "."

        return QueryResult(
            query=f"topic:{polarity}:{keyword}" + (f":{predicate_type}" if predicate_type else ""),
            answer_text=text,
            node_ids=node_ids,
            details={"arguments": sorted(selected), "matching_triples": related_triples,
                     "direct_matches": sorted(direct_triples), "expanded_matches": expanded_count,
                     "predicate_type": predicate_type},
        )


    

    def concept_query(self, entity: str, max_hops: int = 1,
                      predicate_type: Optional[str] = None) -> QueryResult:

        matching = self._matching_triples(
            entity, expand_coreference=True, max_hops=max_hops, predicate_type=predicate_type
        )
        by_category: Dict[str, List[str]] = {c: [] for c in ALL_CATEGORIES}
        parent_args: Set[str] = set()
        for tid in matching:
            d = self.graph.node(tid)
            by_category.setdefault(d.get("predicate_type", "other"), []).append(tid)
            parent = self.graph.argument_of_triple(tid)
            if parent:
                parent_args.add(parent)

        category_note = f" '{predicate_type}'" if predicate_type else ""
        text = (f"'{entity}' appears (directly or via shared normalised entities) in {len(matching)}{category_note} statement(s) "
                f"across {len(parent_args)} argument(s).")
        return QueryResult(
            query=f"concept:{entity}" + (f":{predicate_type}" if predicate_type else ""),
            answer_text=text,
            node_ids=sorted(parent_args) + sorted(matching),
            details={
                "arguments": sorted(parent_args),
                "matching_triples": sorted(matching),
                "predicate_type": predicate_type,
                "by_predicate_category": {k: v for k, v in by_category.items() if v},
            },
        )


    

    def predicate_type_query(self, predicate_type: str) -> QueryResult:
        predicate_type = predicate_type.lower()
        if predicate_type not in ALL_CATEGORIES:
            return QueryResult(
                query=f"predicate_type:{predicate_type}",
                answer_text=f"Unknown predicate type '{predicate_type}'. Valid types: {', '.join(ALL_CATEGORIES)}.",
                node_ids=[],
            )
        triples = self.graph.triples_with_predicate_type(predicate_type)
        parent_args = sorted({self.graph.argument_of_triple(t) for t in triples if self.graph.argument_of_triple(t)})
        text = f"{len(triples)} statement(s) are '{predicate_type}' claims, drawn from {len(parent_args)} argument(s)."
        return QueryResult(
            query=f"predicate_type:{predicate_type}",
            answer_text=text,
            node_ids=parent_args + sorted(triples),
            details={"arguments": parent_args, "matching_triples": sorted(triples)},
        )

    def predicate_type_topic_query(self, predicate_type: str, keyword: str) -> QueryResult:

        predicate_type = predicate_type.lower()
        if predicate_type not in ALL_CATEGORIES:
            return QueryResult(
                query=f"predicate_type_topic:{predicate_type}:{keyword}",
                answer_text=f"Unknown predicate type '{predicate_type}'.",
                node_ids=[],
            )

        return self.topic_query(keyword, predicate_type=predicate_type)


    

    def unsubstantiated_claims(self) -> QueryResult:

        unsubstantiated = []
        for a in self.graph.arguments():
            if self.graph.supporters_of(a):
                continue
            triples = self.graph.triples_of_argument(a)
            is_self_evidencing = any(
                self.graph.node(t).get("predicate_type") == "definitional" for t in triples
            )
            if not is_self_evidencing:
                unsubstantiated.append(a)

        triples = self._triples_of_arguments(sorted(unsubstantiated))
        text = f"{len(unsubstantiated)} argument(s) assert a claim with no supporting argument backing it."
        return QueryResult(
            query="unsubstantiated_claims",
            answer_text=text,
            node_ids=sorted(unsubstantiated) + triples,
            details={"arguments": sorted(unsubstantiated), "triples": triples,
                     "criterion": "no incoming Support edge and no definitional (self-evidencing) triple"},
        )

    def ungrounded_concepts(self) -> QueryResult:

        defined_concepts: Set[str] = set()
        mentioned_concepts: Dict[str, List[str]] = {}

        for tid in self.graph.triples():
            d = self.graph.node(tid)
            subj, obj = d.get("subject", ""), d.get("object", "")
            for concept in (subj, obj):
                c = norm_entity(concept)
                if not c:
                    continue
                mentioned_concepts.setdefault(c, []).append(tid)
            if d.get("predicate_type") == "definitional":
                defined_concepts.add(norm_entity(subj))

        ungrounded = sorted(c for c in mentioned_concepts if c not in defined_concepts)
        triple_ids = sorted({tid for c in ungrounded for tid in mentioned_concepts[c]})

        text = f"{len(ungrounded)} concept(s) are used in the argument's evidence but never explicitly defined."
        return QueryResult(
            query="ungrounded_concepts",
            answer_text=text,
            node_ids=triple_ids,
            details={"ungrounded_concepts": ungrounded[:200]},
        )


    

    def cross_query(self, keyword: Optional[str] = None, polarity: str = "any",
                     semantics: Optional[str] = None, mode: str = "credulous",
                     predicate_type: Optional[str] = None) -> QueryResult:

        if keyword is None and semantics is None:
            return QueryResult(query="cross:empty", answer_text="Please supply a keyword and/or a semantics.", node_ids=[])

        if keyword is None:
            return self.semantics_query(semantics, mode)
        if semantics is None:
            return self.topic_query(keyword, polarity, predicate_type=predicate_type)

        topic_res = self.topic_query(keyword, polarity, predicate_type=predicate_type)
        topic_args = set(topic_res.details.get("arguments", []))
        sem_res = self.semantics_query(semantics, mode)
        sem_args = set(sem_res.details.get("arguments", []))

        final_args = sorted(topic_args & sem_args)
        related_triples = sorted(t for t in topic_res.details.get("matching_triples", [])
                                  if self.graph.argument_of_triple(t) in final_args)

        pol_text = {"support": "in support of", "attack": "against", "any": "related to"}[polarity]
        sem_phrase = "acceptable" if semantics == "acceptable" else f"in the {semantics} extension(s)"
        text = (f"{len(final_args)} argument(s) are {sem_phrase} ({mode}) "
                f"AND {pol_text} '{keyword}', backed by {len(related_triples)} statement(s).")
        return QueryResult(
            query=f"cross:{semantics}:{mode}:{polarity}:{keyword}" + (f":{predicate_type}" if predicate_type else ""),
            answer_text=text,
            node_ids=final_args + related_triples,
            details={"arguments": final_args, "matching_triples": related_triples,
                     "topic_arguments": sorted(topic_args), "semantics_arguments": sorted(sem_args),
                     "predicate_type": predicate_type},
        )
