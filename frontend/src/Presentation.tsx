import { useState } from "react";
import {
  ArrowDown,
  ArrowUpRight,
  ChevronsLeftRight,
  CopyCheck,
  SlidersHorizontal,
  Clapperboard,
  Plus,
} from "lucide-react";
import alps from "./assets/alps.png";
import "./presentation.css";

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
const questions = [
  [
    "What can I import?",
    "Bring up to 500 photos per shoot. Squid accepts JPEG, PNG and WebP files up to 25 MiB, plus supported camera RAW files up to 128 MiB.",
  ],
  [
    "Where do my photos go?",
    "Originals stay on the local server. Analysis, manual adjustments and exports work offline. If you opt into AI, Squid sends small previews and the relevant instructions to the configured provider.",
  ],
  [
    "Can I override the picks?",
    "Yes. Keep or reject any frame, including two shots from the same burst. You can compare edits, undo changes and return to the original at any time.",
  ],
  [
    "Which films can I make?",
    "Choose cinematic, energetic, minimal or documentary pacing. Export a landscape, vertical or square MP4 at 24 or 30 frames per second.",
  ],
];
function OpenStudio() {
  return (
    <a className="sq-open" href="/">
      Open Squid <ArrowUpRight />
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
        <span>Sample looks</span>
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
export function Component() {
  return (
    <div className="sq-site" id="top">
      <title>Squid · Event photography</title>
      <div className="sq-nav">
        <a className="sq-mark" href="#top">
          <img src="/favicon.svg" alt="" width="34" height="34" />
          Squid
        </a>
        <a href="#workflow">Workflow</a>
        <a href="#faq">FAQ</a>
        <OpenStudio />
      </div>
      <main>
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
              Pick your strongest frames, edit them with AI and turn the whole
              event into a short film.
            </p>
            <div className="sq-row">
              <OpenStudio />
              <a href="#workflow">
                How it works <ArrowDown />
              </a>
            </div>
          </div>
          <Sample />
        </section>
        <section id="workflow" className="sq-steps" aria-label="Workflow">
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
        <section id="faq" className="sq-faq">
          <div>
            <div className="sq-index">
              <i />
              FAQ
            </div>
            <h2>Before you start</h2>
          </div>
          <div>
            {questions.map(([q, a]) => (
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
      </main>
      <footer>
        <span>Squid &nbsp; / &nbsp; Codex Build Linz 2026</span>
        <OpenStudio />
      </footer>
    </div>
  );
}
