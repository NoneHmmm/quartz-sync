import argparse
import json
import logging
import os

from dotenv import load_dotenv
from openai import OpenAI

from articles import scrape
from sync import chunks, inventory, resolve_store, synchronize


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Fetch and convert only")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv()
    if args.dry_run:
        docs = scrape({})
        count = sum(1 for doc in docs.values() for _ in chunks(doc))
        print(json.dumps({"articles": len(docs), "planned_chunks": count}))
        return 0
    if not os.getenv("API_KEY"):
        parser.error("Set API_KEY in .env or use --dry-run")
    with OpenAI(api_key=os.environ["API_KEY"], timeout=60) as client:
        store_id = resolve_store(client, os.getenv("VECTOR_STORE_ID"))
        logging.info("vector_store_id=%s", store_id)
        records = inventory(client, store_id)
        docs = scrape(records)
        for missing in records.keys() - docs.keys():
            logging.warning("Article missing at source, preserving article_id=%s", missing)
        stats = synchronize(client, store_id, docs, records)
        print(json.dumps(stats))
        return int(stats["failed"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
