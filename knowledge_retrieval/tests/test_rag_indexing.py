import sys
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import scripts.index_rag_documents as indexing
from scripts.index_rag_documents import (
    index_document,
    load_manifest,
    manifest_metadata,
    match_manifest_documents,
)


FIXTURE_DIR = ROOT / "data_pipeline" / "raw" / "literature" / "rag_smoke_test_2026-09-11"
MANIFEST_PATH = FIXTURE_DIR / "manifest.json"
EXPECTED_FILES = [
    "01_TW_health_food_definition.txt",
    "02_TW_health_food_license_validity.txt",
    "03_PUBMED_31422671_omega3_triglycerides.txt",
    "04_PUBMED_10838651_calcium_levothyroxine.txt",
    "05_SYNTHETIC_product_label_ocr.txt",
]


def _fixture_paths():
    return [FIXTURE_DIR / name for name in EXPECTED_FILES]


def test_manifest_matches_all_five_txt_files_one_to_one():
    matched = match_manifest_documents(_fixture_paths(), load_manifest(MANIFEST_PATH))
    assert [path.name for path, _ in matched] == EXPECTED_FILES
    assert [record["file_name"] for _, record in matched] == EXPECTED_FILES


def test_readme_and_manifest_are_not_index_inputs():
    matched = match_manifest_documents(_fixture_paths(), load_manifest(MANIFEST_PATH))
    names = {path.name for path, _ in matched}
    assert "README_TEST.md" not in names
    assert "manifest.json" not in names


def test_manifest_provenance_mapping_is_complete():
    manifest = load_manifest(MANIFEST_PATH)
    matched = match_manifest_documents(_fixture_paths(), manifest)
    by_name = {path.name: record for path, record in matched}
    assert by_name[EXPECTED_FILES[0]]["source_url"].startswith("https://law.moj.gov.tw/")
    assert by_name[EXPECTED_FILES[2]]["source_identifier"].startswith("PMID:31422671")
    assert [record["is_synthetic"] for _, record in matched] == [False] * 4 + [True]
    assert [record["source_type"] for _, record in matched] == [
        "government_law", "government_law", "journal_summary",
        "journal_summary", "synthetic_product_label",
    ]
    assert [record["country_code"] for _, record in matched] == ["TW", "TW", "US", "US", "TW"]
    synthetic_metadata = manifest_metadata(manifest, matched[-1][1])
    assert synthetic_metadata["source_identifier"] == "SYNTHETIC_TEST_DATA"
    assert synthetic_metadata["is_synthetic"] is True


def test_missing_manifest_record_stops():
    manifest = load_manifest(MANIFEST_PATH)
    manifest["documents"] = manifest["documents"][:-1]
    with pytest.raises(ValueError, match="missing manifest records"):
        match_manifest_documents(_fixture_paths(), manifest)


def test_duplicate_manifest_file_name_stops():
    manifest = load_manifest(MANIFEST_PATH)
    manifest["documents"].append(dict(manifest["documents"][0]))
    with pytest.raises(ValueError, match="Duplicate manifest file_name"):
        match_manifest_documents(_fixture_paths(), manifest)


def test_extra_manifest_record_stops():
    manifest = load_manifest(MANIFEST_PATH)
    with pytest.raises(ValueError, match="extra manifest records"):
        match_manifest_documents(_fixture_paths()[:-1], manifest)


def test_dry_run_uses_manifest_without_external_clients(monkeypatch, capsys):
    def forbidden_client(*args, **kwargs):
        raise AssertionError("dry-run must not construct Supabase or OpenAI clients")

    monkeypatch.setattr(indexing, "PgVectorAdapter", forbidden_client)
    monkeypatch.setattr(indexing, "OpenAIEmbedder", forbidden_client)
    monkeypatch.setattr(sys, "argv", [
        "index_rag_documents.py", *map(str, _fixture_paths()),
        "--manifest", str(MANIFEST_PATH), "--review-status", "approved",
        "--visibility", "private", "--version", "1", "--dry-run",
    ])
    assert indexing.main() == 0
    output = json.loads(capsys.readouterr().out)
    assert len(output["documents"]) == 5
    first = output["documents"][0]["mapping"]
    assert first["external_id"] == "TW-LAW-HEALTH-FOOD-DEFINITION"
    assert first["source_uri"].startswith("https://law.moj.gov.tw/")
    assert first["metadata"]["source_identifier"]
    assert output["documents"][-1]["mapping"]["metadata"]["is_synthetic"] is True


@pytest.mark.parametrize("review_status", ["pending", "rejected"])
def test_pending_and_rejected_cannot_activate_before_writes(tmp_path, review_status):
    document = tmp_path / "evidence.txt"
    document.write_text("Evidence text.", encoding="utf-8")
    adapter = _SuccessfulVersionAdapter()
    with pytest.raises(ValueError, match="Only approved"):
        index_document(
            document, adapter=adapter, embed_batch=lambda _: pytest.fail("no embedding"),
            source_type="official", external_id="official:1",
            review_status=review_status, activate=True,
        )
    assert adapter.document_payload is None


class _ExistingDocumentAdapter:
    embedding_model = "text-embedding-3-small"

    def __init__(self):
        self.upsert_called = False

    def find_document_by_hash(self, **kwargs):
        return {"id": "existing-document"}

    def upsert_document_metadata(self, **kwargs):
        self.upsert_called = True
        raise AssertionError("unchanged content must not be upserted")


