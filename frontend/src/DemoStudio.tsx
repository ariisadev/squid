import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Check, Download, Upload, X } from "lucide-react";
import alps from "./assets/alps.png";
import {
  download,
  inspect,
  shortlist,
  render,
  styles,
  type Frame,
  type Look,
} from "./demoProcessing";
import "./demo.css";

export function DemoStudio() {
  const [frames, setFrames] = useState<Frame[]>([]);
  const [index, focus] = useState(0);
  const [style, choose] = useState<Look>("Cinematic");
  const [brightness, adjust] = useState(0);
  const [busy, status] = useState("");
  const [error, warn] = useState("");
  const [before, compare] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const preview = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  const active = frames[index];
  const kept = frames.filter((f) => f.keep);
  async function load(files?: File[]) {
    if (busy || files?.length === 0) return;
    if (files && files.length > 30) {
      warn("Choose up to 30 photos for this browser demo.");
      return;
    }
    status("Opening photos…");
    warn("");
    try {
      if (!files) {
        const sample = await fetch(alps);
        if (!sample.ok) throw Error();
        const file = new File([await sample.blob()], "Alps.png", {
          type: "image/png",
        });
        files = [
          file,
          new File([file], "Alps copy.png", { type: "image/png" }),
        ];
      }
      const next: Frame[] = [];
      for (const [i, file] of files.entries()) {
        status("Analyzing " + (i + 1) + " / " + files.length);
        try {
          next.push(await inspect(file));
        } catch {
          continue;
        }
      }
      if (!next.length) throw Error();
      setFrames(shortlist(next));
      focus(0);
      compare(false);
      adjust(0);
      if (next.length < files.length)
        warn(
          "Skipped " +
            (files.length - next.length) +
            " unreadable or unsupported files.",
        );
    } catch {
      warn("Could not open the photos. Try a JPEG, PNG or WebP under 25 MB.");
    } finally {
      status("");
    }
  }
  function step(n: number) {
    focus((index + n + frames.length) % frames.length);
    compare(false);
  }
  function decide(keep: boolean) {
    if (!active || busy) return;
    setFrames(frames.map((f) => (f === active ? { ...f, keep } : f)));
    step(1);
  }
  useEffect(() => {
    if (!active) return;
    const target = preview.current!;
    let cancelled = false;
    target.replaceChildren();
    const timer = setTimeout(() => {
      render(active, before ? "Natural" : style, before ? 0 : brightness, 1280)
        .then((canvas) => {
          if (!cancelled) target.replaceChildren(canvas);
        })
        .catch(() => {
          if (!cancelled) warn("Preview unavailable for this photo.");
        });
    }, 45);
    return () => {
      clearTimeout(timer);
      cancelled = true;
    };
  }, [active, style, brightness, before]);
  useEffect(() => {
    strip.current
      ?.querySelector("[aria-current=true]")
      ?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [index]);
  useEffect(() => {
    function handle(e: KeyboardEvent) {
      if (
        !active ||
        busy ||
        e.repeat ||
        e.altKey ||
        e.ctrlKey ||
        e.metaKey ||
        e.target instanceof HTMLInputElement
      )
        return;
      const key = e.key.toLowerCase();
      if (key === "k" || key === "r") decide(key === "k");
      if (key === "arrowright" || key === "arrowleft")
        step(key === "arrowright" ? 1 : -1);
    }
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  });
  async function save() {
    warn("");
    try {
      await download(kept, style, brightness, status);
    } catch {
      warn("Could not create ZIP. Try a smaller set.");
    } finally {
      status("");
    }
  }
  return (
    <div className="sq-site demo">
      <title>Squid · Browser studio</title>
      <nav className="sq-nav">
        <a className="sq-mark" href="/">
          <img src="/favicon.svg" width="34" height="34" alt="" />
          Squid
        </a>
        <a href="https://github.com/holyarii/hackathonproj">
          Full studio <ArrowUpRight />
        </a>
      </nav>
      <main>
        <input
          hidden
          ref={input}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          multiple
          onChange={(e) => {
            load(Array.from(e.target.files ?? []));
            e.target.value = "";
          }}
        />
        {error && <p role="alert">{error}</p>}
        {busy && (
          <p className="demo-status" role="status">
            {busy}
          </p>
        )}
        {!active ? (
          <section
            className="sq-hero"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              load(Array.from(e.dataTransfer.files));
            }}
          >
            <div className="sq-intro">
              <div className="sq-index">
                <i />
                Browser demo
              </div>
              <h1>
                Choose your <em>keepers.</em>
              </h1>
              <p>
                Drop in up to 30 photos. Squid flags similar frames and exposure
                issues, then suggests a shortlist. Try a look on the whole set
                and download your picks.
              </p>
              <div className="sq-row">
                <button
                  className="sq-open"
                  onClick={() => input.current?.click()}
                  disabled={!!busy}
                >
                  <Upload /> Choose photos
                </button>
                <button onClick={() => load()} disabled={!!busy}>
                  Try sample photos
                </button>
              </div>
              <p className="demo-note">
                JPEG, PNG or WebP up to 25 MB each. Photos stay in this tab and
                disappear when you refresh.
              </p>
            </div>
            <figure>
              <img
                src={alps}
                alt="Snowy mountain range"
                className="demo-splash"
              />
              <figcaption className="sq-index">
                Sample shoot / Two copies for duplicate detection
              </figcaption>
            </figure>
          </section>
        ) : (
          <>
            <section className="demo-head">
              <div className="sq-index">
                <i />
                Browser demo
              </div>
              <strong aria-live="polite">
                {kept.length} of {frames.length} kept
              </strong>
              <button
                disabled={!!busy}
                onClick={() => {
                  setFrames([]);
                  focus(0);
                  warn("");
                }}
              >
                New set
              </button>
            </section>
            <div className="demo-work">
              <div className="demo-view">
                <div
                  className="demo-image"
                  ref={preview}
                  role="img"
                  aria-label={active.file.name}
                />
                <div className="demo-decide">
                  <span>
                    {index + 1} / {frames.length}
                  </span>
                  <button
                    aria-pressed={active.keep}
                    onClick={() => decide(true)}
                    disabled={!!busy}
                  >
                    <Check />
                    Keep (K)
                  </button>
                  <button
                    aria-pressed={!active.keep}
                    onClick={() => decide(false)}
                    disabled={!!busy}
                  >
                    <X />
                    Reject (R)
                  </button>
                </div>
                <div className="demo-strip" ref={strip}>
                  {frames.map((f, i) => (
                    <button
                      key={i}
                      aria-current={index === i}
                      aria-label={
                        f.file.name + (f.keep ? " kept" : " rejected")
                      }
                      onClick={() => {
                        focus(i);
                        compare(false);
                      }}
                    >
                      <img src={f.thumb} alt="" />
                      {f.keep ? <Check /> : <X />}
                    </button>
                  ))}
                </div>
              </div>
              <div className="demo-controls">
                <strong>{active.file.name}</strong>
                <p>
                  {active.duplicate
                    ? "Possible duplicate"
                    : active.light < 18
                      ? "Very dark frame"
                      : active.light > 242
                        ? "Very bright frame"
                        : "Distinct frame"}
                </p>
                <h2>Batch edit</h2>
                <div className="demo-looks">
                  {styles.map((name) => (
                    <button
                      key={name}
                      aria-pressed={name === style}
                      disabled={!!busy}
                      onClick={() => {
                        choose(name);
                        compare(false);
                      }}
                    >
                      {name}
                    </button>
                  ))}
                </div>
                <label>
                  Exposure <output>{(brightness / 100).toFixed(2)} EV</output>
                  <input
                    type="range"
                    min="-100"
                    max="100"
                    step="5"
                    disabled={!!busy}
                    value={brightness}
                    onChange={(e) => {
                      adjust(Number(e.target.value));
                      compare(false);
                    }}
                  />
                </label>
                <button aria-pressed={before} onClick={() => compare(!before)}>
                  {before ? "Show edit" : "Show original"}
                </button>
                <p>
                  The look and exposure apply to all kept photos. ZIP includes
                  JPEGs up to 2048 px on the long edge.
                </p>
                <button
                  className="sq-open"
                  disabled={!kept.length || !!busy}
                  onClick={save}
                >
                  <Download />
                  Download ZIP ({kept.length})
                </button>
              </div>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
