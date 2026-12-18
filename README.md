# Squid

**Event photography studio for Codex Build Linz 2026**

Squid turns a folder of event photos into a set of edited JPEGs and a short recap film. It groups duplicates and bursts, recommends the strongest frames, and lets you review every edit before export.

[Studio setup](frontend/README.md) · [AI configuration](backend/README.md) · [API guide](API.md) · [OpenAPI JSON](openapi.json)

## Run Squid locally

Use Python 3.14 and Node.js 24 on Linux. For video export, install FFmpeg and FFprobe. Start the API in one terminal.

```bash
git clone https://github.com/holyarii/hackathonproj.git
cd hackathonproj
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, start the web app from the repository root.

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open the [local presentation](http://127.0.0.1:5173/present/), explore the [workflow](http://127.0.0.1:5173/present/workflow) and [FAQ](http://127.0.0.1:5173/present/faq), or [launch Squid](http://127.0.0.1:5173/).

1. **Cull.** Import JPEG, PNG, WebP or supported camera RAW files. Review the recommended shots and keep or reject individual frames.
2. **Edit.** Compare changes at full resolution, adjust color and framing, or ask the optional AI assistant to propose an edit. Originals stay intact.
3. **Deliver.** Download a ZIP of full-resolution JPEGs or export a 15, 30 or 60-second MP4 with optional titles and music.

Local culling, manual editing and export work without an API key. AI requests require consent. Keep provider keys in the server’s private `.env` file.

## Photography API

Open [the interactive API](http://127.0.0.1:8000/docs) to try the workflow without a frontend. Check [health and capabilities](http://127.0.0.1:8000/api/health) to see whether optional AI and video features are configured.

Keep the server on loopback. This is a single-user service without authentication. Run one Uvicorn process per data directory.

### Create your first photo story

In the interactive API, expand each operation, choose **Try it out**, fill in the fields and click **Execute**.

| Step | Operation | What to provide |
| --- | --- | --- |
| 1. Create a project | `POST /api/projects` | Send `{"name":"Opening night"}`. Copy the returned `id` into `pid` in the next requests. |
| 2. Add photos | `POST /api/projects/{pid}/photos` | Choose camera RAW, JPEG, PNG or WebP files in the `files` field. |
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

Upload up to 50 photos per request and 500 per project. JPEG, PNG and WebP files are limited to 25 MiB and 40 megapixels each. Supported RAW files can be up to 128 MiB and 64 megapixels. Keep the whole multipart request under 256 MiB.

### Review before export

For hands-on review, use `"mode": "assisted"` and `"auto_export": false`. Read `GET /api/projects/{pid}/photos` for selections, reasons, quality scores, active recipes and suggested edits.

- **Selection** — PATCH a photo’s `/selection` with `{"selected":true}` to keep it, `false` to reject it or `null` to clear the override.
- **Editing** — PATCH its `/recipe` with `{"accept":true}` to apply the suggestion or `{"reset":true}` to clear a manual edit. Available styles are natural, cinematic, vibrant, editorial and monochrome.
- **Delivery** — POST `{"format":"zip"}` to `/api/projects/{pid}/exports`. Poll the new job and download its result. Exports follow capture time, with upload order for ties and undated photos placed last. JPEGs are rendered from originals with metadata removed.

### Frontend integration

Read the [studio guide](frontend/README.md) for browser tests and the VITE_API_ORIGIN setting. The API accepts local Vite requests from `http://localhost:5173` and `http://127.0.0.1:5173`. Use `http://127.0.0.1:8000/api` as the API base. The returned `download_url` already includes `/api`.

- [API.md](API.md) includes multipart uploads, a JavaScript polling example, error responses and job states.
- [openapi.json](openapi.json) is the checked-in OpenAPI 3.1 contract. The running server also exposes [its current schema](http://127.0.0.1:8000/openapi.json).

## Storage and optional features

SQLite, original photographs, thumbnails, cached results and downloads live in the ignored `.afterflash/` directory. Set `SQUID_DATA` (legacy `AFTERFLASH_DATA` also works) to a private absolute path to change it. Deleting a project removes its server copies and exports.

Camera RAW import uses rawpy and LibRaw for supported DNG, CR2, CR3, NEF, ARW, RAF, ORF, RW2 and other camera files. Squid retains the original and develops it once with camera white balance to a lossless 8-bit sRGB PNG for editing. This is a rendered workflow without sensor-level exposure recovery. Allow extra disk space. Support depends on the camera and compression. RAW limits are 128 MiB and 64 MP.

Copy [.env.example](.env.example) to .env at the repository root and restart the API after changing provider values. The [server guide](backend/README.md) covers Anthropic and OpenAI-compatible vision providers and a single-image connection test. Consent is per request. Local analysis, manual adjustments and exports work without a key.

The integrated [aftermovie engine](backend/aftermovie/README.md) needs FFmpeg and FFprobe. Choose cinematic, energetic, minimal or documentary pacing, a duration of 15, 30 or 60 seconds and a landscape, vertical or square frame. FFprobe verifies the result before publication.

## Tests

Run from the repository root with the virtual environment installed.

```bash
.venv/bin/python -m pytest -q backend/tests backend/aftermovie/tests
```

Tests use temporary projects and mock paid API calls. See [the backend guide](backend/README.md) for runtime details and [the internal interfaces](backend/INTERFACES.md) for processing contracts.
