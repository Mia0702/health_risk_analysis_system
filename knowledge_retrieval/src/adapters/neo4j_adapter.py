from __future__ import annotations


class Neo4jAdapter:
    def __init__(self, *args, **kwargs) -> None:
        self.available = False

    def find_interactions(
        self,
        subjects: list[str],
        objects: list[str] | None = None,
        predicates: list[str] | None = None,
        max_results: int = 20,
        debug: bool = False,
    ) -> list[dict]:
        raise NotImplementedError(
            "Neo4j adapter is reserved for the next phase."
        )
