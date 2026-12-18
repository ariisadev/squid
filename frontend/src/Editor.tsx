import { useEffect, useRef, useState } from "react";
import { useBlocker } from "react-router-dom";
import {
  Undo2,
  Redo2,
  RotateCcw,
  SlidersHorizontal,
  MessageSquare,
} from "lucide-react";
import { api, request, type Photo, type Recipe } from "./api";
import { Compare } from "./preview";
import {
  readDraft,
  storeDraft,
  draftPending,
  recall,
  remember,
  equal,
  type Draft,
  type Grade,
} from "./drafts";

type Props = {
  photo: Photo;
  path: string;
  styles: string[];
  ai: boolean;
  provider: string;
  selected: Photo[];
  update: (changes: Photo[]) => void;
};
type Reply = Photo & {
  proposed_recipe: Recipe;
  explanation: string;
  grade: Grade | null;
  applied: boolean;
  affected: number;
};
const groups = [
  [
    "Light",
    ["exposure", "contrast", "highlights", "shadows", "whites", "blacks"],
  ],
  [
    "Color",
    ["saturation", "warmth", "tint", "shadow_warmth", "highlight_warmth"],
  ],
  ["Detail", ["sharpness", "denoise"]],
] as const;
const frame = { left: 0, top: 0, right: 1, bottom: 1 };

