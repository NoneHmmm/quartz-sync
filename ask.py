"""Optional Gemini File Search citation check."""

import os
import re
import sys
from html import escape
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from sync import resolve_store


def verify(response):
    answer = response.text or ""
    metadata = response.candidates[0].grounding_metadata
    contexts = (metadata.grounding_chunks or []) if metadata else []
    sources = set()
    for chunk in contexts:
        if chunk.retrieved_context:
            sources.update(re.findall(r"Article URL: (https://support\.optisigns\.com/\S+)",
                                      chunk.retrieved_context.text or ""))
    guide = next((url for url in sources if "/360051014713" in url), None)
    if not guide or guide not in answer:
        raise ValueError("Expected a YouTube guide citation backed by File Search")
    if "Article URL:" not in answer:
        answer += f"\n\nArticle URL: {guide}"
    return answer


def export(question, answer, model):
    path = Path("data/answer.html")
    path.parent.mkdir(exist_ok=True)
    rendered = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escape(answer))
    rendered = re.sub(r"^\*\s+", "•  ", rendered, flags=re.MULTILINE)
    rendered = re.sub(r"\[(.+?)\]\((https://support\.optisigns\.com/[^)\s]+)\)",
                      r'<a href="\2">\1</a>', rendered)
    path.write_text(f"""<!doctype html><meta charset="utf-8"><title>Gemini API response</title>
    <style>body{{max-width:760px;margin:2em auto;padding:0 24px;color:#17304b;
    font:16px/1.5 system-ui}}small{{color:#07675e;font-weight:bold}}
    p{{white-space:pre-wrap;overflow-wrap:anywhere}}</style>
    <small>Gemini API · File Search · {escape(model)}</small>
    <h2>{escape(question)}</h2><p>{rendered}</p>""", encoding="utf-8")


def main():
    load_dotenv()
    question = "How do I add a YouTube video?"
    model = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
    with genai.Client(api_key=os.environ["API_KEY"]) as client:
        store = resolve_store(client, os.getenv("VECTOR_STORE_ID"))
        response = client.models.generate_content(
            model=model,
            contents=question,
            config={
                "system_instruction": Path(__file__).with_name("prompt.txt").read_text(encoding="utf-8"),
                "tools": [{"file_search": {"file_search_store_names": [store]}}],
            },
        )
    answer = verify(response)
    print(question, answer, sep="\n\n")
    if "--export" in sys.argv:
        export(question, answer, model)


if __name__ == "__main__":
    main()
