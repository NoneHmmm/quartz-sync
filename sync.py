"""Use a dedicated vector store as both search index and persistent sync state."""

import hashlib
import logging
from collections import defaultdict

STORE = "quartz-sync"
STRATEGY = {
    "type": "static",
    "static": {"max_chunk_size_tokens": 4096, "chunk_overlap_tokens": 0},
}


def chunks(document):
    """Repeat title and citation. Keep each upload below one server chunk."""
    title, source, body = document.split("\n\n", 2)
    header = f"{title}\n\n{source}\n\n".encode()
    budget = 3800 - len(header)
    if budget < 256:
        raise ValueError("Article header is too long")
    rest = body.encode()
    while rest:
        end = min(len(rest), budget)
        if end < len(rest):
            for sep in (b"\n\n", b"\n", b" "):
                pos = rest.rfind(sep, budget // 2, end)
                if pos >= 0:
                    end = pos + len(sep)
                    break
            while rest[end] & 0xC0 == 0x80:
                end -= 1
        yield header + rest[:end]
        rest = rest[end:]


def resolve_store(client, store_id):
    if store_id:
        return store_id
    matches = [s.id for s in client.vector_stores.list() if s.name == STORE]
    if len(matches) > 1:
        raise ValueError("Multiple quartz-sync stores; set VECTOR_STORE_ID")
    return matches[0] if matches else client.vector_stores.create(name=STORE).id


def inventory(client, store_id):
    records = defaultdict(list)
    for file in client.vector_stores.files.list(vector_store_id=store_id):
        attrs = file.attributes or {}
        if attrs.get("owner") == STORE:
            records[attrs["article_id"]].append(file)
    return records


def upload(client, store_id, key, part, content, digest):
    uploaded = client.files.create(
        file=(f"{key}-{part}.md", content, "text/markdown"), purpose="assistants"
    )
    try:
        indexed = client.vector_stores.files.create_and_poll(
            uploaded.id, vector_store_id=store_id, chunking_strategy=STRATEGY,
            attributes={"owner": STORE, "article_id": key, "digest": digest, "part": str(part)},
        )
        if indexed.status != "completed":
            raise RuntimeError(f"Indexing {uploaded.id}: {indexed.status}")
    except Exception:
        # Only remove the new file created by this attempt.
        client.files.delete(uploaded.id)
        raise


def sync_article(client, store_id, key, document, previous, stats):
    unused = {file.id: file for file in previous}
    changed = False
    for part, content in enumerate(chunks(document)):
        digest = hashlib.sha256(content).hexdigest()
        match = next((f for f in unused.values() if f.status == "completed"
                      and f.attributes["part"] == str(part)
                      and f.attributes["digest"] == digest), None)
        if match:
            del unused[match.id]
            continue
        upload(client, store_id, key, part, content, digest)
        stats["files_indexed"] += 1
        stats["chunks_indexed"] += 1
        changed = True
    # All replacement parts are searchable before retiring old associations.
    for file_id in unused:
        client.vector_stores.files.delete(file_id, vector_store_id=store_id)
    if not previous:
        return "added"
    return "updated" if changed or unused else "skipped"


def synchronize(client, store_id, documents, records):
    stats = dict(added=0, updated=0, skipped=0, failed=0, files_indexed=0, chunks_indexed=0)
    for key, document in documents.items():
        try:
            action = sync_article(client, store_id, key, document, records.get(key, []), stats)
            stats[action] += 1
            logging.info("%s article_id=%s", action, key)
        except Exception:
            logging.exception("Failed article_id=%s", key)
            stats["failed"] += 1
    return stats
