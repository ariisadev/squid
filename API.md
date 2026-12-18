# Squid HTTP API

Use http://127.0.0.1:8000/api from React + Vite. CORS allows http://localhost:5173 and http://127.0.0.1:5173. Interactive docs at [/docs](http://127.0.0.1:8000/docs), schemas at [/openapi.json](http://127.0.0.1:8000/openapi.json). Single-user local development only. Bind to loopback. Paths below omit /api. All IDs are opaque strings. All bodies are JSON except multipart uploads. Times are UTC ISO 8601 unless noted.

## Quick integration

1. POST /projects with `{"name":"Linz opening night"}`. Keep the returned id as P.
2. POST /projects/P/photos with repeated multipart **files** parts. Use FormData, let the browser set the boundary. Use returned photo ids as F.
3. POST /projects/P/analyze with the options below. Poll GET /jobs/J every 500 ms. On success refresh GET /projects/P/photos.
4. Display thumbnails, selected flags and reasons. PATCH overrides or recipes. Compare previews. POST /projects/P/exports with `{"format":"zip"}`, poll again, then use the returned download_url with the server origin. Analysis also accepts auto_export for one-click delivery.

### Request and response reference

| Method and path | Request | Success |
|---|---|---|
| GET /health | — | 200 Health |
| POST /projects | name (1–100 characters) | 201 Project |
| GET /projects | — | 200 Project[] |
| GET /projects/P | — | 200 Project |
| DELETE /projects/P | — | 204, deletes originals and exports |
| POST /projects/P/photos | 1–50 JPEG, PNG or WebP files, 25 MiB and 40 MP each, or camera RAW up to 128 MiB and 64 MP | 201 Photo[] for this batch, atomic |
| GET /projects/P/photos | — | 200 Photo[] including selection and edit results |
| GET /projects/P/photos/F/thumbnail | — | 200 image/jpeg, longest side ≤512 |
| GET /projects/P/photos/F/preview?variant=original | original or edited (default) | 200 image/jpeg, longest side ≤1600, orientation corrected |
| POST /projects/P/photos/F/preview | Recipe | 200 image/jpeg without saving, add ?full=true on either preview method for full resolution |
| PATCH /projects/P/grade | selection_token and adjustments from a batch proposal | 200 Photo[] |
| POST /projects/P/music | multipart file, up to 40 MiB | 201 with project-scoped music_id |
| POST /projects/P/analyze | Analysis | 202 Job |
| GET /projects/P/jobs | — | 200 Job[], newest first |
| GET /jobs/J | — | 200 Job |
| POST /jobs/J/cancel | — | 200 Job, cooperative cancellation |
| PATCH /projects/P/photos/F/selection | {"selected":true} to keep, false to reject, null to clear | 200 Photo |
| PATCH /projects/P/photos/F/recipe | partial Recipe or {"reset":true} | 200 Photo |
| POST /projects/P/photos/F/instruct | {"instruction":"Warm the shadows","allow_ai":true} | 200 InstructionResult with validated adjustments, requires configured AI |
| POST /projects/P/exports | {"format":"zip"} or {"format":"video"} | 202 Job, snapshot of current selected photos |
| GET /jobs/J/download | — | 200 application/zip or video/mp4 after success |

### Labeled fixtures

Example health on a local machine with video support and no key

```json
{"status":"ok","video":true,"ai":false,"provider":"Anthropic","video_styles":["cinematic","energetic","minimal","documentary"],"styles":["natural","cinematic","vibrant","editorial","monochrome"]}
```

Project after upload

```json
{"id":"p1","name":"Linz opening night","created_at":"2026-12-18T16:30:00Z","photo_count":36}
```

Analysis request with all fields shown. Defaults are autonomous, natural, null target (automatic), empty preferences, local only and no auto export. Use target_count 1–500. Preferences up to 500 characters. Assisted mode recommends photos and recipes, leaving new automatic edits unapplied until accepted. Manual overrides survive analysis. Enabling allow_ai consents to sending a limited sample of thumbnails and preferences to the configured provider for this request. A missing key or failed call falls back to local analysis.

