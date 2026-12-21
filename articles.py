"""Download public English articles, preserving Zendesk's relative links."""

from pathlib import Path

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE = "https://support.optisigns.com/api/v2/help_center/en-us/articles.json"
YOUTUBE = "360051014713"
OUTPUT = Path("data/articles")


def fetch(session, tracked, minimum=30):
    # Keep tracking older articles even after they leave the newest page.
    wanted = set(tracked) | {YOUTUBE}
    selected = {}
    url = f"{BASE}?per_page=100&sort_by=created_at&sort_order=desc"
    while url:
        response = session.get(url, timeout=45)
        response.raise_for_status()
        page = response.json()
        for article in page["articles"]:
            key = str(article["id"])
            if article.get("draft") or not (article.get("body") or "").strip():
                continue
            if len(selected) < minimum or key in wanted:
                selected[key] = article
        if len(selected) >= minimum and wanted.issubset(selected):
            break
        url = page.get("next_page")
    if len(selected) < minimum or YOUTUBE not in selected:
        raise ValueError("Incomplete source: missing YouTube guide or too few articles")
    return selected


def convert(article):
    soup = BeautifulSoup(article["body"], "html.parser")
    for tag in soup.select("script, style, nav, footer, .advertisement, [role=navigation]"):
        tag.decompose()
    for frame in soup.find_all("iframe", src=True):
        link = soup.new_tag("a", href=frame["src"])
        link.string = frame.get("title") or "Embedded video"
        frame.replace_with(link)
    body = markdownify(str(soup), heading_style="ATX", bullets="-").strip()
    if not body:
        raise ValueError(f"Empty article: {article['id']}")
    return f"# {article['title']}\n\nArticle URL: {article['html_url']}\n\n{body}\n"


def scrape(tracked):
    retry = Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=retry))
        articles = fetch(session, tracked)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    documents = {}
    for key, article in articles.items():
        documents[key] = convert(article)
        (OUTPUT / f"{key}.md").write_text(documents[key], encoding="utf-8", newline="\n")
    return documents
