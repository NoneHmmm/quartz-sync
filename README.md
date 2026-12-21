# Quartz Sync

Daily English Help Center ingestion for a document-grounded support bot.

### Run (Python 3.12)

```sh
python -m pip install -r requirements.txt pytest
python -m pytest -q
python main.py --dry-run
```

Copy `.env.sample` to `.env` and set `API_KEY` to a Gemini API key.
`python main.py` finds or creates the dedicated `quartz-sync` Gemini File Search store;
optionally pin its logged resource name with `VECTOR_STORE_ID`. Run again to verify skips.
Use `python ask.py` to check the sample citation with Gemini. Live operations may incur charges.

```sh
docker build -t quartz-sync .
docker run --rm --env-file .env quartz-sync
```

### How it works

- Fetch the latest 30 public English Zendesk articles, the YouTube guide and previously indexed articles. Save UTF-8 Markdown in `data/articles/`. Missing source articles are retained and logged.
- Split on paragraph, line or word boundaries, falling back to UTF-8 boundaries. Each part repeats the title and `Article URL:` for independent retrieval. Cap at 3,800 bytes and 512 whitespace-delimited words to fit one Gemini chunk with no overlap. `chunks_indexed` counts completed one-part uploads, not a separate provider metric.
- Compare SHA-256 by article ID and part number using persistent file attributes. Upload changed parts, then detach stale versions after successful indexing. Failures return a nonzero exit code.

### Deployment and verification

[Actions logs](https://github.com/NoneHmmm/quartz-sync/actions/workflows/daily-sync.yml) · Set `API_KEY` and optional `VECTOR_STORE_ID` in Actions secrets. Scheduled at 00:17 UTC daily or run manually. Pushes run tests and a Docker dry run only.

**How do I add a YouTube video?** [Screenshot of Gemini API output](docs/chatbot.png) · [System prompt](prompt.txt) · [Source guide](https://support.optisigns.com/hc/en-us/articles/360051014713)

`python ask.py --export` checks the answer against File Search grounding metadata and renders it in `data/answer.html`. It adds the `Article URL:` label if omitted. The screenshot shows this local API export; verification in the AI Studio UI is pending.
