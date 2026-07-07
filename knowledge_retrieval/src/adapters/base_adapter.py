from __future__ import annotations

from typing import Protocol


class KnowledgeAdapter(Protocol):
    def find_interactions(
        self,
        subjects: list[str],
        objects: list[str] | None = None,
        predicates: list[str] | None = None,
        max_results: int = 20,
        debug: bool = False,
    ) -> list[dict]:
        ...
