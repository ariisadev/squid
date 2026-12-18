# Afterflash progress

## Completed and verified

- The backend is independent of the frontend. The frontend and the separate aftermovie package are maintained by other developers.
- FastAPI, SQLite, atomic image ingestion, capture metadata, bounded jobs, cancellation, project deletion and restart recovery implemented. OpenCV scores quality and groups duplicates and bursts. Selection balances quality, preferences, story coverage and visual differences. Five reversible styles, assisted and autonomous editing, at most two automatic corrections and metadata-free full-resolution JPEG exports are available.
- Vision, media and Claude workers completed their modules. Testing and review workers finished. The orchestrator integrated the code and fixed override clearing, queued cancellation, interrupted deletion recovery and transparent image handling. No active implementation agents.
- Optional Claude tool calls are consent-gated, sampled after grouping, cached and rate-limited. No API key was configured for live verification. All paid calls were mocked. Local processing works independently.
- 38 tests passed in the installed environment, with one Starlette test-client deprecation warning about httpx. Dependency check passed. The test suite includes real FFmpeg encoding, cancellation and mock Claude failures.
- Loopback HTTP test verified Swagger UI, OpenAPI, Vite CORS, project creation, upload of three photos including a duplicate, analysis, ZIP download, video download and deletion of the test project. ZIP contained 1320×1980 and 1800×1200 JPEGs in capture order without EXIF. FFprobe confirmed H.264, 1280×720, 900 frames, 30 seconds.

## Aftermovie integration

- Video export now uses backend/aftermovie through media.video, replacing the earlier 1280×720 montage. Requests may set style, duration, resolution and title cards. `{"format":"video"}` still works alone. Music is supported by the engine but has no upload endpoint yet.

## Integration

Use http://127.0.0.1:8000/api. Vite on port 5173 may use localhost or 127.0.0.1. See API.md for schemas, labeled examples and the upload/poll flow. Interactive docs are at /docs. See backend/README.md for installation, storage and restart commands.

All 18 operations are available. GET health, create/list/read/delete projects, upload/list photos, fetch thumbnails and previews, start analysis, list/read/cancel jobs, patch selections and recipes, request an opted-in instruction, start ZIP or video exports and download results.

## Remaining considerations

No local pipeline blockers. One local Uvicorn process per data directory. Keep the service on loopback. Live Claude behavior and subjective curation quality on a real event collection remain unverified. Optional next checks are frontend integration with the photographer's event set and a separately consented live AI trial.
