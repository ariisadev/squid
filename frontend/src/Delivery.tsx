import { Link } from "react-router-dom";
import { origin, request, type Job, type Photo } from "./api";

type Props = {
  path: string;
  jobs: Job[];
  video: boolean;
  selected: Photo[];
  pending: Photo[];
  begin: (fn: () => Promise<Job>) => void;
};

export function Delivery({
  path,
  jobs,
  video,
  selected,
  pending,
  begin,
}: Props) {
  const downloads = jobs.filter((j) => j.download_url);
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
                <option value="cinematic">Cinematic</option>
                <option value="energetic">Energetic</option>
                <option value="minimal">Minimal</option>
                <option value="documentary">Documentary</option>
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
                    <option key={s}>{s}</option>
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
              <input name="title" maxLength={100} />
            </label>
            <label>
              Subtitle
              <input name="subtitle" maxLength={150} />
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
                  <a key={j.id} href={origin + j.download_url} download>
                    {j.kind === "video" ? "MP4" : "ZIP"} ·{" "}
                    {j.options?.style &&
                      [
                        j.options.style,
                        j.options.duration + "s",
                        j.options.resolution,
                        "·",
                      ].join(" ")}{" "}
                    {j.id.slice(0, 8)}
                  </a>
                ))}
              </div>
            );
          })}
        </section>
      )}
    </div>
  );
}
