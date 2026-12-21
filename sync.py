"""Use a dedicated vector store as both search index and persistent sync state."""

import hashlib
import io
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from itertools import islice

STORE = "quartz-sync"


@dataclass
class Record:
    id: str
    attributes: dict
    active: bool


def chunks(document):
    """Repeat title and citation. Keep each upload below one server chunk."""
    title, source, body = document.split("\n\n", 2)
    header = f"{title}\n\n{source}\n\n".encode()
    budget = 3800 - len(header)
    words = 512 - len(header.split())
    if budget < 256 or words < 1:
        raise ValueError("Article header is too long")
    rest = body.encode()
    while rest:
        end = min(len(rest), budget)
        # Gemini's white-space splitter permits at most 512 words per part.
        boundary = next(islice(re.finditer(rb"\S+", rest[:end]), words, None), None)
        if boundary:
            end = boundary.start()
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
    stores = client.file_search_stores
    matches = [s.name for s in stores.list() if s.display_name == STORE]
    if len(matches) > 1:
        raise ValueError("Multiple quartz-sync stores; set VECTOR_STORE_ID")
    return matches[0] if matches else stores.create(config={"display_name": STORE}).name


def inventory(client, store_id):
    records = defaultdict(list)
    for file in client.file_search_stores.documents.list(parent=store_id):
        attrs = {m.key: m.string_value for m in file.custom_metadata or []}
        if attrs.get("owner") == STORE:
            record = Record(file.name, attrs, file.state == "STATE_ACTIVE")
            records[attrs["article_id"]].append(record)
    return records


def upload(client, store_id, key, part, content, digest):
    attrs = {"owner": STORE, "article_id": key, "digest": digest, "part": str(part)}
    operation = client.file_search_stores.upload_to_file_search_store(
        file_search_store_name=store_id,
        file=io.BytesIO(content),
        config={
            "display_name": f"{key}-{part}.md",
            "mime_type": "text/markdown",
            "custom_metadata": [{"key": k, "string_value": v} for k, v in attrs.items()],
            "chunking_config": {"white_space_config": {
                "max_tokens_per_chunk": 512, "max_overlap_tokens": 0,
            }},
        },
    )
    deadline = time.monotonic() + 180
    while not operation.done:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Indexing {key}-{part}")
        time.sleep(2)
        operation = client.operations.get(operation)
    if operation.error or not operation.response:
        raise RuntimeError(f"Gemini indexing failed for {key}-{part}: {operation.error}")


def sync_article(client, store_id, key, document, previous, stats):
    unused = {file.id: file for file in previous}
    changed = False
    for part, content in enumerate(chunks(document)):
        digest = hashlib.sha256(content).hexdigest()
        match = next((f for f in unused.values() if f.active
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
        client.file_search_stores.documents.delete(name=file_id, config={"force": True})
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