```json
{"mode":"autonomous","style":"cinematic","target_count":12,"preferences":"Prioritize candid reactions and the stage","allow_ai":false,"auto_export":true}
```

Analysis job in progress. Status is queued, running, cancelling, cancelled, failed or succeeded. Stage is queued, inspect, analyze, group, select, edit, evaluate, revise, export or done. Progress is an integer percent. Terminal jobs are cancelled, failed and succeeded. Error and download_url are nullable. Download URLs include /api. Warnings describe degraded features.

```json
{"id":"j1","project_id":"p1","kind":"analysis","status":"running","stage":"analyze","progress":32,"error":null,"download_url":null,"warnings":[]}
```

Selected image after analysis. Before analysis metrics and group are null, reasons empty. captured_at is camera-local EXIF time, nullable. Selection override is nullable. Scores are 0–1 except raw sharpness. Recipe values are reversible. PATCH with {"accept":true} to apply the suggestion or reset to clear manual edits and return to the project mode's automatic choice.

```json
{"id":"f1","project_id":"p1","filename":"Linz_024.jpg","width":6000,"height":4000,"captured_at":"2026-12-18T19:41:12","metrics":{"quality":0.84,"sharpness":132.6,"exposure":0.92},"group":"f1","selected":true,"recommended":true,"override":null,"reasons":["Strong technical quality","Chronological coverage"],"recipe":{"style":"cinematic","exposure":0.15,"contrast":1.05,"saturation":0.96,"warmth":0.08},"suggestion":{"style":"cinematic","exposure":0.15,"contrast":1.05,"saturation":0.96,"warmth":0.08},"manual":false,"revisions":0}
```

Recipe uses a style from Health, exposure in EV [-2,2], contrast and saturation multipliers [0,2], warmth [-1,1]. Revisions counts automatic corrections (0–2). ZIP contains full-resolution JPEGs with metadata removed. Video defaults to a silent 30-second chronological MP4 at 1920×1080 and 30 fps.

Errors have a JSON detail string, e.g. `{"detail":"Project not found"}`. Invalid request schemas return FastAPI 422 detail arrays with loc, type and msg. Expect 400 for invalid photos, 404 for missing resources, 409 for busy projects or missing prerequisites, 413 for limits, 422 for invalid fields, 503 for unavailable features or capacity. Avoid mutating a project while a job is active.

## Editing and delivery

POST preview accepts a complete draft with omitted fields defaulting to neutral. PATCH recipe merges supplied fields into the saved edit. Supply expected with the last saved Recipe to detect conflicts (409). Extended controls include tint, highlights, shadows, whites, blacks, shadow_warmth and highlight_warmth in [-1,1], sharpness and denoise in [0,1], clockwise rotation of 0, 90, 180 or 270 and straighten within ±15°. Crop is null or normalized left, top, right and bottom bounds after rotation and straightening, retaining at least 5% per axis.

Send instruction, allow_ai=true, mode, recipe, expected, batch and up to four history entries with instruction and explanation. The result extends Photo with proposed_recipe, applied, affected, explanation and an optional grade. In assisted mode the server leaves the saved version untouched. Preview proposed_recipe, then PATCH recipe for one photo or PATCH grade with the returned grade object for a common color and tone edit. A stale selection or changed grade returns 409. Autonomous mode (legacy API default) saves immediately. Unsupported instructions return 422.

Example POST /projects/P/exports body

```json
{"format":"video","duration":15,"resolution":"1080x1920","fps":24,"style":"cinematic","title":"Linz","subtitle":"Opening night","closing":"Thank you"}
```

