import { Navigate, useLocation } from "react-router-dom";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  ChevronsLeftRight,
  CopyCheck,
  SlidersHorizontal,
  Clapperboard,
  Plus,
} from "lucide-react";
import alps from "./assets/alps.png";
import "./presentation.css";

const demo = import.meta.env.MODE === "demo";
const looks = [
  ["Cinematic", "sepia(.26) saturate(.85) contrast(1.13) brightness(1.04)"],
  ["Monochrome", "grayscale(1) contrast(1.17)"],
  ["Vibrant", "saturate(1.65) contrast(1.1) brightness(1.06)"],
] as const;
const steps = [
  {
    icon: CopyCheck,
    name: "Cull",
    text: "Squid groups duplicates and bursts, then suggests a shortlist. Keep or reject any frame.",
  },
  {
    icon: SlidersHorizontal,
    name: "Edit",
    text: "Ask for warmer shadows or adjust the sliders yourself. Review the change on one photo, then apply the grade to the set.",
  },
  {
    icon: Clapperboard,
    name: "Deliver",
    text: "Download full-resolution JPEGs or turn your selection into a 15, 30 or 60-second film with titles and your own music.",
  },
];
const guide = [
  [
    "Import your shoot",
    "Choose New Shoot, give the event a name and drop in your photos. Mix supported RAW files with JPEGs from a second camera in the same shoot.",
    "Start with a short burst and a few wide shots to see how Squid handles similar frames.",
  ],
  [
    "Choose your frames",
    "Start analysis to group duplicates and bursts. In Review, check the suggested picks and bring back any moments you want to keep.",
    "Use the arrow keys to browse. Press K to keep a frame or R to reject it.",
  ],
  [
    "Set the look",
    "Pick a representative photo and adjust its exposure and color. With AI enabled, try asking for warmer skin tones and softer highlights. Compare the result before sharing the grade across your selection.",
    "Hold B to see the original while editing. Check a bright frame and a dark one before applying the same look to both.",
  ],
  [
    "Export the story",
    "Download a ZIP of full-resolution JPEGs or create an MP4. Choose the length, aspect ratio and pacing, then add a title and your own soundtrack.",
    "Try 15 seconds in vertical format for a phone, or 60 seconds in landscape for a screening.",
  ],
];
const questions = [
  {
    topic: "Getting started",
    items: [
      [
        "What can I import?",
        "Bring up to 500 photos per shoot. Squid accepts JPEG, PNG and WebP files up to 25 MiB each, plus supported camera RAW files up to 128 MiB each.",
      ],
      [
        "How does Squid handle RAW files?",
        "Squid develops a working copy using the camera’s white balance. Supported formats include DNG, NEF, ARW, CR2 and CR3. Compatibility depends on your camera model.",
      ],
      [
        "Can I work without AI?",
        "Yes. You can analyze a shoot, review picks, edit manually and export with the local server running offline.",
      ],
    ],
  },
  {
    topic: "Picks & edits",
    items: [
      [
        "Does Squid spot duplicates?",
        "Squid groups identical files, visually similar photos and bursts. You can keep multiple frames from a group or reject the suggested pick.",
      ],
      [
        "Will my originals change?",
        "Your original files stay untouched. Squid saves adjustments separately and renders them into your exports.",
      ],
      [
        "What does the AI provider receive?",
        "When you opt into AI analysis, Squid sends up to 12 small previews and shoot settings. For an edit request it sends a preview, your instructions, current adjustments and recent edit conversation.",
      ],
      [
        "Can I reuse an edit?",
        "Yes. Apply the tone and color adjustments from one photo to your selection. Check individual frames afterward for changes in lighting.",
      ],
    ],
  },
  {
    topic: "Delivery",
    items: [
      [
        "How do I deliver stills?",
        "Download the selected images together as a ZIP of full-resolution JPEGs. Squid removes metadata from the exported photos.",
      ],
      [
        "Which films can I make?",
        "Choose cinematic, energetic, minimal or documentary pacing for a 15, 30 or 60-second MP4. Landscape, vertical and square formats are available at 24 or 30 frames per second.",
      ],
      [
        "Can I add a soundtrack?",
        "Yes. Choose an MP3, WAV, FLAC, OGG or M4A file you have permission to use. It must be at least one second long and no larger than 40 MiB.",
      ],
    ],
  },
];
function OpenStudio() {
  return (
    <a className="sq-open" href={demo ? "/studio" : "/"}>
      {demo ? "Try Squid" : "Open Squid"} <ArrowUpRight />
    </a>
  );
}
function Sample() {
  const [split, move] = useState(39);
  const [active, choose] = useState(1);
  return (
    <figure className="sq-sample">
      <div className="sq-photo">
        <img
          src={alps}
          alt="Snow-covered ridges in the Alps"
          draggable={false}
          fetchPriority="high"
        />
        <img
          src={alps}
          alt=""
          draggable={false}
          style={{
            clipPath: "inset(0 0 0 " + split + "%)",
            filter: looks[active][1],
          }}
        />
        <div className="sq-tags">
          <span>Original</span>
          <span>{looks[active][0]}</span>
        </div>
        <input
          type="range"
          min={0}
          max={100}
          value={split}
          aria-label="Compare original and sample look"
          aria-valuetext={split + "% original"}
          onChange={(e) => move(Number(e.target.value))}
        />
        <div className="sq-line" style={{ left: split + "%" }}>
          <ChevronsLeftRight />
        </div>
      </div>
      <figcaption>
        <span>Drag to compare</span>
        <div>
          {looks.map(([name], i) => (
            <button
              key={name}
              aria-pressed={i === active}
              onClick={() => choose(i)}
            >
              {name}
            </button>
          ))}
        </div>
      </figcaption>
    </figure>
  );
}