def test_same_content_hash_does_not_recompute_embedding(tmp_path):
    document = tmp_path / "evidence.txt"
    document.write_text("Stable approved evidence text.", encoding="utf-8")
    adapter = _ExistingDocumentAdapter()
    embed_calls = []

    result = index_document(
        document,
        adapter=adapter,
        embed_batch=lambda texts: embed_calls.append(texts),
        source_type="official",
        external_id="official:stable",
    )

    assert result["status"] == "unchanged"
    assert embed_calls == []
    assert adapter.upsert_called is False


class _FailingVersionAdapter:
    embedding_model = "text-embedding-3-small"

    def __init__(self):
        self.deactivated = []
        self.activated = []

    def find_document_by_hash(self, **kwargs):
        return None

    def upsert_document_metadata(self, **kwargs):
        assert kwargs["is_active"] is False
        return {"id": "new-inactive-document"}

    def upsert_chunks(self, document_id, chunks):
        raise RuntimeError("chunk write failed")

    def activate_document_version(self, document_id):
        self.activated.append(document_id)

    def delete_or_deactivate_document_chunks(self, document_id):
        self.deactivated.append(document_id)


def test_failed_document_version_never_becomes_active(tmp_path):
    document = tmp_path / "evidence.txt"
    document.write_text("New evidence text.", encoding="utf-8")
    adapter = _FailingVersionAdapter()

    try:
        index_document(
            document,
            adapter=adapter,
            embed_batch=lambda texts: [[0.0] * 1536 for _ in texts],
            source_type="literature",
            external_id="paper:1",
        )
    except RuntimeError as exc:
        assert "chunk write failed" in str(exc)
    else:
        raise AssertionError("expected indexing failure")

    assert adapter.activated == []
    assert adapter.deactivated == ["new-inactive-document"]


class _SuccessfulVersionAdapter:
    embedding_model = "text-embedding-3-small"

    def __init__(self):
        self.document_payload = None
        self.chunk_payloads = []
        self.activated = []

    def find_document_by_hash(self, **kwargs):
        return None

    def upsert_document_metadata(self, **kwargs):
        self.document_payload = kwargs
        return {"id": "approved-document"}

    def upsert_chunks(self, document_id, chunks):
        self.chunk_payloads.extend(chunks)

    def activate_document_version(self, document_id):
        self.activated.append(document_id)

    def delete_or_deactivate_document_chunks(self, document_id):
        raise AssertionError("successful indexing must not be deactivated")


def test_chunks_are_active_before_approved_document_activation(tmp_path):
    document = tmp_path / "approved-evidence.txt"
    document.write_text("Approved evidence text.", encoding="utf-8")
    adapter = _SuccessfulVersionAdapter()

    result = index_document(
        document,
        adapter=adapter,
        embed_batch=lambda texts: [[0.0] * 1536 for _ in texts],
        source_type="official",
        external_id="official:approved",
        version="2",
        review_status="approved",
        activate=True,
    )

    assert result["status"] == "indexed"
    assert adapter.document_payload["is_active"] is False
    assert adapter.document_payload["version"] == "2"
    assert adapter.chunk_payloads
    assert all(chunk["is_active"] is True for chunk in adapter.chunk_payloads)
    assert adapter.activated == ["approved-document"]
    assert result["is_active"] is True


def test_pending_document_is_indexed_without_activation(tmp_path):
    document = tmp_path / "pending-evidence.txt"
    document.write_text("Pending evidence text.", encoding="utf-8")
    adapter = _SuccessfulVersionAdapter()

    result = index_document(
        document,
        adapter=adapter,
        embed_batch=lambda texts: [[0.0] * 1536 for _ in texts],
        source_type="literature",
        external_id="literature:pending",
        review_status="pending",
    )

    assert result["status"] == "indexed"
    assert result["review_status"] == "pending"
    assert result["is_active"] is False
    assert adapter.document_payload["is_active"] is False
    assert adapter.chunk_payloads
    assert all(chunk["is_active"] is True for chunk in adapter.chunk_payloads)
    assert adapter.activated == []


def test_manifest_fields_are_written_to_document_payload(tmp_path):
    document = tmp_path / "synthetic.txt"
    document.write_text("Synthetic reviewed label.", encoding="utf-8")
    adapter = _SuccessfulVersionAdapter()
    metadata = {
        "file_name": "synthetic.txt",
        "source_identifier": "SYNTHETIC_TEST_DATA",
        "is_synthetic": True,
    }
    result = index_document(
        document,
        adapter=adapter,
        embed_batch=lambda texts: [[0.0] * 1536 for _ in texts],
        source_type="synthetic_product_label",
        external_id="SYNTHETIC-LABEL-1",
        country_code="TW",
        source_uri=None,
        retrieved_at="2026-09-11",
        metadata=metadata,
        review_status="approved",
        visibility="private",
        version="1",
        activate=True,
    )
    payload = adapter.document_payload
    assert payload["external_id"] == "SYNTHETIC-LABEL-1"
    assert payload["source_uri"] is None
    assert payload["source_type"] == "synthetic_product_label"
    assert payload["country_code"] == "TW"
    assert payload["retrieved_at"] == "2026-09-11"
    assert payload["metadata"] == metadata
    assert payload["visibility"] == "private"
    assert result["is_active"] is True
