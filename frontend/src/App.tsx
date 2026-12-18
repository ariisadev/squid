import { memo, useEffect, useState, useRef } from "react";
import {
  createBrowserRouter,
  type RouteObject,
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
  FolderOpen,
  RotateCcw,
} from "lucide-react";

import {
  api,
  origin,
  request,
  type Health,
  type Job,
  type Project,
  type Photo,
} from "./api";
import { Editor } from "./Editor";
import { draftPending, remember, recall, clearProject } from "./drafts";
import { Delivery } from "./Delivery";
import { pan } from "./pan";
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
            Squid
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
const router = createBrowserRouter([
  ...["/present", "/present/workflow", "/present/faq"].map(
    (path): RouteObject => ({
      path,
      lazy: () => import("./Presentation"),
      hydrateFallbackElement: <main>Loading Squid…</main>,
    }),
  ),
  ...["/", "/:page", "/shoot/:id/:page"].map((path): RouteObject => ({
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
]);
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
  const lock = useRef(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [name, setName] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [grid, toggleGrid] = useState(() => recall(path + "/grid") === "true");
  const [collapsed, collapse] = useState(
    () => recall(path + "/collapsed/" + page) === "true",
  );
  const [inspect, show] = useState<string>();
  const [filter, setFilter] = useState(() => recall(path + "/filter") || "All");
  const [job, setJob] = useState(jobs.find(active));
  const [projectPath, setPath] = useState(project ? path : "");
  const [uploaded, setUploaded] = useState(photos.length);
  const [items, setItems] = useState<Photo[]>(photos);
  const [drag, setDrag] = useState(false);
  const selected = items.filter((f) => f.selected);
  const root = "/shoot/" + project?.id + "/";
  const link = (f: Photo) => root + "edit?photo=" + encodeURIComponent(f.id);
  const photoId = new URLSearchParams(useLocation().search).get("photo");
  const initialPhoto =
    recall(path + "/focus") || photos.find((f) => f.selected)?.id;
  useEffect(() => {
    if (!project) return;
    remember(path + "/filter", filter);
    remember(path + "/grid", String(grid));
    remember(path + "/collapsed/" + page, String(collapsed));
    if (photoId) remember(path + "/focus", photoId);
  }, [project, path, page, filter, grid, collapsed, photoId]);
  const focus =
    items.find((f) => f.id === (photoId ?? initialPhoto)) || items[0];
  async function run(label: string, fn: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(label);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(String(e));
    } finally {
      lock.current = false;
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
        if (active(next)) setJob(next);
        else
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
      next.some((f) =>
        /\.(dng|cr2|cr3|nef|nrw|arw|raf|orf|rw2|pef|srw|raw|3fr|rwl|iiq)$/i.test(
          f.name,
        )
          ? f.size > 128 * 1024 ** 2
          : f.size > 25 * 1024 ** 2 || !/^image\/(jpeg|webp|png)$/.test(f.type),
      )
    )
      return setError(
        "Use JPEG, PNG or WebP up to 25 MiB or camera RAW up to 128 MiB. Maximum 500 photos.",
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
  function decide(f: Photo, selected: boolean | null) {
    return run("Saving", async () => {
      const start = window.location.href;
      const updated = await request<Photo>(
        path + "/photos/" + f.id + "/selection",
        { selected },
        "PATCH",
      );
      setItems((old) => old.map((x) => (x.id === f.id ? updated : x)));
      if (selected === null || start !== window.location.href) return;
      if (page === "cull" && grid && !current) return;

      // Use the order before saving, since a decision may remove this frame from the filter.
      const list = page === "edit" ? items : visible;
      const index = list.indexOf(f);
      if (index < 0) return;
      if (list.length === 1) {
        if (current && !matchesFilter(updated)) show(undefined);
        return;
      }
      const next = list[(index + 1) % list.length];
      if (current) show((id) => (id === f.id ? next.id : id));
      else
        await navigate(page === "edit" ? link(next) : reviewLink(next), {
          replace: true,
        });
    });
  }
  function selection(f: Photo) {
    return (
      <div className="flags">
        <button
          aria-label="Keep"
          aria-pressed={f.override === true}
          onClick={() => decide(f, true)}
        >
          <Check />
        </button>
        <button
          aria-label="Reject"
          aria-pressed={f.override === false}
          onClick={() => decide(f, false)}
        >
          <X />
        </button>
        {f.override !== null && (
          <button
            title="Restore recommendation"
            onClick={() => decide(f, null)}
          >
            <RotateCcw />
          </button>
        )}
      </div>
    );
  }
  const current = items.find((f) => f.id === inspect);
  function matchesFilter(f: Photo) {
    return (
      filter === "All" ||
      (filter === "Selected"
        ? f.selected
        : !f.selected && (f.metrics || f.override === false))
    );
  }
  const visible = items.filter(matchesFilter);
  const review =
    visible.find((f) => f.id === (photoId || initialPhoto)) || visible[0];
  const reviewLink = (f: Photo) =>
    root + "cull?photo=" + encodeURIComponent(f.id);
  const latest = job || jobs[0];
  const pending =
    page === "export" ? selected.filter((f) => draftPending(path, f)) : [];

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
          latest.status === "failed" ||
          latest.status === "cancelled" ||
          latest.warnings.length > 0) && (
          <p role="status">
            {latest.error ||
              (latest.status === "cancelled"
                ? "Job cancelled"
                : latest.status === "failed"
                  ? "Job failed"
                  : "")}{" "}
            {latest.warnings.join(" ")}
          </p>
        )}
      {!working &&
        latest?.status === "succeeded" &&
        !latest.download_url &&
        latest.kind === "analysis" &&
        page === "cull" &&
        items.every((i) => i.metrics) && (
          <p className="complete" role="status">
            <Check /> Analysis complete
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
              {job.kind} · {job.status} · {job.stage}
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
              <p>Camera RAW · 128 MiB and 64 MP each</p>
              <input
                className="sr-only"
                aria-label="Browse photos"
                type="file"
                multiple
                accept="image/jpeg,image/png,image/webp,.dng,.cr2,.cr3,.nef,.nrw,.arw,.raf,.orf,.rw2,.pef,.srw,.raw,.3fr,.rwl,.iiq"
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
              remember(path + "/mode", String(d.mode));
              run("Starting analysis", async () =>
                setJob(
                  await request<Job>(path + "/analyze", {
                    ...d,
                    target_count: Number(d.target_count) || null,
                    allow_ai: !!d.allow_ai,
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
              <input type="checkbox" name="allow_ai" disabled={!health.ai} />{" "}
              {health.ai
                ? "Allow " +
                  health.provider +
                  " to receive up to 12 thumbnails, preferences and shoot settings for this analysis."
                : "AI unavailable · Analysis runs locally"}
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
                  override={(v) => decide(review, v)}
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
                override={(v) => decide(current, v)}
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
                key={focus.id}
                photo={focus}
                styles={health.styles}
                path={path}
                ai={health.ai}
                provider={health.provider}
                selected={selected}
                update={(changed) =>
                  setItems((prev) =>
                    prev.map((f) => changed.find((x) => x.id === f.id) ?? f),
                  )
                }
              />
              <Filmstrip photos={items} focus={focus} path={path} link={link} />
            </div>
          </>
        ) : (
          <Delivery
            path={path}
            jobs={jobs}
            video={health.video}
            styles={health.video_styles}
            selected={selected}
            pending={pending}
            begin={(fn) =>
              run("Preparing export", async () => setJob(await fn()))
            }
          />
        )}
      </fieldset>
    </>
  );
}
const Thumbnail = memo(function Thumbnail({
  photo,
  path,
  href,
  current,
}: {
  photo: Photo;
  path: string;
  href: string;
  current: boolean;
}) {
  return (
    <a
      href={href}
      aria-current={current}
      tabIndex={current ? 0 : -1}
      title={photo.filename}
    >
      <img
        loading="lazy"
        decoding="async"
        src={api + path + "/photos/" + photo.id + "/thumbnail"}
        alt={photo.filename}
      />
      {photo.selected ? (
        <Check aria-label="Kept" />
      ) : photo.metrics || photo.override === false ? (
        <X aria-label="Rejected" />
      ) : null}
    </a>
  );
});
const Filmstrip = memo(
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
    const ref = useRef<HTMLDivElement>(null);
    const navigate = useNavigate();
    useEffect(() => {
      const strip = ref.current;
      const active = strip?.querySelector<HTMLAnchorElement>(
        "[aria-current=true]",
      );
      if (!strip || !active) return;
      const bounds = strip.getBoundingClientRect(),
        item = active.getBoundingClientRect();
      if (item.left < bounds.left)
        strip.scrollLeft += item.left - bounds.left - 10;
      else if (item.right > bounds.right)
        strip.scrollLeft += item.right - bounds.right + 10;
      if (strip.contains(document.activeElement))
        active.focus({ preventScroll: true });
    }, [focus.id, photos]);
    return (
      <div
        ref={ref}
        className="strip"
        role="navigation"
        aria-label="Photo filmstrip"
        onClick={(e) => {
          if (
            e.button ||
            e.metaKey ||
            e.ctrlKey ||
            e.altKey ||
            e.shiftKey ||
            !(e.target instanceof Element)
          )
            return;
          const a = e.target.closest("a");
          if (!a) return;
          e.preventDefault();
          if (a.getAttribute("aria-current") !== "true")
            navigate(a.pathname + a.search);
        }}
        onKeyDown={(e) => {
          if (e.metaKey || e.ctrlKey || e.altKey) return;
          const index = photos.indexOf(focus);
          const next = (
            {
              ArrowLeft: index - 1,
              ArrowRight: index + 1,
              Home: 0,
              End: photos.length - 1,
            } as Record<string, number>
          )[e.key];
          if (next === undefined) return;
          e.preventDefault();
          if (photos[next] && next !== index)
            navigate(link(photos[next]), { replace: true });
        }}
      >
        {photos.map((f) => (
          <Thumbnail
            key={f.id}
            photo={f}
            href={link(f)}
            path={path}
            current={focus === f}
          />
        ))}
      </div>
    );
  },
  (a, b) => a.photos === b.photos && a.focus === b.focus && a.path === b.path,
);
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
  useEffect(() => {
    // Saving disables the clicked button, so return keyboard control to the preview.
    dialog.current?.focus({ preventScroll: true });
  }, [photo.id, disabled]);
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
          !e.repeat &&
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
      <div
        className={zoom ? "loupe zoom" : "loupe"}
        onPointerDown={zoom ? pan : undefined}
      >
        <img
          key={photo.id}
          src={
            api +
            path +
            "/photos/" +
            photo.id +
            "/preview?variant=original&full=" +
            zoom
          }
          draggable={false}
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
      clearProject("/projects/" + project.id);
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
      if (key === "k" || key === "r") {
        if (!e.repeat) override(key === "k");
      } else if (key === "arrowleft" || key === "arrowright")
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