const formats = [
  ["Landscape", "16:9", "1920 × 1080"],
  ["Vertical", "9:16", "1080 × 1920"],
  ["Square", "1:1", "1080 × 1080"],
] as const;
function FormatPreview() {
  const [selected, setSelected] = useState(0);
  const [name, ratio, size] = formats[selected];
  return (
    <section className="sq-formats">
      <figure>
        <div className="sq-frame">
          <img
            src={alps}
            alt="Sample framing of the Alps"
            loading="lazy"
            style={{ aspectRatio: ratio.replace(":", "/") }}
          />
        </div>
        <figcaption className="sq-index" aria-live="polite">
          {name} / {size} px
        </figcaption>
      </figure>
      <div>
        <div className="sq-index">
          <i />
          Film formats
        </div>
        <h2>
          One shoot.
          <br />
          <em>Three frames.</em>
        </h2>
        <p>
          Try a wide frame for the big screen, a vertical cut for stories or a
          square for the feed. Switch formats to preview the framing.
        </p>
        <div className="sq-switch" role="group" aria-label="Sample film format">
          {formats.map(([label, aspect], index) => (
            <button
              key={label}
              aria-label={label + " " + aspect}
              aria-pressed={selected === index}
              onClick={() => setSelected(index)}
            >
              {aspect}
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
function Home() {
  return (
    <>
      <section className="sq-hero">
        <div className="sq-intro">
          <div className="sq-index">
            <i />
            Event photography
          </div>
          <h1>
            From shoot
            <br />
            to <em>story.</em>
          </h1>
          <p>
            {demo
              ? "Try automatic photo selection and batch editing in your browser. Your photos stay on this device."
              : "Pick your strongest frames, edit them with AI and turn the whole event into a short film."}
          </p>
          <div className="sq-row">
            <OpenStudio />
            <a href="/present/workflow">
              How it works <ArrowRight />
            </a>
          </div>
        </div>
        <Sample />
      </section>
      {demo && (
        <div className="sq-index sq-full">
          <i />
          Inside the full studio
        </div>
      )}
      <section className="sq-steps" aria-label="Studio features">
        {steps.map(({ icon: Icon, name, text }, i) => (
          <article key={name}>
            <div className="sq-index">
              <Icon />0{i + 1}
            </div>
            <h2>{name}</h2>
            <p>{text}</p>
          </article>
        ))}
      </section>
      <FormatPreview />
      <section className="sq-band">
        <div>
          <div className="sq-index">
            <i />
            Your library
          </div>
          <h2>Keep your originals intact.</h2>
        </div>
        <div>
          <p>
            Review and edit on your local server. Squid keeps adjustments
            separate from your photos. If you choose AI assistance, small
            previews go to the configured provider.
          </p>
          <a href="/present/faq">
            Read the FAQ <ArrowRight />
          </a>
        </div>
      </section>
    </>
  );
}

function Workflow() {
  return (
    <>
      <section className="sq-hero">
        <div className="sq-intro">
          <div className="sq-index">
            <i />
            Workflow
          </div>
          <h1>
            Your first
            <br />
            <em>shoot.</em>
          </h1>
          <p>
            Follow a shoot from import to delivery. Try a sample look and drag
            the slider to compare it with the original.
          </p>
        </div>
        <Sample />
      </section>
      {guide.map(([title, text, tip], i) => (
        <section key={title} className="sq-band">
          <div>
            <div className="sq-index">Step 0{i + 1} / 04</div>
            <h2>{title}</h2>
          </div>
          <div>
            <p>{text}</p>
            <p className="sq-tip">{tip}</p>
          </div>
        </section>
      ))}
      <a className="sq-next" href="/present/faq">
        Browse the FAQ <ArrowRight />
      </a>
    </>
  );
}

function FAQ() {
  return (
    <>
      <div className="sq-lead">
        <div className="sq-index">
          <i />
          FAQ
        </div>
        <h1>
          Common <em>questions.</em>
        </h1>
      </div>
      {questions.map(({ topic, items }, index) => (
        <section key={topic} className="sq-band sq-faq">
          <div>
            <div className="sq-index">0{index + 1}</div>
            <h2>{topic}</h2>
          </div>
          <div>
            {items.map(([q, a]) => (
              <details key={q}>
                <summary>
                  {q}
                  <Plus />
                </summary>
                <p>{a}</p>
              </details>
            ))}
          </div>
        </section>
      ))}
      <a className="sq-next" href="/present/workflow">
        Explore the workflow <ArrowRight />
      </a>
    </>
  );
}

export function Component() {
  const { pathname, hash } = useLocation();
  const path = pathname.replace(/\/$/, "").toLowerCase();
  const workflow = path === "/present/workflow";
  const faq = path === "/present/faq";
  const title = workflow ? "Workflow" : faq ? "FAQ" : "Event photography";
  useEffect(() => {
    const previous = document.title;
    document.title = "Squid · " + title;
    window.scrollTo(0, 0);
    return () => {
      document.title = previous;
    };
  }, [title]);
  if (path === "/present" && (hash === "#workflow" || hash === "#faq")) {
    return <Navigate replace to={"/present/" + hash.slice(1)} />;
  }
  return (
    <div className="sq-site">
      <nav className="sq-nav" aria-label="Squid">
        <a className="sq-mark" href="/present/" aria-label="Squid home">
          <img src="/favicon.svg" alt="" width="34" height="34" />
          Squid
        </a>
        <a
          href="/present/workflow"
          aria-current={workflow ? "page" : undefined}
        >
          Workflow
        </a>
        <a href="/present/faq" aria-current={faq ? "page" : undefined}>
          FAQ
        </a>
        <OpenStudio />
      </nav>
      {demo && (
        <div className="sq-version">
          The browser demo includes sorting, batch looks and JPEG export.{" "}
          <a href="https://github.com/holyarii/hackathonproj">
            Get the full studio for AI, RAW and film tools <ArrowUpRight />
          </a>
        </div>
      )}
      <main>{workflow ? <Workflow /> : faq ? <FAQ /> : <Home />}</main>
      <footer>
        <span>Squid &nbsp; / &nbsp; Codex Build Linz 2026</span>
        <OpenStudio />
      </footer>
    </div>
  );
}