export function Editor({
  photo,
  path,
  styles,
  ai,
  provider,
  selected,
  update,
}: Props) {
  const [draft, setDraft] = useState(() => readDraft(path, photo));
  const [rendered, setRendered] = useState<Recipe>();
  const [storageOK, persisted] = useState(true);
  const [busy, working] = useState(false);
  const [error, warn] = useState("");
  const [message, setMessage] = useState("");
  const promptKey = path + "/instruction/" + photo.id;
  const [text, setText] = useState(() => recall(promptKey) ?? "");
  function write(value: string) {
    setText(value);
    remember(promptKey, value);
  }
  const [batch, group] = useState(false);
  const [consent, allow] = useState(false);
  const [mode, setMode] = useState(() => recall(path + "/mode") || "assisted");
  const drag = useRef(false);
  const blocked = useBlocker(busy);
  const url = path + "/photos/" + photo.id;
  const r = draft.now;
  const dirty = !equal(r, draft.base);
  const conflict = !equal(photo.recipe, draft.base);
  useEffect(() => {
    if (!busy && blocked.state === "blocked") blocked.reset();
  }, [blocked, busy]);
  useEffect(() => {
    if (!busy) return;
    function prevent(e: BeforeUnloadEvent) {
      e.preventDefault();
      e.returnValue = true;
    }
    window.addEventListener("beforeunload", prevent);
    return () => window.removeEventListener("beforeunload", prevent);
  }, [busy]);
  function commit(d: Draft) {
    setDraft(d);
    persisted(storeDraft(path, photo.id, d));
  }
  function changed(next: Recipe, replace = false): Draft {
    return {
      ...draft,
      now: next,
      past: replace ? draft.past : [...draft.past.slice(-23), r],
      future: [],
      grade: undefined,
      proposed: false,
    };
  }
  function adjust(changes: Partial<Recipe>) {
    const next = { ...r, ...changes };
    if (equal(next, r)) return;
    commit(changed(next, drag.current));
    setMessage("");
    warn("");
  }
  function travel(undo: boolean) {
    const from = undo ? draft.past : draft.future;
    if (!from.length) return;
    commit({
      ...draft,
      grade: undefined,
      proposed: false,
      now: from.at(-1)!,
      past: undo ? from.slice(0, -1) : [...draft.past, r],
      future: undo ? [...draft.future, r] : from.slice(0, -1),
    });
    setMessage("");
    warn("");
  }
  async function run(action: () => Promise<void>) {
    working(true);
    warn("");
    setMessage("");
    try {
      await action();
    } catch (e) {
      warn(e instanceof Error ? e.message : "Could not save your changes.");
    } finally {
      working(false);
    }
  }
  function ensureBatch() {
    if (
      !photo.selected ||
      selected.some((f) => f.id !== photo.id && draftPending(path, f))
    )
      throw Error(
        "Select the reference photo and save or discard other selected drafts before grading the set.",
      );
  }
  function save() {
    run(async () => {
      let result: Photo[];
      if (draft.grade) {
        ensureBatch();
        result = await request<Photo[]>(path + "/grade", draft.grade, "PATCH");
      } else {
        result = [
          await request<Photo>(
            url + "/recipe",
            { ...r, expected: draft.base },
            "PATCH",
          ),
        ];
      }
      const saved = result.find((p) => p.id === photo.id)!;
      commit({
        ...draft,
        now: saved.recipe,
        base: saved.recipe,
        grade: undefined,
        proposed: false,
      });
      update(result);
      setMessage(
        result.length > 1
          ? "Grade applied to " + result.length + " photos."
          : "Edits saved.",
      );
    });
  }
  function ask() {
    if (!text.trim() || !consent || !ai) return;
    allow(false);
    run(async () => {
      if (batch) {
        ensureBatch();
        if (dirty)
          throw Error(
            "Apply or discard this draft before starting a group grade.",
          );
      }
      const instruction = text.trim();
      const reply = await request<Reply>(url + "/instruct", {
        instruction,
        history: draft.history.slice(-4),
        recipe: r,
        expected: draft.base,
        allow_ai: true,
        mode,
        batch,
      });
      const d = changed(reply.proposed_recipe);
      d.history = [
        ...draft.history.slice(-5),
        { instruction, explanation: reply.explanation },
      ];
      d.proposed = !reply.applied;
      if (reply.applied) {
        d.base = reply.recipe;
        if (batch && reply.grade) {
          update(
            selected.map((f) => ({
              ...f,
              recipe: { ...f.recipe, ...reply.grade!.adjustments },
            })),
          );
        } else update([reply]);
      } else d.grade = reply.grade ?? undefined;
      commit(d);
      write("");
      setMessage(
        reply.applied
          ? "Saved edits to " + reply.affected + " photo(s)."
          : "Previewing proposal. Apply to save, or undo to reject.",
      );
    });
  }
  const [held, hold] = useState(false);
  useEffect(() => {
    function down(e: KeyboardEvent) {
      if (
        !(e.target instanceof HTMLElement) ||
        e.target.closest(
          "textarea,select,input:not([type=range]),[contenteditable]",
        )
      )
        return;
      if (e.key.toLowerCase() === "b" && !e.ctrlKey && !e.metaKey && !e.altKey)
        hold(true);
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "z" &&
        !busy &&
        !drag.current
      ) {
        e.preventDefault();
        travel(!e.shiftKey);
      }
    }
    function up(e: KeyboardEvent) {
      if (e.key.toLowerCase() === "b") hold(false);
    }
    function blur() {
      hold(false);
    }
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", blur);
    };
  });
  function slider(k: Exclude<keyof Recipe, "crop" | "style" | "rotation">) {
    const min = ["contrast", "saturation", "sharpness", "denoise"].includes(k)
      ? 0
      : k === "exposure"
        ? -2
        : k === "straighten"
          ? -15
          : -1;
    const max =
      k === "straighten"
        ? 15
        : ["contrast", "saturation", "exposure"].includes(k)
          ? 2
          : 1;
    const label = k === "warmth" ? "temperature" : k.replace("_", " ");
    return (
      <label key={k}>
        {label}
        <output>{r[k].toFixed(2)}</output>
        <input
          type="range"
          aria-label={label}
          min={min}
          max={max}
          step={k === "straighten" ? 0.1 : 0.01}
          value={r[k]}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            drag.current = false;
          }}
          onLostPointerCapture={() => {
            drag.current = false;
          }}
          onPointerUp={() => {
            drag.current = false;
          }}
          onChange={(e) => {
            adjust({ [k]: Number(e.target.value) });
            drag.current = e.target.matches(":active");
          }}
        />
      </label>
    );
  }
  const crop = r.crop || frame;
  return (
    <>
      <div className="canvas">
        <Compare
          url={api + url + "/preview"}
          recipe={r}
          dirty={dirty}
          onRendered={setRendered}
          held={held}
        />
      </div>
      <section className="adjust editorPanel">
        <div className="editActions">
          <button
            title="Undo"
            aria-label="Undo"
            disabled={!draft.past.length || busy}
            onClick={() => travel(true)}
          >
            <Undo2 />
          </button>
          <button
            title="Redo"
            aria-label="Redo"
            disabled={!draft.future.length || busy}
            onClick={() => travel(false)}
          >
            <Redo2 />
          </button>
          <button
            title="Discard draft"
            disabled={!dirty || busy}
            onClick={() => {
              commit({ ...changed(photo.recipe), base: photo.recipe });
              warn("");
              setMessage("");
            }}
          >
            <RotateCcw /> Reset
          </button>
          <button
            className="primary"
            disabled={
              !dirty || busy || conflict || (!!draft.proposed && rendered !== r)
            }
            onClick={save}
          >
            {draft.grade ? "Apply set" : "Apply"}
          </button>
        </div>
        {!storageOK && (
          <p role="alert">
            Browser storage unavailable. Save before closing this tab.
          </p>
        )}
        {conflict && (
          <p role="alert">
            Saved edits changed. Reset to the new saved version or{" "}
            <button
              onClick={() =>
                commit({ ...draft, base: photo.recipe, grade: undefined })
              }
            >
              Keep draft for this photo
            </button>
          </p>
        )}
        {error && <p role="alert">{error}</p>}
        {(busy || message || blocked.state === "blocked") && (
          <p role="status">
            {busy ? "Working… Stay here until the request finishes." : message}
          </p>
        )}
        {draft.grade && (
          <p>
            Preview of a shared grade for {selected.length} selected photos.
            Apply set to commit it to all.
          </p>
        )}
        <fieldset disabled={busy || conflict} className="editControls">
          <details
            className="assistant"
            open={draft.history.length > 0 || undefined}
          >
            <summary>
              <MessageSquare /> Photo assistant
            </summary>
            <div
              role="log"
              aria-label="Editing instructions"
              aria-live="polite"
            >
              {draft.history.map((turn, i) => (
                <div className="turn" key={i}>
                  <strong>{turn.instruction}</strong>
                  <p>{turn.explanation}</p>
                </div>
              ))}
            </div>
            {draft.proposed && draft.past.length > 0 && (
              <div className="proposal">
                <strong>Proposed recipe</strong>
                {(Object.keys(r) as (keyof Recipe)[]).map((k) => {
                  const previous = draft.past.at(-1)![k];
                  return JSON.stringify(previous) ===
                    JSON.stringify(r[k]) ? null : (
                    <p key={k}>
                      {k.replaceAll("_", " ")} {JSON.stringify(previous)} →{" "}
                      {JSON.stringify(r[k])}
                    </p>
                  );
                })}
                <button onClick={() => travel(true)}>Reject proposal</button>
              </div>
            )}
            {!ai ? (
              <p>
                AI is unavailable. Configure a vision provider on the server to
                enable visual editing. All manual controls work locally.
              </p>
            ) : (
              <>
                <label>
                  Apply instructions
                  <select
                    aria-label="Assistant mode"
                    value={mode}
                    onChange={(e) => {
                      allow(false);
                      setMode(e.target.value);
                    }}
                  >
                    <option value="assisted">Assisted · preview first</option>
                    <option value="autonomous">
                      Autonomous · save immediately
                    </option>
                  </select>
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={batch}
                    disabled={!photo.selected}
                    onChange={(e) => {
                      allow(false);
                      group(e.target.checked);
                    }}
                  />{" "}
                  Grade selected ({selected.length})
                </label>
                {batch && (
                  <p>
                    Uses this photo as the reference. Shares only color and tone
                    adjustments.
                  </p>
                )}
                {!text && !draft.grade && (
                  <details>
                    <summary>Try an instruction</summary>
                    {[
                      "Make this photo warmer",
                      "Reduce the highlights",
                      "Make the colors more cinematic",
                      "Brighten the subject",
                    ].map((prompt) => (
                      <button
                        type="button"
                        className="prompt"
                        key={prompt}
                        onClick={() => write(prompt)}
                      >
                        {prompt}
                      </button>
                    ))}
                  </details>
                )}
                <textarea
                  maxLength={500}
                  aria-label="Instruction"
                  rows={3}
                  value={text}
                  placeholder="Recover highlights and warm the shadows…"
                  onChange={(e) => write(e.target.value)}
                />
                <label>
                  <input
                    type="checkbox"
                    checked={consent}
                    onChange={(e) => allow(e.target.checked)}
                  />{" "}
                  Send this preview, recipe, instruction and up to four previous
                  exchanges to {provider} for this request.
                </label>
                <button
                  disabled={!text.trim() || !consent || !!draft.grade}
                  onClick={ask}
                >
                  {mode === "autonomous"
                    ? "Send and save"
                    : "Preview instruction"}
                </button>
                {draft.history.length > 0 && (
                  <button onClick={() => commit({ ...draft, history: [] })}>
                    Clear conversation
                  </button>
                )}
              </>
            )}
          </details>
          <fieldset className="manual" disabled={!!draft.grade}>
            <h3>
              <SlidersHorizontal /> Style
            </h3>
            <select
              aria-label="Style"
              value={r.style}
              onChange={(e) => adjust({ style: e.target.value })}
            >
              {styles.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
            {groups.map(([label, keys]) => (
              <details open={label === "Light"} key={label}>
                <summary>{label}</summary>
                {keys.map(slider)}
              </details>
            ))}
            <details>
              <summary>Crop & rotate</summary>
              <label>
                Clockwise rotation
                <select
                  value={r.rotation}
                  onChange={(e) => adjust({ rotation: Number(e.target.value) })}
                >
                  {[0, 90, 180, 270].map((x) => (
                    <option value={x} key={x}>
                      {x}°
                    </option>
                  ))}
                </select>
              </label>
              {slider("straighten")}
              {(["left", "top", "right", "bottom"] as const).map((edge, i) => {
                const pair = (["right", "bottom", "left", "top"] as const)[i];
                return (
                  <label key={edge}>
                    {edge}
                    <output>{(crop[edge] * 100).toFixed(1)}%</output>
                    <input
                      type="range"
                      aria-label={"Crop " + edge}
                      min={i < 2 ? 0 : crop[pair] + 0.05}
                      max={i < 2 ? crop[pair] - 0.05 : 1}
                      step=".005"
                      value={crop[edge]}
                      onPointerDown={(e) => {
                        e.currentTarget.setPointerCapture(e.pointerId);
                        drag.current = false;
                      }}
                      onLostPointerCapture={() => {
                        drag.current = false;
                      }}
                      onChange={(e) => {
                        adjust({
                          crop: { ...crop, [edge]: Number(e.target.value) },
                        });
                        drag.current = e.target.matches(":active");
                      }}
                    />
                  </label>
                );
              })}
              <button
                onClick={() =>
                  adjust({ crop: null, rotation: 0, straighten: 0 })
                }
              >
                Clear framing
              </button>
            </details>
            {photo.suggestion && (
              <button onClick={() => adjust(photo.suggestion!)}>
                Preview suggestion · {photo.suggestion.style}
              </button>
            )}
          </fieldset>
        </fieldset>
      </section>
    </>
  );
}