Durations are 15, 30 or 60 seconds. Choose 24 or 30 fps at 1920x1080, 1280x720, 1080x1920 or 1080x1080. GET /health lists video_styles. Use either style or video_style for cinematic, energetic, minimal or documentary. Title fields accept null. Long selections are sampled evenly before rendering, with the count reported in job warnings. The film preserves the photo grade. Supply music_id from the project's music endpoint for audio. MP3, WAV, FLAC, M4A and OGG are decoded locally, up to the first minute. The server rejects filesystem paths. ZIP requests accept only format.

## Details for the UI

- Keep each multipart request under **256 MiB including boundaries**. Send up to 50 files at once, up to 500 per project. Maximum side length 32,768 pixels. Animated images are rejected. Validation uses decoded content regardless of extension. The server allows two concurrent uploads. Wait for one batch to finish before adding another to the same project.
- GET photos returns upload order. For chronological display sort by captured_at, then original position, putting missing dates last. The export follows this ordering. The neutral recipe is natural, 0 EV, contrast 1, saturation 1, warmth 0. Style controls are relative to the named look. A suggestion is null before analysis.
- Without a target, aim for half the distinct eligible groups, rounded up, capped at 36. A target includes pinned keeps. Duplicates, bursts or rejects may reduce the result. Manual keeps can exceed the target. Clearing an override restores that photo's automatic recommendation. Rerun analysis to rebalance the whole set. Reasons describe the last analysis. Metrics can include significance and preference. Local preferences include warm or cool tones, candids, groups, sharp detail, portrait orientation, opening and finale. Semantic labels require opt-in AI.
- An analysis auto_export produces ZIP. Explicit exports accept already-selected photos, including manual selections. Assisted mode uses suggested selection flags but keeps automatic recipes neutral until accepted. Edits and exports use the active recipe. Older downloads remain snapshots until project deletion. Check is_current to distinguish exports matching the saved selection and recipes. Legacy jobs without fingerprints remain historical.
- One worker serves up to eight outstanding jobs across projects. Stage can repeat per photo. Terminal status determines completion. A queued cancellation releases its slot immediately. An active one takes effect at the next processing boundary. Calling cancel on a terminal job returns it unchanged. No analysis changes are published on failure or cancellation.
- A 403 means missing AI consent or disallowed browser origin. AI capability reflects a configured key. Analysis sends at most 12 evenly sampled thumbnails (≤384 px) from distinct eligible groups with preferences, style, target and count. If style is omitted, validated AI suggestions can guide styling. Instruction sends one rendered thumbnail with recipe, instruction and optional history. Both require allow_ai on every request, including cache hits. Server permits 12 uncached calls per rolling minute. No keys belong in Vite.
- Render filenames, preferences and AI-supplied reasons as plain text. Use /docs to try calls. GET /openapi.json is the machine-readable contract.

### React + Vite upload and poll example

```js
const origin = "http://127.0.0.1:8000";
async function request(path, init) {
  const response = await fetch(origin + "/api" + path, init);
  if (!response.ok) throw new Error(JSON.stringify((await response.json()).detail));
  return response.status === 204 ? null : response.json();
}
const post = (path, data) => request(path, {
  method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)
});

export async function makeAlbum(files, onProgress) {
  const project = await post("/projects", {name: "Linz opening night"});
  const path = "/projects/" + project.id;
  const body = new FormData();
  for (const file of files) body.append("files", file);
  await request(path + "/photos", {method: "POST", body});
  let job = await post(path + "/analyze", {style: "natural", auto_export: true});
  while (["queued", "running", "cancelling"].includes(job.status)) {
    onProgress(job);
    await new Promise(resolve => setTimeout(resolve, 500));
    job = await request("/jobs/" + job.id);
  }
  onProgress(job);
  if (job.status !== "succeeded") throw new Error(job.error || job.status);
  return {project, photos: await request(path + "/photos"),
          download: job.download_url && origin + job.download_url, warnings: job.warnings};
}
```
