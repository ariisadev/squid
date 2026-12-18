# Afterflash

Afterflash turns a folder of event photos into a curated, edited set of full-resolution JPEGs. It groups duplicates and bursts, balances image quality with visual variety and timing, then applies reversible edits. The photography workflow runs locally without an API key.

[API guide and examples](API.md) · [OpenAPI JSON](openapi.json) · [Backend configuration](backend/README.md)

## Run locally

The backend was tested on Linux with Python 3.14. Run these commands in Bash.

```bash
git clone https://github.com/holyarii/hackathonproj.git
cd hackathonproj
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open [the interactive API](http://127.0.0.1:8000/docs) to try the workflow without a frontend. Check [health and capabilities](http://127.0.0.1:8000/api/health) to see whether optional Claude and video features are configured.

Keep the server on loopback. This is a single-user service without authentication. Run one Uvicorn process per data directory.

## Create your first photo story

In the interactive API, expand each operation, choose **Try it out**, fill in the fields and click **Execute**.

| Step | Operation | What to provide |
| --- | --- | --- |
| 1. Create a project | `POST /api/projects` | Send `{"name":"Opening night"}`. Copy the returned `id` into `pid` in the next requests. |
| 2. Add photos | `POST /api/projects/{pid}/photos` | Choose JPEG, PNG or WebP files in the `files` field. |
| 3. Curate and edit | `POST /api/projects/{pid}/analyze` | Use the JSON below. Copy the returned job `id`. |
| 4. Check progress | `GET /api/jobs/{jid}` | Use the job ID as `jid`. Repeat until the status is `succeeded`, `failed` or `cancelled`. |
| 5. Download | `GET /api/jobs/{jid}/download` | When `download_url` is present, open that path on the backend server to save the ZIP. |

```json
{
  "mode": "autonomous",
  "style": "natural",
  "preferences": "Prioritize candid reactions and group photos",
  "allow_ai": false,
  "auto_export": true
}
```

Upload up to 50 photos per request and 500 per project. Each photo must be at most 25 MiB and 40 megapixels. Keep the whole multipart request under 256 MiB.

## Review before export

For hands-on review, use `"mode": "assisted"` and `"auto_export": false`. Read `GET /api/projects/{pid}/photos` for selections, reasons, quality scores, active recipes and suggested edits.

- **Selection** — PATCH a photo’s `/selection` with `{"selected":true}` to keep it, `false` to reject it or `null` to clear the override.
- **Editing** — PATCH its `/recipe` with `{"accept":true}` to apply the suggestion or `{"reset":true}` to clear a manual edit. Available styles are natural, cinematic, vibrant, editorial and monochrome.
- **Delivery** — POST `{"format":"zip"}` to `/api/projects/{pid}/exports`. Poll the new job and download its result. Exports follow capture time, with upload order for ties and undated photos placed last. JPEGs are rendered from originals with metadata removed.

## Frontend integration

The frontend is developed separately. The API accepts local Vite requests from `http://localhost:5173` and `http://127.0.0.1:5173`. Use `http://127.0.0.1:8000/api` as the API base. The returned `download_url` already includes `/api`.

- [API.md](API.md) includes multipart uploads, a JavaScript polling example, error responses and job states.
- [openapi.json](openapi.json) is the checked-in OpenAPI 3.1 contract. The running server also exposes [its current schema](http://127.0.0.1:8000/openapi.json).

## Storage and optional features

SQLite, original photographs, thumbnails, cached results and downloads live in the ignored `.afterflash/` directory. Set `AFTERFLASH_DATA` to a private absolute path to change it. Deleting a project removes its server copies and exports.

Claude is opt-in. Configure `ANTHROPIC_API_KEY` only on the server. An analysis request with `allow_ai` enabled can send up to 12 thumbnail images and selection preferences to Anthropic. Local analysis remains available if Claude fails.

The optional MP4 export requires FFmpeg and FFprobe with libx264. It is rendered by [the aftermovie engine](backend/aftermovie/README.md), which also works on its own from the command line. Photo curation and ZIP downloads work independently.

## Tests

Run from the repository root with the virtual environment installed.

```bash
.venv/bin/python -m pytest -q backend
```

Tests use temporary projects and mock paid API calls. See [the backend guide](backend/README.md) for runtime details and [the internal interfaces](backend/INTERFACES.md) for processing contracts.
