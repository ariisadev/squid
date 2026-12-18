# Squid integration progress

## Completed

- Backed up the clean repository and local sources. Integrated main ac11640, backend 8cfe097 and frontend f521504 on integration/squid-linz. Kept the independent aftermovie directory intact.
- Added live non-mutating previews, per-photo drafts and history, conflict checks, full-resolution pan and comparison. Shared rendering covers tone, grading, detail, rotation, straightening and crop.
- Added consent-gated visual instructions with assisted previews, autonomous saves, follow-ups and transactional batch grades. Anthropic and OpenAI-compatible routes share validation and local rendering.
- Added optional music, titles, video presets, progress, cancellation and FFprobe checks. Downloads distinguish current selections and saved recipes from previous snapshots.
- Updated setup guides, API examples and OpenAPI.

## Team updates

- Integrated backend 2eba368 and frontend 4705549 in isolation after backing up 331be07. Preserved optional visual analysis, consent, RAW and music support. The aftermovie files match the backend branch exactly.
- The worker now samples before rendering JPEGs, maintains chronological order and disables the second color grade. Both style and video_style work. Health reports the available video styles.
- Merged keyboard navigation, shortcuts, editing prompts, recipe review, export checks and job status reporting into the existing live editor. Assisted proposals use the non-mutating API directly.
- 449 aftermovie tests and 87 backend tests passed. Frontend lint and production build passed.
- Chromium verified keyboard navigation, undo and redo, original comparison, editing, batch grading, ZIP download, MP4 rendering and stale downloads with mocked provider replies.
- Added /present/ with a draggable comparison of illustrative browser filters on the existing Alps photograph. The Open Squid links go to the local studio. No project data or provider keys are needed to view the presentation.

## Verification

- Combined backend and aftermovie run passed 464 tests. A follow-up backend run passed 79 tests including four additional provider and studio regressions. One Starlette TestClient deprecation warning remains.
- Frontend lint and production build passed. Chromium ran from import through culling, editing, batch review and both exports with two copies of an existing 2560×1600 PNG. Tested draft pixels, navigation, pan, undo, redo, historical downloads and widths from 320 to 1366 pixels.
- Compared original bytes and checked both ZIP entries against fresh full-resolution renders. FFprobe reported 1920×1080 H.264 at 24 fps, 360 frames and AAC, both starting at zero and lasting 15 seconds. FFmpeg decoded the complete movie.

## Remaining limits

- Live Astra analysis passed with one metadata-free landscape thumbnail through the Responses API. The provider suite passed 33 tests. Instruction and batch editing were verified with mocked replies only.
- Local single-process studio. Video cancellation uses POSIX process groups. Draft recovery is per browser tab. Apply before closing the tab.
- Added RAW import via LibRaw with immutable source and lossless 8-bit working copy, plus server-only .env loading. The focused API, studio and provider run passed 46 tests. Corrupt input used the real decoder. The successful RAW development test used mocked sensor data because no camera sample was supplied.
