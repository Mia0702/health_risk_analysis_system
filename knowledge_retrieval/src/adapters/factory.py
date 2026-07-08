from __future__ import annotations

from .local_csv_adapter import LocalCsvAdapter
from .neo4j_adapter import Neo4jAdapter


def create_knowledge_adapter(adapter_name: str):
    if adapter_name == "local_csv":
        return LocalCsvAdapter()
    if adapter_name == "neo4j":
        return Neo4jAdapter()
    raise ValueError(f"Unsupported knowledge adapter: {adapter_name}")
