import { useEffect, useState, useRef } from "react";
import {
  createBrowserRouter,
  RouterProvider,
  Link,
  useLoaderData,
  useNavigate,
  useLocation,
  useParams,
  useRouteError,
} from "react-router-dom";
import {
  LayoutGrid,
  PanelRight,
  Maximize,
  Image as ImageIcon,
  ChevronLeft,
  ChevronRight,
  SlidersHorizontal,
  Pencil,
  Trash2,
  Plus,
  Images,
  UploadCloud,
  Check,
  X,
  Download,
  ScanLine,
  ArrowRight,
  Film,
  Archive,
  FolderOpen,
  RotateCcw,
} from "lucide-react";

const origin = "http://127.0.0.1:8000";
const api = origin + "/api";
type Project = {
  id: string;
  name: string;
  created_at: string;
  photo_count: number;
};
type Recipe = {
  style: string;
  exposure: number;
  contrast: number;
  saturation: number;
  warmth: number;
};
type Photo = {
  id: string;
  filename: string;
  width: number;
  height: number;
  captured_at: string | null;
  selected: boolean;
  override: boolean | null;
  metrics: null | { quality: number };
  reasons: string[];
  recipe: Recipe;
  suggestion: Recipe | null;
};
type Job = {
  id: string;
  status: string;
  stage: string;
  progress: number;
  error: string | null;
  warnings: string[];
  download_url: string | null;
  kind: string;
};
type Health = {
  video: boolean;
  styles: string[];
  video_styles: string[];
};
async function request<T>(
  path: string,
  data?: unknown,
  method = data ? "POST" : "GET",
): Promise<T> {
  const response = await fetch(api + path, {
    method,
    ...(data instanceof FormData
      ? { body: data }
      : data
        ? {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(data),
          }
        : {}),
  });
  if (response.status === 204 && method === "DELETE") return undefined as T;
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) {
    const d = result?.detail;
    throw Error(
      Array.isArray(d)
        ? d.map((item) => item.msg).join(", ")
        : d || response.statusText,
    );
  }
  return result;
}
function active(j: Job) {
  return ["queued", "running", "cancelling"].includes(j.status);
}
async function load(id?: string) {
  const path = "/projects/" + id;
  const [health, projects, project, photos, jobs] = await Promise.all([
    request<Health>("/health"),
    request<Project[]>("/projects"),
    id ? request<Project>(path) : null,
    id ? request<Photo[]>(path + "/photos") : [],
    id ? request<Job[]>(path + "/jobs") : [],
  ]);
  return { health, projects, project, photos, jobs, path };
}
function Failure() {
  const error = useRouteError();
  return (
    <main>
      <h1>Studio unavailable</h1>
      <p>{String(error)}</p>
      <p>Check that FastAPI is running on {origin} and Vite is on port 5173.</p>
      <button onClick={() => location.reload()}>Retry</button>{" "}
      <Link to="/">Dashboard</Link>
    </main>
  );
}
const stages = [
  ["", "Projects", FolderOpen],
  ["upload", "Import", UploadCloud],
  ["analysis", "Analyze", ScanLine],
  ["cull", "Cull", Images],
  ["edit", "Edit", SlidersHorizontal],
  ["export", "Export", Download],
] as const;
function Page() {
  const go = useNavigate();
  const query = useLocation().search;
  const data = useLoaderData<Awaited<ReturnType<typeof load>>>();
  const { page, id } = useParams();
  const stage = page === "new" ? "upload" : page || "";
  return (
    <>
      <header>
        <nav>
          <Link className="brand" to="/">
            <img src="/favicon.svg" width="28" alt="" />
            SQUID
          </Link>
          <select
            aria-label="Current project"
            value={id || ""}
            onChange={(e) => {
              const project = data.projects.find(
                (p) => p.id === e.target.value,
              );
              go(
                project
                  ? "/shoot/" +
                      project.id +
                      (project.photo_count ? "/cull" : "/upload")
                  : "/",
              );
            }}
          >
            <option value="">All projects</option>
            {data.projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <strong>{stages.find(([key]) => key === stage)?.[1]}</strong>
          {id && page !== "export" && (
            <Link className="ml-auto" to={"/shoot/" + id + "/export"}>
              <Download /> Export
            </Link>
          )}
        </nav>
      </header>
      <div className="shell">
        <aside aria-label="Workflow" className="rail">
          {stages.map(([key, label, Icon]) => {
            const content = (
              <>
                <Icon />
                {label}
              </>
            );
            return !id && key && key !== "upload" ? (
              <span key={key} aria-disabled="true">
                {content}
              </span>
            ) : (
              <Link
                aria-current={key === stage ? "page" : undefined}
                key={key}
                to={
                  !key
                    ? "/"
                    : !id
                      ? "/new"
                      : "/shoot/" +
                        id +
                        "/" +
                        key +
                        (["edit", "cull"].includes(key) ? query : "")
                }
              >
                {content}
              </Link>
            );
          })}
        </aside>
        <main>
          <Studio
            key={id + "-" + page + data.jobs[0]?.id + data.jobs[0]?.status}
            {...data}
            page={page}
          />
        </main>
      </div>
    </>
  );
}
const router = createBrowserRouter(
  ["/", "/:page", "/shoot/:id/:page"].map((path) => ({
    path,
    shouldRevalidate: ({ currentUrl, nextUrl, defaultShouldRevalidate }) =>
      currentUrl.pathname === nextUrl.pathname &&
      currentUrl.search !== nextUrl.search
        ? false
        : defaultShouldRevalidate,
    loader: ({ params }) => load(params.id),
    element: <Page />,
    errorElement: <Failure />,
    hydrateFallbackElement: <main>Loading studio…</main>,
  })),
);
export default function App() {
  return <RouterProvider router={router} />;
}

function Cover({ project: p }: { project: Project }) {
  const [src, set] = useState("");
  useEffect(() => {
    if (!p.photo_count) return;
    const path = "/projects/" + p.id + "/photos";
    request<Photo[]>(path)
      .then((list) => {
        if (list.length)
          set(
            api +
              path +
              "/" +
              (list.find((f) => f.selected) || list[0]).id +
              "/thumbnail",
          );
      })
      .catch(() => set(""));
  }, [p]);
  return (
    <Link
      className="card"
      to={"/shoot/" + p.id + "/" + (p.photo_count ? "cull" : "upload")}
    >
      <div className="cover">
        {src ? <img loading="lazy" src={src} alt="" /> : <Images />}
      </div>
      <section>
        <h3>{p.name}</h3>
        <p>
          {p.photo_count} photos · {new Date(p.created_at).toLocaleDateString()}
        </p>
      </section>
    </Link>
  );
}
function Studio({
  project,
  projects,
  photos,
  jobs,
  path,
  page,
  health,
}: Awaited<ReturnType<typeof load>> & { page?: string }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [grid, toggleGrid] = useState(false);
  const [collapsed, collapse] = useState(false);
  const [inspect, show] = useState<string>();
  const [filter, setFilter] = useState("All");
  const [job, setJob] = useState(jobs.find(active));
  const [projectPath, setPath] = useState(project ? path : "");
  const [uploaded, setUploaded] = useState(photos.length);
  const [items, setItems] = useState<Photo[]>(photos);
  const [drag, setDrag] = useState(false);
  const selected = items.filter((f) => f.selected);
  const root = "/shoot/" + project?.id + "/";
  const link = (f: Photo) => root + "edit?photo=" + encodeURIComponent(f.id);
  const photoId = new URLSearchParams(useLocation().search).get("photo");
  const initialPhoto = photos.find((f) => f.selected)?.id;
  const focus = items.find((f) => f.id === (photoId ?? initialPhoto)) || items[0];
  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy("");
    }
  }
  useEffect(() => {
    if (!job || !active(job)) return;
    let stopped = false;
    const timer = setTimeout(async () => {
      try {
        const next = await request<Job>("/jobs/" + job.id);
        if (stopped) return;
        setError("");
        setJob(next);
        if (!active(next))
          await navigate(
            root + (next.download_url || page === "export" ? "export" : "cull"),
            { replace: true },
          );
      } catch (e) {
        if (!stopped) {
          setError(String(e));
          setJob({ ...job });
        }
      }
    }, 500);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [job, navigate, root, page]);
  if (!page)
    return (
      <>
        <div className="heading library">
          <h1>
            Projects <span>{projects.length}</span>
          </h1>
          <Link className="primary" to="/new">
            <Plus />
            New Shoot
          </Link>
        </div>

        {projects.length ? (
          <div className="gallery">
            {projects.map((p) => (
              <div className="project" key={p.id}>
                <Cover project={p} />
                <DeleteProject project={p} />
              </div>
            ))}
          </div>
        ) : (
          <Link to="/new" className="drop">
            <Images />
            <h3>Create your first shoot</h3>
            <p>Import photos to start culling and editing.</p>
          </Link>
        )}
      </>
    );
  function add(list: FileList | null) {
    const next = [...files, ...Array.from(list || [])];
    if (
      next.length + uploaded > 500 ||
      next.some(
        (f) =>
          f.size > 25 * 1024 ** 2 || !/^image\/(jpeg|webp|png)$/.test(f.type),
      )
    )
      return setError(
        "Use JPEG, PNG or WebP up to 25 MiB each and 500 photos per shoot.",
      );
    setError("");
    setFiles(next);
  }
  async function upload() {
    let dest = projectPath;
    if (!dest) {
      const p = await request<Project>("/projects", { name: name.trim() });
      dest = "/projects/" + p.id;
      setPath(dest);
    }
    const pending = files.slice();
    while (pending.length) {
      const body = new FormData();
      let bytes = 0,
        n = 0;
      for (const file of pending) {
        bytes += file.size;
        if (n === 50 || bytes > 250 * 1024 ** 2) break;
        body.append("files", file);
        n++;
      }
      setBusy("Uploading " + n + " photos · " + pending.length + " remaining");
      await request(dest + "/photos", body);
      pending.splice(0, n);
      setFiles([...pending]);
      setUploaded((v) => v + n);
    }
    await navigate("/shoot/" + dest.split("/").pop() + "/analysis");
  }
  function patch(f: Photo, field: string, data: unknown) {
    return run("Saving", async () => {
      const updated = await request<Photo>(
        path + "/photos/" + f.id + "/" + field,
        data,
        "PATCH",
      );
      setItems((old) => old.map((x) => (x.id === f.id ? updated : x)));
    });
  }
  function createExport(options: Record<string, unknown>) {
    return run("Preparing export", async () =>
      setJob(await request<Job>(path + "/exports", options)),
    );
  }
  function selection(f: Photo) {
    return (
      <div className="flags">
        <button
          aria-label="Keep"
          aria-pressed={f.override === true}
          onClick={() => patch(f, "selection", { selected: true })}
        >
          <Check />
        </button>
        <button
          aria-label="Reject"
          aria-pressed={f.override === false}
          onClick={() => patch(f, "selection", { selected: false })}
        >
          <X />
        </button>
        {f.override !== null && (
          <button
            title="Restore recommendation"
            onClick={() => patch(f, "selection", { selected: null })}
          >
            <RotateCcw />
          </button>
        )}
      </div>
    );
  }
  const current = items.find((f) => f.id === inspect);
  const visible = items.filter(
    (f) =>
      filter === "All" ||
      (filter === "Selected"
        ? f.selected
        : !f.selected && (f.metrics || f.override === false)),
  );
  const review = visible.find((f) => f.id === photoId) || visible[0];
  const reviewLink = (f: Photo) =>
    root + "cull?photo=" + encodeURIComponent(f.id);
  const latest = job || jobs[0];
  const working = job && active(job);
  return (
    <>
      {!project && (
        <div className="heading">
          <h1>New Shoot</h1>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {latest &&
        !working &&
        (latest.error ||
          latest.status === "cancelled" ||
          latest.warnings.length > 0) && (
          <p role="status">
            {latest.error ||
              (latest.status === "cancelled" ? "Job cancelled" : "")}{" "}
            {latest.warnings.join(" ")}
          </p>
        )}
      {!working &&
        latest?.status === "succeeded" &&
        (page === "export" || page === "cull") && (
          <p className="complete" role="status">
            <Check />{" "}
            {latest.download_url ? "Export ready" : "Analysis complete"}
          </p>
        )}
      {busy && (
        <p className="saving" role="status">
          {busy}…
        </p>
      )}
      <fieldset disabled={!!busy}>
        {working ? (
          <section className="panel">
            <h2>
              {job.kind} · {job.stage}
            </h2>
            <strong role="status">{job.progress}%</strong>
            {job.warnings.map((w, i) => (
              <p role="status" key={i}>
                {w}
              </p>
            ))}
            <progress
              aria-label="Job progress"
              value={job.progress}
              max="100"
            />
            <button
              disabled={job.status === "cancelling"}
              onClick={() =>
                run("Cancelling", async () => {
                  await request("/jobs/" + job.id + "/cancel", {}, "POST");
                })
              }
            >
              {job.status === "cancelling" ? "Cancelling…" : "Cancel"}
            </button>
          </section>
        ) : page === "new" || page === "upload" ? (
          <section className="panel">
            {!project && (
              <label>
                Shoot name
                <input
                  disabled={!!projectPath}
                  placeholder="Untitled shoot"
                  maxLength={100}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
            )}
            <label
              className={"drop " + (drag ? "active" : "")}
              onDragOver={(e) => {
                e.preventDefault();
                setDrag(true);
              }}
              onDragLeave={() => setDrag(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDrag(false);
                if (!busy) add(e.dataTransfer.files);
              }}
            >
              <UploadCloud />
              <h3>Drop photos here or browse</h3>
              <p>JPEG, PNG or WebP · 25 MiB and 40 MP each</p>
              <input
                className="sr-only"
                aria-label="Browse photos"
                type="file"
                multiple
                accept="image/jpeg,image/png,image/webp"
                onChange={(e) => {
                  add(e.target.files);
                  e.target.value = "";
                }}
              />
            </label>
            <p>
              {uploaded} uploaded · {files.length} queued
            </p>
            {files.length > 0 && (
              <>
                <progress
                  aria-label="Photos uploaded"
                  max={uploaded + files.length}
                  value={uploaded}
                />
                <div className="queue">
                  {files.map((f, i) => (
                    <ImportPreview
                      key={i + f.name}
                      file={f}
                      remove={() => setFiles(files.filter((_, k) => k !== i))}
                    />
                  ))}
                </div>
              </>
            )}
            <button
              className="primary"
              disabled={
                (!projectPath && !name.trim()) || (!files.length && !uploaded)
              }
              onClick={() => run("Creating shoot", upload)}
            >
              Continue to analysis <ArrowRight />
            </button>
          </section>
        ) : !items.length ? (
          <Link className="drop" to={root + "upload"}>
            Import photos to begin
          </Link>
        ) : page === "analysis" ? (
          <form
            className="panel config"
            onSubmit={(e) => {
              e.preventDefault();
              const d = Object.fromEntries(new FormData(e.currentTarget));
              run("Starting analysis", async () =>
                setJob(
                  await request<Job>(path + "/analyze", {
                    ...d,
                    target_count: Number(d.target_count) || null,
                    auto_export: !!d.auto_export,
                  }),
                ),
              );
            }}
          >
            <h2>Analyze {items.length} photos</h2>
            <label>
              Editing style
              <select name="style">
                {health.styles.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            <label>
              Selection mode
              <select name="mode">
                <option value="autonomous">
                  Autonomous · Save edits automatically
                </option>
                <option value="assisted">
                  Assisted · Review suggested edits first
                </option>
              </select>
            </label>
            <label>
              Target count
              <input
                name="target_count"
                type="number"
                min="1"
                max="500"
                placeholder="Automatic"
              />
            </label>
            <label>
              Preferences
              <textarea
                name="preferences"
                maxLength={500}
                placeholder="Prioritize candid portraits and warm tones"
              />
            </label>
            <label>
              <input type="checkbox" name="auto_export" /> Create a ZIP after
              analysis
            </label>
            <button className="primary">
              <ScanLine />
              Start analysis
            </button>
          </form>
        ) : page === "cull" ? (
          <>
            <div className="tabs">
              {["All", "Selected", "Rejected"].map((t, i) => (
                <button
                  key={t}
                  aria-pressed={filter === t}
                  onClick={() => setFilter(t)}
                >
                  {t}{" "}
                  {
                    [
                      items.length,
                      selected.length,
                      items.filter(
                        (f) =>
                          !f.selected && (f.metrics || f.override === false),
                      ).length,
                    ][i]
                  }
                </button>
              ))}
              <button aria-pressed={grid} onClick={() => toggleGrid(!grid)}>
                {grid ? (
                  <>
                    <ImageIcon /> Review
                  </>
                ) : (
                  <>
                    <LayoutGrid /> Sheet
                  </>
                )}
              </button>
              <Link
                className="primary ml-auto"
                to={review ? link(review) : root + "edit"}
              >
                Edit <ArrowRight />
              </Link>
            </div>
            {!items.some((f) => f.metrics) && (
              <Link to={root + "analysis"}>
                Run analysis for scores and recommendations →
              </Link>
            )}

            {!grid && review ? (
              <div
                className={"studio review" + (collapsed ? " collapsed" : "")}
              >
                <Review
                  photo={review}
                  photos={visible}
                  path={path}
                  open={() => show(review.id)}
                  step={(f) => navigate(reviewLink(f), { replace: true })}
                  collapsed={collapsed}
                  collapse={collapse}
                  override={(v) => patch(review, "selection", { selected: v })}
                  disabled={!!busy || !!current}
                >
                  {selection(review)}
                </Review>
                <Filmstrip
                  photos={visible}
                  focus={review}
                  path={path}
                  link={reviewLink}
                />
              </div>
            ) : (
              <div className="sheet">
                {visible.map((f) => (
                  <article key={f.id} data-selected={f.selected}>
                    <button
                      className="thumb"
                      aria-label={"Inspect " + f.filename}
                      title={"Inspect " + f.filename}
                      onClick={() => show(f.id)}
                    >
                      <img
                        loading="lazy"
                        src={api + path + "/photos/" + f.id + "/thumbnail"}
                        alt={f.filename}
                      />
                      {f.selected && <Check />}
                    </button>
                    <div className="meta">
                      <span title={f.filename}>{f.filename}</span>
                      {f.metrics && (
                        <output title="Quality">
                          {Math.round(f.metrics.quality * 100)}%
                        </output>
                      )}
                      <Link
                        aria-label={"Edit " + f.filename}
                        title="Edit photo"
                        to={link(f)}
                      >
                        <Pencil />
                      </Link>
                    </div>
                    <div className="meta">
                      <small>
                        {f.selected
                          ? "Selected"
                          : f.metrics || f.override === false
                            ? "Rejected"
                            : "Unrated"}
                      </small>
                      {selection(f)}
                    </div>
                    {f.reasons.length > 0 && (
                      <details>
                        <summary>Analysis</summary>
                        {f.reasons.join(" · ")}
                      </details>
                    )}
                  </article>
                ))}
              </div>
            )}
            {current && (
              <Inspector
                photo={current}
                photos={visible.includes(current) ? visible : items}
                path={path}
                show={show}
                override={(v) => patch(current, "selection", { selected: v })}
                disabled={!!busy}
              >
                {selection(current)}
                <Link className="primary" to={link(current)}>
                  Edit
                </Link>
                {error && <p role="alert">{error}</p>}
              </Inspector>
            )}
          </>
        ) : page === "edit" ? (
          <>
            <div className="tabs">
              <select
                aria-label="Photo"
                value={focus.id}
                onChange={(e) =>
                  navigate(link(items.find((f) => f.id === e.target.value)!))
                }
              >
                {items.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.selected ? "✓ " : ""}
                    {f.filename}
                  </option>
                ))}
              </select>
              {selection(focus)}
              <span>
                {items.indexOf(focus) + 1} / {items.length}
              </span>
              <button
                aria-label="Adjustments sidebar"
                aria-expanded={!collapsed}
                onClick={() => collapse(!collapsed)}
              >
                <PanelRight />
              </button>
            </div>
            <div className={"studio" + (collapsed ? " collapsed" : "")}>
              <Editor
                key={focus.id + JSON.stringify(focus.recipe)}
                photo={focus}
                styles={health.styles}
                url={api + path + "/photos/" + focus.id + "/preview"}
                save={(data) => patch(focus, "recipe", data)}
              />
              <Filmstrip photos={items} focus={focus} path={path} link={link} />
            </div>
          </>
        ) : (
          <section className="panel">
            <h2>{selected.length} selected photos</h2>
            {!selected.length && (
              <Link to={root + "cull"}>
                Select photos in Cull to enable export
              </Link>
            )}
            <button
              className="primary"
              disabled={!selected.length}
              onClick={() => createExport({ format: "zip" })}
            >
              <Archive />
              Full-resolution JPEGs · ZIP
            </button>
            {health.video ? (
              <FilmForm
                styles={health.video_styles}
                disabled={!selected.length}
                create={createExport}
              />
            ) : (
              <p>Film export unavailable · The server needs FFmpeg</p>
            )}
            <h2>Downloads</h2>
            {jobs
              .filter((j) => j.download_url)
              .map((j) => (
                <a
                  className="download"
                  key={j.id}
                  href={origin + j.download_url}
                >
                  <Download />
                  {j.kind} · {j.id.slice(0, 8)}
                </a>
              ))}
            {!jobs.some((j) => j.download_url) && (
              <p>No completed exports yet.</p>
            )}
          </section>
        )}
      </fieldset>
    </>
  );
}
function FilmForm({
  styles,
  disabled,
  create,
}: {
  styles: string[];
  disabled: boolean;
  create: (options: Record<string, unknown>) => void;
}) {
  const [title, setTitle] = useState("");
  return (
    <form
      className="film"
      onSubmit={(e) => {
        e.preventDefault();
        const d = new FormData(e.currentTarget);
        const text = (key: string) => String(d.get(key) ?? "").trim() || null;
        create({
          format: "video",
          video_style: d.get("video_style"),
          duration: Number(d.get("duration")),
          resolution: d.get("resolution"),
          title: text("title"),
          subtitle: text("subtitle"),
          closing: text("closing"),
        });
      }}
    >
      <h2>Film</h2>
      <label>
        Film style
        <select name="video_style">
          {styles.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
      </label>
      <label>
        Length
        <select name="duration" defaultValue="30">
          {[15, 30, 60].map((n) => (
            <option key={n} value={n}>
              {n} seconds
            </option>
          ))}
        </select>
      </label>
      <label>
        Format
        <select name="resolution">
          <option value="1920x1080">Landscape · 1920 × 1080</option>
          <option value="1080x1920">Vertical · 1080 × 1920</option>
          <option value="1080x1080">Square · 1080 × 1080</option>
        </select>
      </label>
      <label>
        Title
        <input
          name="title"
          maxLength={100}
          placeholder="Optional"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </label>
      <label>
        Subtitle
        <input
          name="subtitle"
          maxLength={100}
          placeholder={title.trim() ? "Optional" : "Add a title first"}
          disabled={!title.trim()}
        />
      </label>
      <label>
        Closing text
        <input name="closing" maxLength={100} placeholder="Optional" />
      </label>
      <p>Films have no sound. Rendering can take a few minutes.</p>
      <button className="primary" disabled={disabled}>
        <Film />
        Create film · MP4
      </button>
    </form>
  );
}
function Editor({
  photo,
  styles,
  url,
  save,
}: {
  photo: Photo;
  styles: string[];
  url: string;
  save: (data: unknown) => void;
}) {
  const [r, set] = useState(photo.recipe);
  const [loaded, loadedCount] = useState(0);
  const [failed, fail] = useState(false);
  const previewProps = {
    onLoad: () => loadedCount((n) => n + 1),
    onError: () => fail(true),
  };
  const [zoom, zoomTo] = useState(false);
  const [split, move] = useState(0);
  return (
    <>
      <div className="canvas">
        <div className="tools">
          <button aria-pressed={split === 100} onClick={() => move(100)}>
            Before
          </button>
          <button aria-pressed={split === 0} onClick={() => move(0)}>
            After
          </button>
          <button aria-pressed={zoom} onClick={() => zoomTo(!zoom)}>
            {zoom ? "Fit" : "100%"}
          </button>
          <button
            className="ml-auto"
            onClick={() => {
              set(photo.recipe);
              save({ reset: true });
            }}
          >
            <RotateCcw /> Reset
          </button>
          <button className="primary" onClick={() => save(r)}>
            Apply
          </button>
        </div>
        <div className={zoom ? "viewport magnified" : "viewport"}>
          <div
            className="compare"
            style={
              zoom
                ? {
                    width: Math.round(
                      photo.width *
                        Math.min(1, 1600 / Math.max(photo.width, photo.height)),
                    ),
                    height: Math.round(
                      photo.height *
                        Math.min(1, 1600 / Math.max(photo.width, photo.height)),
                    ),
                  }
                : undefined
            }
          >
            {failed ? (
              <p role="alert">Preview unavailable</p>
            ) : (
              loaded < 2 && <p role="status">Loading previews…</p>
            )}
            <img
              {...previewProps}
              src={url + "?variant=original"}
              alt="Before"
            />
            <img
              {...previewProps}
              style={{ clipPath: "inset(0 0 0 " + split + "%)" }}
              src={
                url +
                "?variant=edited&v=" +
                encodeURIComponent(JSON.stringify(photo.recipe))
              }
              alt="After"
            />
            {split > 0 && <i style={{ left: split + "%" }} />}
          </div>
        </div>
        <input
          aria-label="Comparison position"
          type="range"
          value={split}
          onChange={(e) => move(+e.target.value)}
        />
        <div className="flex justify-between">
          <span>Before</span>
          <span>After · Saved edits</span>
        </div>
      </div>
      <section className="adjust">
        <h3>
          <SlidersHorizontal /> Style
        </h3>
        <select
          aria-label="Style"
          value={r.style}
          onChange={(e) => set({ ...r, style: e.target.value })}
        >
          {styles.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <h3>Adjust</h3>
        {(["exposure", "contrast", "saturation", "warmth"] as const).map(
          (k) => (
            <label key={k}>
              {k} <output>{r[k].toFixed(2)}</output>
              <input
                type="range"
                min={k === "exposure" ? -2 : k === "warmth" ? -1 : 0}
                max={k === "warmth" ? 1 : 2}
                step=".01"
                value={r[k]}
                onChange={(e) => set({ ...r, [k]: +e.target.value })}
              />
            </label>
          ),
        )}
        <h3>Recipe</h3>
        <button className="primary" onClick={() => save(r)}>
          Apply edits
        </button>
        {photo.suggestion && (
          <details>
            <summary>Suggestion · {photo.suggestion.style}</summary>
            <p>
              {Object.entries(photo.suggestion)
                .map(([k, v]) => k + " " + v)
                .join(" · ")}
            </p>
            <button
              onClick={() => {
                set(photo.suggestion!);
                save({ accept: true });
              }}
            >
              Accept suggestion
            </button>
          </details>
        )}
        <button
          onClick={() => {
            set(photo.recipe);
            save({ reset: true });
          }}
        >
          Reset recipe
        </button>
      </section>
    </>
  );
}

function Filmstrip({
  photos,
  focus,
  path,
  link,
}: {
  photos: Photo[];
  focus: Photo;
  path: string;
  link: (photo: Photo) => string;
}) {
  const ref = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    ref.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [focus.id]);
  return (
    <div className="strip">
      {photos.map((f) => (
        <Link
          ref={focus === f ? ref : null}
          aria-current={focus === f}
          title={f.filename}
          key={f.id}
          to={link(f)}
        >
          <img
            loading="lazy"
            src={api + path + "/photos/" + f.id + "/thumbnail"}
            alt={f.filename}
          />
          {f.selected ? (
            <Check aria-label="Kept" />
          ) : f.metrics || f.override === false ? (
            <X aria-label="Rejected" />
          ) : null}
        </Link>
      ))}
    </div>
  );
}
function Inspector({
  photo,
  photos,
  path,
  show,
  override,
  disabled,
  children,
}: {
  photo: Photo;
  photos: Photo[];
  path: string;
  show: (id?: string) => void;
  override: (v: boolean) => void;
  disabled: boolean;
  children: React.ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [zoom, setZoom] = useState(false);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const index = photos.indexOf(photo);
  function step(n: number) {
    show(photos[(index + n + photos.length) % photos.length].id);
    setZoom(false);
  }
  return (
    <dialog
      ref={dialog}
      aria-label="Inspect original"
      onClose={() => show()}
      onKeyDown={(e) => {
        if (
          !disabled &&
          !e.metaKey &&
          !e.ctrlKey &&
          !e.altKey &&
          ["k", "r"].includes(e.key.toLowerCase())
        )
          override(e.key.toLowerCase() === "k");
        if (e.key === "ArrowLeft") step(-1);
        if (e.key === "ArrowRight") step(1);
      }}
    >
      <div className="bar">
        <button aria-label="Previous" onClick={() => step(-1)}>
          <ChevronLeft />
        </button>
        {index + 1} / {photos.length}
        <button aria-label="Next" onClick={() => step(1)}>
          <ChevronRight />
        </button>
        <span>{photo.filename}</span>
        <button onClick={() => setZoom(!zoom)}>{zoom ? "Fit" : "100%"}</button>
        <button aria-label="Close" onClick={() => show()}>
          <X />
        </button>
      </div>
      <div className={zoom ? "loupe zoom" : "loupe"}>
        <img
          key={photo.id}
          src={api + path + "/photos/" + photo.id + "/preview?variant=original"}
          alt={photo.filename}
        />
      </div>
      <div className="bar">
        <span>
          {photo.selected
            ? "Selected"
            : photo.metrics || photo.override === false
              ? "Rejected"
              : "Unrated"}{" "}
          {photo.metrics && Math.round(photo.metrics.quality * 100) + "%"}
        </span>
        {children}
      </div>
    </dialog>
  );
}

function DeleteProject({ project }: { project: Project }) {
  const ref = useRef<HTMLDialogElement>(null);
  const navigate = useNavigate();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  async function remove() {
    setPending(true);
    try {
      await request<void>("/projects/" + project.id, undefined, "DELETE");
      ref.current?.close();
      await navigate("/", { replace: true });
    } catch (e) {
      setError(String(e));
    } finally {
      setPending(false);
    }
  }
  return (
    <>
      <button
        className="delete"
        aria-label={"Delete " + project.name}
        onClick={() => ref.current?.showModal()}
      >
        <Trash2 />
      </button>
      <dialog
        ref={ref}
        className="confirm"
        aria-label="Delete project"
        onCancel={(e) => {
          if (pending) e.preventDefault();
        }}
      >
        <h2>Delete {project.name}?</h2>
        <p>
          This permanently removes the project, all {project.photo_count}{" "}
          originals and every export.
        </p>
        {error && <p role="alert">{error}</p>}
        <button disabled={pending} onClick={() => ref.current?.close()}>
          Cancel
        </button>
        <button disabled={pending} onClick={remove}>
          {pending ? "Deleting…" : "Delete project"}
        </button>
      </dialog>
    </>
  );
}
function ImportPreview({ file, remove }: { file: File; remove: () => void }) {
  const ref = useRef<HTMLImageElement>(null);
  useEffect(() => {
    const url = URL.createObjectURL(file);
    if (ref.current) ref.current.src = url;
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return (
    <button
      aria-label={"Remove " + file.name}
      title={"Remove " + file.name}
      onClick={remove}
    >
      <img ref={ref} alt="" loading="lazy" />
      <X />
      <span>{file.name}</span>
    </button>
  );
}

function Review({
  photo,
  photos,
  path,
  step,
  open,
  override,
  disabled,
  collapsed,
  collapse,
  children,
}: {
  photo: Photo;
  photos: Photo[];
  path: string;
  step: (photo: Photo) => void;
  open: () => void;
  override: (value: boolean) => void;
  disabled: boolean;
  collapsed: boolean;
  collapse: (value: boolean) => void;
  children: React.ReactNode;
}) {
  const index = photos.indexOf(photo);
  const [loaded, setLoaded] = useState("");
  const [failed, setFailed] = useState("");
  function change(n: number) {
    step(photos[(index + n + photos.length) % photos.length]);
  }
  useEffect(() => {
    function handle(e: KeyboardEvent) {
      if (
        disabled ||
        e.metaKey ||
        e.altKey ||
        e.ctrlKey ||
        e.defaultPrevented ||
        !(e.target instanceof HTMLElement) ||
        e.target.closest("input,textarea,select,[contenteditable],dialog")
      )
        return;
      const key = e.key.toLowerCase();
      if (key === "k" || key === "r") override(key === "k");
      else if (key === "arrowleft" || key === "arrowright")
        change(key === "arrowleft" ? -1 : 1);
      else if (key === " " && !e.target.closest("button,a")) open();
      else return;
      e.preventDefault();
    }
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  });
  return (
    <>
      <div className="canvas">
        <div className="tools">
          <button aria-label="Previous photo" onClick={() => change(-1)}>
            <ChevronLeft />
          </button>
          {index + 1} / {photos.length}
          <button aria-label="Next photo" onClick={() => change(1)}>
            <ChevronRight />
          </button>
          <span>{photo.filename}</span>
          <button aria-label="Preview" onClick={open}>
            <Maximize />
          </button>
          <button
            aria-label="Photo details"
            aria-expanded={!collapsed}
            onClick={() => collapse(!collapsed)}
          >
            <PanelRight />
          </button>
        </div>
        <button
          className="reviewImage"
          onClick={open}
          aria-label="Inspect original"
        >
          <img
            key={photo.id}
            src={
              api + path + "/photos/" + photo.id + "/preview?variant=original"
            }
            alt={photo.filename}
            onLoad={() => setLoaded(photo.id)}
            onError={() => setFailed(photo.id)}
          />
          {failed === photo.id ? (
            <span role="alert">Preview unavailable</span>
          ) : (
            loaded !== photo.id && <span role="status">Loading preview…</span>
          )}
        </button>
        <div className="decide">
          <span>
            {photo.selected
              ? "Selected"
              : photo.metrics || photo.override === false
                ? "Rejected"
                : "Unrated"}
          </span>
          {children}
        </div>
      </div>
      <section className="adjust">
        <h3>Photograph</h3>
        <strong>{photo.filename}</strong>
        <p>
          {photo.width} × {photo.height} px
        </p>
        {photo.captured_at && <p>{photo.captured_at.replace("T", " ")}</p>}
        <h3>Analysis</h3>
        {photo.metrics ? (
          <div>
            Quality <output>{Math.round(photo.metrics.quality * 100)}%</output>
          </div>
        ) : (
          <p>No scores yet</p>
        )}
        {photo.reasons.map((reason, i) => (
          <p key={i}>{reason}</p>
        ))}
        {photo.override !== null && <p>Manual selection</p>}
      </section>
    </>
  );
}
