"""Optional Gemini File Search citation check."""

import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from sync import resolve_store


def main():
    load_dotenv()
    question = "How do I add a YouTube video?"
    with genai.Client(api_key=os.environ["API_KEY"]) as client:
        store = resolve_store(client, os.getenv("VECTOR_STORE_ID"))
        response = client.models.generate_content(
            model=os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"),
            contents=question,
            config={
                "system_instruction": Path(__file__).with_name("prompt.txt").read_text(encoding="utf-8"),
                "tools": [{"file_search": {"file_search_store_names": [store]}}],
            },
        )
    answer = response.text or ""
    print(question, answer, sep="\n\n")
    if "Article URL:" not in answer or "360051014713" not in answer:
        raise SystemExit("Missing the expected YouTube article citation")


if __name__ == "__main__":
    main()
