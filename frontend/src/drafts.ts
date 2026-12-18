import { api, type Recipe, type Photo } from "./api";
import { purgePreview } from "./usePreview";

export type Turn = { instruction: string; explanation: string };
export type Grade = { selection_token: string; adjustments: Partial<Recipe> };
export type Draft = {
  base: Recipe;
  now: Recipe;
  past: Recipe[];
  future: Recipe[];
  history: Turn[];
  grade?: Grade;
  proposed?: boolean;
};
const prefix = "squid:1:" + api;
const memory = new Map<string, string>();
const pending = new Set<string>();
try {
  for (const key of Object.keys(sessionStorage)) {
    if (key.startsWith(prefix + "/projects/") && key.includes("/draft/")) {
      const d = JSON.parse(sessionStorage.getItem(key)!);
      if (d?.now && d.base && !equal(d.now, d.base))
        pending.add(key.slice(prefix.length));
    }
  }
} catch {
  /* memory-only mode */
}
export function remember(key: string, value: string) {
  memory.set(key, value);
  try {
    sessionStorage.setItem(prefix + key, value);
    return true;
  } catch {
    return false;
  }
}
export function recall(key: string) {
  try {
    return memory.get(key) ?? sessionStorage.getItem(prefix + key);
  } catch {
    return memory.get(key);
  }
}
export function equal(a: Recipe, b: Recipe) {
  return JSON.stringify(a) === JSON.stringify(b);
}
const key = (path: string, id: string) => path + "/draft/" + id;
export function readDraft(path: string, photo: Photo): Draft {
  let prev: Draft | undefined;
  try {
    prev = JSON.parse(recall(key(path, photo.id)) || "null");
  } catch {
    /* old browser data */
  }
  if (
    prev?.now &&
    prev.base &&
    (equal(prev.base, photo.recipe) || !equal(prev.now, prev.base))
  )
    return prev;
  return {
    base: photo.recipe,
    now: photo.recipe,
    past: [],
    future: [],
    history: prev?.history ?? [],
  };
}
export function storeDraft(path: string, id: string, d: Draft) {
  const k = key(path, id);
  if (!equal(d.now, d.base)) pending.add(k);
  else pending.delete(k);
  return remember(k, JSON.stringify(d));
}
export function draftPending(path: string, photo: Photo) {
  const d = readDraft(path, photo);
  return !equal(d.now, d.base);
}
export function clearProject(path: string) {
  purgePreview(api + path + "/");
  for (const k of memory.keys())
    if (k.startsWith(path + "/")) {
      memory.delete(k);
      pending.delete(k);
    }
  try {
    for (const k of Object.keys(sessionStorage))
      if (k.startsWith(prefix + path + "/")) sessionStorage.removeItem(k);
  } catch {
    /* storage disabled */
  }
}
// Keep the warning active across routes, including when the editor has unmounted.
window.addEventListener("beforeunload", (event) => {
  if (pending.size) {
    event.preventDefault();
    event.returnValue = true;
  }
});
