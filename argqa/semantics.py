from __future__ import annotations

import os
from itertools import product
from typing import Dict, FrozenSet, Iterable, List, Set

from .graph_model import EDGE_ATTACK, LayeredArgumentGraph
from .solver import solve


class SemanticsTooComplexError(RuntimeError):
    pass


MAX_COMPONENT_ARGUMENTS = 24
MAX_COMBINED_EXTENSIONS = 20_000


class DungAF:
    def __init__(self, graph: LayeredArgumentGraph):
        self.graph = graph
        self.args: List[str] = graph.arguments()
        self.args_set: Set[str] = set(self.args)

        self.attackers: Dict[str, Set[str]] = {a: set() for a in self.args}
        for u, v in graph.edges_of_type(EDGE_ATTACK):
            if u in self.args_set and v in self.args_set:
                self.attackers[v].add(u)


    

    def attacks(self, a: str, b: str) -> bool:
        return a in self.attackers.get(b, set())

    def is_conflict_free(self, s: Set[str]) -> bool:
        for a in s:
            for b in s:
                if self.attacks(a, b):
                    return False
        return True

    def defends(self, s: Set[str], a: str) -> bool:

        for attacker in self.attackers.get(a, set()):
            if not any(self.attacks(member, attacker) for member in s):
                return False
        return True

    def is_admissible(self, s: Set[str]) -> bool:
        if not self.is_conflict_free(s):
            return False
        return all(self.defends(s, a) for a in s)

    def is_complete(self, s: Set[str], universe: Iterable[str] | None = None) -> bool:

        if not self.is_admissible(s):
            return False
        for a in (self.args if universe is None else universe):
            if a not in s and self.defends(s, a):
                return False
        return True


    

    def grounded_extension(self) -> FrozenSet[str]:
        if os.environ.get("ARGQA_SEMANTICS_BACKEND", "solver") != "python":
            return solve(self.args, self.attackers, "SE-GR")[0]

        s: Set[str] = set()
        changed = True
        while changed:
            changed = False
            for a in self.args:
                if a not in s and self.defends(s, a):
                    s.add(a)
                    changed = True
        return frozenset(s)


    

    

    

    

    def _attack_components(self) -> List[List[str]]:
        neighbours: Dict[str, Set[str]] = {arg: set() for arg in self.args}
        for target, attackers in self.attackers.items():
            for attacker in attackers:
                neighbours[target].add(attacker)
                neighbours[attacker].add(target)

        components: List[List[str]] = []
        remaining = set(self.args)
        while remaining:
            root = min(remaining)
            component = {root}
            frontier = [root]
            remaining.remove(root)
            while frontier:
                current = frontier.pop()
                for neighbour in neighbours[current]:
                    if neighbour in remaining:
                        remaining.remove(neighbour)
                        component.add(neighbour)
                        frontier.append(neighbour)
            components.append(sorted(component))
        return components

    def _conflict_free_sets(self, args: Iterable[str] | None = None) -> List[Set[str]]:
        results: List[Set[str]] = []
        scoped_args = list(self.args if args is None else args)

        def backtrack(idx: int, current: Set[str]):
            if idx == len(scoped_args):
                results.append(set(current))
                return
            a = scoped_args[idx]

            backtrack(idx + 1, current)

            if not self.attacks(a, a) and all(not self.attacks(a, m) and not self.attacks(m, a) for m in current):
                current.add(a)
                backtrack(idx + 1, current)
                current.remove(a)

        backtrack(0, set())
        return results

    @staticmethod
    def _maximal(extensions: List[FrozenSet[str]]) -> List[FrozenSet[str]]:
        return [extension for extension in extensions if not any(extension < other for other in extensions)]

    def _complete_extensions_for(self, args: List[str]) -> List[FrozenSet[str]]:
        self._ensure_component_is_enumerable(args)
        extensions = [
            frozenset(extension)
            for extension in self._conflict_free_sets(args)
            if self.is_complete(extension, args)
        ]
        return sorted(set(extensions), key=lambda extension: (len(extension), sorted(extension)))

    def _preferred_extensions_for(self, args: List[str]) -> List[FrozenSet[str]]:
        return self._maximal(self._complete_extensions_for(args))

    def _stable_extensions_for(self, args: List[str]) -> List[FrozenSet[str]]:
        self._ensure_component_is_enumerable(args)
        args_set = set(args)
        extensions = []
        for extension in self._conflict_free_sets(args):
            attacked = {
                target
                for source in extension
                for target in args
                if self.attacks(source, target)
            }
            if attacked == args_set - extension:
                extensions.append(frozenset(extension))
        return sorted(set(extensions), key=lambda extension: (len(extension), sorted(extension)))

    @staticmethod
    def _combine_extensions(
        extension_groups: List[List[FrozenSet[str]]], semantics_name: str
    ) -> List[FrozenSet[str]]:
        count = 1
        for group in extension_groups:
            count *= len(group)
            if count > MAX_COMBINED_EXTENSIONS:
                raise SemanticsTooComplexError(
                    f"{semantics_name.capitalize()} semantics has more than "
                    f"{MAX_COMBINED_EXTENSIONS:,} extensions to return."
                )
        return sorted(
            [frozenset().union(*extensions) for extensions in product(*extension_groups)],
            key=lambda extension: (len(extension), sorted(extension)),
        )

    @staticmethod
    def _ensure_component_is_enumerable(args: List[str]) -> None:
        if len(args) > MAX_COMPONENT_ARGUMENTS:
            raise SemanticsTooComplexError(
                f"A connected attack component has {len(args)} arguments; exact extension "
                f"enumeration is limited to {MAX_COMPONENT_ARGUMENTS}."
            )

    def complete_extensions(self) -> List[FrozenSet[str]]:
        if os.environ.get("ARGQA_SEMANTICS_BACKEND", "solver") != "python":
            return solve(self.args, self.attackers, "EE-CO")

        groups = [self._complete_extensions_for(component) for component in self._attack_components()]
        return self._combine_extensions(groups, "complete")

    def preferred_extensions(self) -> List[FrozenSet[str]]:
        if os.environ.get("ARGQA_SEMANTICS_BACKEND", "solver") != "python":
            return solve(self.args, self.attackers, "EE-PR")

        groups = [self._preferred_extensions_for(component) for component in self._attack_components()]
        return self._combine_extensions(groups, "preferred")

    def stable_extensions(self) -> List[FrozenSet[str]]:
        if os.environ.get("ARGQA_SEMANTICS_BACKEND", "solver") != "python":
            return solve(self.args, self.attackers, "EE-ST")

        groups = [self._stable_extensions_for(component) for component in self._attack_components()]
        if any(not group for group in groups):
            return []
        return self._combine_extensions(groups, "stable")


    

    def ideal_extension(self) -> FrozenSet[str]:
        if os.environ.get("ARGQA_SEMANTICS_BACKEND", "solver") != "python":
            return solve(self.args, self.attackers, "SE-ID")[0]
        intersection = set(self.acceptable_arguments("skeptical"))
        self._ensure_component_is_enumerable(sorted(intersection))
        candidates = [frozenset(s) for s in self._conflict_free_sets(sorted(intersection))
                      if self.is_admissible(s)]
        return max(candidates, key=len)

    def acceptable_arguments(self, mode: str = "credulous") -> FrozenSet[str]:

        preferred = self.preferred_extensions()
        if not preferred:
            return frozenset()
        if mode == "credulous":
            result: Set[str] = set()
            for s in preferred:
                result |= s
            return frozenset(result)
        else:
            result = set(preferred[0])
            for s in preferred[1:]:
                result &= s
            return frozenset(result)

    def status(self, arg_id: str) -> Dict[str, bool]:

        grounded = self.grounded_extension()
        preferred = self.preferred_extensions()
        stable = self.stable_extensions()
        return {
            "in_grounded": arg_id in grounded,
            "in_all_preferred": all(arg_id in s for s in preferred) if preferred else False,
            "in_some_preferred": any(arg_id in s for s in preferred),
            "in_some_stable": any(arg_id in s for s in stable),
            "is_attacked": len(self.attackers.get(arg_id, set())) > 0,
        }

    def summary(self) -> Dict[str, object]:
        grounded = self.grounded_extension()
        preferred = self.preferred_extensions()
        complete = self.complete_extensions()
        stable = self.stable_extensions()
        return {
            "grounded_extension": sorted(grounded),
            "ideal_extension": sorted(self.ideal_extension()),
            "complete_extensions": [sorted(s) for s in complete],
            "preferred_extensions": [sorted(s) for s in preferred],
            "stable_extensions": [sorted(s) for s in stable],
            "acceptable_credulous": sorted(self.acceptable_arguments("credulous")),
            "acceptable_skeptical": sorted(self.acceptable_arguments("skeptical")),
        }
