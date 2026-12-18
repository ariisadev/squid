import { useState } from "react";
import { Download } from "lucide-react";
import { Link } from "react-router-dom";
import { origin, request, type Job, type Photo } from "./api";

type Props = {
  path: string;
  jobs: Job[];
  video: boolean;
  styles: string[];
  selected: Photo[];
  pending: Photo[];
  begin: (fn: () => Promise<Job>) => void;
};

export function Delivery({
  path,
  jobs,
  video,
  styles,
  selected,
  pending,
  begin,
}: Props) {
  const [title, setTitle] = useState("");
  const downloads = jobs.filter(ready);
  const blocked = !selected.length || pending.length > 0;
  return (
    <div className="delivery">
      <section className="panel">
        <h2>Export · {selected.length} selected</h2>
        {!selected.length && <p>Pick photos in Cull to start an export.</p>}
        {pending.length > 0 && (
          <Link
            to={
              "/shoot/" + path.split("/").pop() + "/edit?photo=" + pending[0].id
            }
          >
            Apply or reset {pending.length} selected draft(s) first →
          </Link>
        )}
        <button
          disabled={blocked}
          onClick={() =>
            begin(() => request<Job>(path + "/exports", { format: "zip" }))
          }
        >
          Export full-resolution JPEGs · ZIP
        </button>
        <h2>Aftermovie</h2>
        {!video ? (
          <p>
            Video export is unavailable. Check FFmpeg, FFprobe and the video and
            AAC encoders on the server.
          </p>
        ) : (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const fields = new FormData(e.currentTarget);
              const file = fields.get("music") as File;
              fields.delete("music");
              for (const name of ["title", "subtitle", "closing"]) {
                const value = String(fields.get(name) ?? "").trim();
                if (value) fields.set(name, value);
                else fields.delete(name);
              }
              begin(async () => {
                let music_id;
                if (file.size) {
                  const data = new FormData();
                  data.append("file", file);
                  music_id = (
                    await request<{ music_id: string }>(path + "/music", data)
                  ).music_id;
                }
                return request<Job>(path + "/exports", {
                  ...Object.fromEntries(fields),
                  format: "video",
                  duration: Number(fields.get("duration")),
                  fps: Number(fields.get("fps")),
                  music_id,
                });
              });
            }}
          >
            <label>
              Style
              <select name="style">
                {styles.map((style) => (
                  <option key={style} value={style}>
                    {style[0].toUpperCase() + style.slice(1)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Duration
              <select name="duration" defaultValue="30">
                {[15, 30, 60].map((n) => (
                  <option key={n} value={n}>
                    {n} seconds
                  </option>
                ))}
              </select>
            </label>
            <label>
              Resolution
              <select name="resolution">
                {["1920x1080", "1080x1920", "1080x1080", "1280x720"].map(
                  (s) => (
                    <option key={s} value={s}>
                      {s === "1080x1920"
                        ? "Vertical"
                        : s === "1080x1080"
                          ? "Square"
                          : "Landscape"}{" "}
                      · {s}
                    </option>
                  ),
                )}
              </select>
            </label>
            <label>
              Frame rate
              <select name="fps">
                {[30, 24].map((n) => (
                  <option value={n} key={n}>
                    {n} fps
                  </option>
                ))}
              </select>
            </label>
            <label>
              Opening title
              <input
                name="title"
                maxLength={100}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            <label>
              Subtitle
              <input
                name="subtitle"
                maxLength={150}
                placeholder={title.trim() ? "Optional" : "Add a title first"}
                disabled={!title.trim()}
              />
            </label>
            <label className="wide">
              Closing line
              <input name="closing" maxLength={100} />
            </label>
            <label className="wide">
              Optional music · up to 40 MiB
              <input
                name="music"
                type="file"
                accept=".wav,.mp3,.m4a,.flac,.ogg"
              />
            </label>
            <button className="primary wide" disabled={blocked}>
              Render aftermovie · MP4
            </button>
          </form>
        )}
      </section>
      {downloads.length === 0 && <p>No completed exports yet.</p>}
      {downloads.length > 0 && (
        <section className="panel">
          <h2>Downloads</h2>
          {pending.length > 0 && <p>Downloads reflect saved edits only.</p>}
          {[true, false].map((current) => {
            const list = downloads.filter((j) => j.is_current === current);
            if (!list.length) return null;
            return (
              <div key={String(current)}>
                <h3>
                  {current
                    ? "Current selection and saved edits"
                    : "Previous snapshots"}
                </h3>
                {list.map((j) => (
                  <ExportDownload key={j.id} job={j} />
                ))}
              </div>
            );
          })}
        </section>
      )}
    </div>
  );
}

function ready(j: Job) {
  return j.status === "succeeded" && !!j.download_url;
}
function ExportDownload({ job }: { job: Job }) {
  const [checking, check] = useState(false);
  const [error, setError] = useState("");
  async function download() {
    if (checking) return;
    check(true);
    setError("");
    try {
      const url = origin + job.download_url;
      const response = await fetch(url, { headers: { Range: "bytes=0-0" } });
      await response.body?.cancel();
      if (!response.ok)
        throw Error(
          "Export unavailable (" + response.status + "). Create a new export.",
        );
      const a = document.createElement("a");
      a.href = url;
      a.download = "";
      a.click();
    } catch (e) {
      setError(String(e));
    } finally {
      check(false);
    }
  }
  return (
    <div>
      <button className="download" disabled={checking} onClick={download}>
        <Download />
        {checking
          ? "Checking…"
          : job.kind === "video"
            ? "Download MP4"
            : "Download ZIP"}{" "}
        ·{" "}
        {job.options?.style &&
          [
            job.options.style,
            job.options.duration + "s",
            job.options.resolution,
            "·",
          ].join(" ")}{" "}
        {job.id.slice(0, 8)}
      </button>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
