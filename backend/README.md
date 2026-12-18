# Running Afterflash locally

The existing frontend is independent. Run these commands from the project root on Linux. For a fresh checkout use Python 3.14 and install the pinned packages first.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Start the server in a terminal.

```bash
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open [Swagger UI](http://127.0.0.1:8000/docs) or use [the API guide](../API.md). The API accepts local Vite requests from port 5173. Run only one server process for a given data directory. Queue ownership is in memory. Running multiple workers or starting a second server against the same directory can mark each other's jobs interrupted. There is no user authentication or tenant isolation. Keep this development service on loopback.

## Configuration

- By default SQLite, originals, previews, Claude cache and downloads live under the ignored `.afterflash/` in the project root. Set `AFTERFLASH_DATA` to an absolute private directory to relocate storage. Keep it outside any static web root and never commit it. The API does not serve original file bytes.
- AI is optional. Set `ANTHROPIC_API_KEY` in the **server environment** and optionally set `ANTHROPIC_MODEL`. The client must send allow_ai=true for each such request. The default model is claude-haiku-5-5 via the [Messages API](https://platform.claude.com/docs/en/api/messages/create), using [strict tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/strict-tool-use). The app does not load .env files automatically. Keep keys out of browser configuration. See API.md for what is transmitted. Cached outputs live with the project. Network errors, missing credentials or invalid tool results leave local analysis available.
- Video uses [the aftermovie engine](aftermovie/README.md) and needs FFmpeg and FFprobe with libx264, on PATH or set through AFTERMOVIE_FFMPEG and AFTERMOVIE_FFPROBE. Verified with FFmpeg 9.1. Photo and ZIP jobs do not require these programs.
- No external job server is needed. Jobs and completed results persist across restarts. Interrupted jobs are marked failed on startup. Retry by creating a new job. Projects and completed exports remain on disk until project deletion. Allow enough space for full-resolution ZIPs.

## Verification

```bash
.venv/bin/python -m pytest -q backend
```

Tests create temporary projects, use mocked Claude requests and exercise the real video toolchain when available. They do not require a key. The demo workflow starts with a project, repeated multipart files and POST /analyze with auto_export set to true. Use the job's download_url after it succeeds.
