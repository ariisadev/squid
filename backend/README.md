# Running SQUID locally

Start this API separately from the studio. Run these commands from the project root on Linux. For a fresh checkout use Python 3.14 and install the pinned packages first.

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

- By default SQLite, originals, previews, provider cache and downloads live under the ignored `.afterflash/` in the project root. Set `SQUID_DATA` (or legacy `AFTERFLASH_DATA`) to an absolute private directory to relocate storage. Keep it outside any static web root and never commit it. The API does not serve original file bytes.
- The movie worker uses POSIX process groups for cancellation and FFmpeg and FFprobe on PATH. The health check tests encoding and AAC support. JPEG and ZIP operations work independently.
- No external job server is needed. Jobs and completed results persist across restarts. Interrupted jobs are marked failed on startup. Retry by creating a new job. Projects and completed exports remain on disk until project deletion. Allow enough space for full-resolution ZIPs.

## Server-only vision configuration

Set environment variables in the backend shell before starting Uvicorn. Restart the server after changing them. Alternatively copy .env.example to .env beside requirements.txt. The server loads the five provider variables automatically. Shell values take priority. Keep keys out of Git and Vite. Never prefix credentials with VITE_.

- Anthropic uses ANTHROPIC_API_KEY and an optional ANTHROPIC_MODEL override.
- For an OpenAI-compatible gateway, set OPENAI_BASE_URL to the supplied HTTPS API root including any version prefix, OPENAI_MODEL to the exact vision and function-calling model ID, and OPENAI_API_KEY to that gateway's secret. For direct OpenAI access, use OPENAI_BASE_URL=https://api.openai.com/v1 and OPENAI_MODEL=gpt-6.3-astra. SQUID uses Responses for Astra and Chat Completions for other compatible model IDs. Setting the base selects this provider and disables fallback to Anthropic. Only local loopback services may use HTTP.
- The API reports configuration via /api/health. That check does not contact the provider. The consent label names the destination. Each opted-in analysis sends up to 12 numbered metadata-free thumbnails and settings. Editing sends one rendered preview, instruction, recipe and at most four prior exchanges. Responses are validated and cached per project. Unsupported operations and invalid output cannot execute commands.
- Use this explicit live check only with a sample authorized for transmission. It requests the gateway model list if available, then makes one uncached vision request using the studio pipeline. It exits unsuccessfully on local fallback. When listing is supported you can omit OPENAI_MODEL initially to discover available IDs without sending the image.

```bash
.venv/bin/python -m backend.check_ai --allow-ai /path/to/authorized-photo.jpg
```

## Verification

```bash
.venv/bin/python -m pytest -q backend/tests
```

Tests create temporary projects, use mocked provider requests and exercise the real video toolchain when available. They do not require a key. The demo workflow starts with a project, repeated multipart files and POST /analyze with auto_export set to true. Use the job's download_url after it succeeds.
