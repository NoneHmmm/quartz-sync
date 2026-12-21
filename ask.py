"""Optional API smoke test using the same instructions and store as Playground."""

import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from sync import resolve_store


def main():
    load_dotenv()
    question = "How do I add a YouTube video?"
    with OpenAI(api_key=os.environ["API_KEY"]) as client:
        store = resolve_store(client, os.getenv("VECTOR_STORE_ID"))
        response = client.responses.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
            instructions=Path(__file__).with_name("prompt.txt").read_text(encoding="utf-8"),
            input=question,
            tools=[{"type": "file_search", "vector_store_ids": [store]}],
            tool_choice="required",
            store=False,
        )
    print(question, response.output_text, sep="\n\n")
    if "Article URL:" not in response.output_text or "360051014713" not in response.output_text:
        raise SystemExit("Missing the expected YouTube article citation")


if __name__ == "__main__":
    main()
