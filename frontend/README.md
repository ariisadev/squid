# Squid studio

Start the [local API](../backend/README.md) first. Use Node 24, then run these commands inside `frontend/`.

```bash
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [the studio](http://127.0.0.1:5173). Set `VITE_API_ORIGIN` before starting Vite or building to change the default `http://127.0.0.1:8000`. Use the origin only, without /api. Keep provider credentials on the API server.

The editor stores drafts, recent assistant exchanges and undo history per photo in this browser tab. Apply to save permanently. Reset restores the last saved recipe. Clear conversation removes the local exchange history. Comparing the same framing on each side isolates tone and detail adjustments. Use 100% to check sharpening and noise reduction on full-resolution pixels. Fit previews are downscaled.

Use the arrow keys, Home and End on the filmstrip. Hold B for the ungraded comparison. Press Ctrl or Command with Z to undo and add Shift to redo. Use the assistant’s instruction suggestions or enter your own request. Check the proposed changes before applying or rejecting them.

## Regression checks

Run `npm run lint` and `npm run build` inside this directory. The browser test requires free ports 5173 and 18000, Chromium, FFmpeg and a landscape PNG wider than 1600 px. Set CHROMIUM if the executable is outside PATH. Run from the repository root.

```bash
PYTHONPATH=. .venv/bin/python frontend/tests/run_studio.py /path/to/authorized-sample.png
```

It creates a temporary studio, imports the sample twice, checks responsive layouts, draft pixels, filmstrip requests, pan, undo, redo, consent, follow-ups, grading, navigation, ZIP, a real MP4 with sound and stale downloads. Provider replies are mocked and no credentials are needed.
