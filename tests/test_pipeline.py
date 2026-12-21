from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from google.genai import types

from articles import YOUTUBE, convert, fetch
from ask import verify
from sync import chunks, inventory, resolve_store, synchronize


def test_markdown():
    body = """<nav>skip me</nav><h2>Example</h2><a href="../path">Link</a>
    <pre><code>if x:
    run()</code></pre><script>skip me</script>"""
    doc = convert(dict(title="Test", html_url="https://example.org", body=body))
    assert "Article URL: https://example.org" in doc
    assert "## Example" in doc and "[Link](../path)" in doc
    assert "```\nif x:\n    run()\n```" in doc
    assert "skip me" not in doc


def test_fetch_includes_tracked_and_youtube_across_pages():
    session = Mock()
    response = session.get.return_value
    response.json.side_effect = [
        {"articles": [{"id": 9, "body": "draft", "draft": True},
                      {"id": 1, "body": "new"}], "next_page": "page2"},
        {"articles": [{"id": 2, "body": "old"}, {"id": int(YOUTUBE), "body": "yt"}]},
    ]
    assert set(fetch(session, ["2"], 1)) == {"1", "2", YOUTUBE}
    assert response.raise_for_status.call_count == 2


HEADER = "# Guide\n\nArticle URL: https://example.org\n\n"


def test_chunks_preserve_unicode_and_citations():
    body = "Tiếng Việt\n\n" * 500 + "🚀" * 2000
    parts = list(chunks(HEADER + body))
    assert all(p.startswith(HEADER.encode()) and len(p) <= 3800 for p in parts)
    assert "".join(p.decode().removeprefix(HEADER) for p in parts) == body


@pytest.fixture
def client():
    api = Mock()
    files = api.file_search_stores.documents
    entries = {}

    def index(*, file, config, **kwargs):
        cfg = types.UploadToFileSearchStoreConfig(**config)
        assert len(file.read().split()) <= cfg.chunking_config.white_space_config.max_tokens_per_chunk
        file_id = str(api.file_search_stores.upload_to_file_search_store.call_count)
        entry = types.Document(name=file_id, state="STATE_ACTIVE", custom_metadata=cfg.custom_metadata)
        entries[file_id] = entry
        return SimpleNamespace(done=True, error=None, response=entry)

    api.file_search_stores.upload_to_file_search_store.side_effect = index
    files.list.side_effect = lambda **kw: list(entries.values())
    files.delete.side_effect = lambda name, **kw: entries.pop(name)
    return api


def run(client, body):
    return synchronize(client, "vs", {"1": HEADER + body}, inventory(client, "vs"))


def test_delta_and_retiring_old_parts(client):
    assert run(client, "A" * 5000)["added"] == 1
    assert run(client, "A" * 5000)["skipped"] == 1
    assert client.file_search_stores.upload_to_file_search_store.call_count == 2
    result = run(client, "A" * 4999 + "B")
    assert result["updated"] == result["chunks_indexed"] == 1
    assert run(client, "short")["updated"] == 1
    assert len(inventory(client, "vs")["1"]) == 1


def test_failed_update_keeps_old_version(client):
    run(client, "original")
    client.file_search_stores.upload_to_file_search_store.side_effect = RuntimeError("failed")
    assert run(client, "changed")["failed"] == 1
    client.file_search_stores.documents.delete.assert_not_called()
    assert run(client, "original")["skipped"] == 1


def test_reuse_existing_store(client):
    client.file_search_stores.list.return_value = [SimpleNamespace(display_name="quartz-sync", name="vs")]
    assert resolve_store(client, None) == "vs"
    client.file_search_stores.create.assert_not_called()


def test_gemini_word_limit(client):
    assert run(client, "a " * 1300)["chunks_indexed"] == 3


def test_require_retrieved_source():
    url = f"https://support.optisigns.com/hc/en-us/articles/{YOUTUBE}"
    metadata = SimpleNamespace(grounding_chunks=[])
    response = SimpleNamespace(text=f"See {url}", candidates=[SimpleNamespace(grounding_metadata=metadata)])
    with pytest.raises(ValueError):
        verify(response)
    metadata.grounding_chunks.append(SimpleNamespace(
        retrieved_context=SimpleNamespace(text=f"Article URL: {url}")))
    assert verify(response).endswith(f"Article URL: {url}")
