import { useEffect, useState } from "react";
import type { Recipe } from "./api";

// Store only small in-memory JPEGs. Full size views are released on navigation.
const cache = new Map<string, Blob>();
let total = 0;
function cacheBlob(key: string, blob: Blob) {
  if (cache.has(key) || blob.size > 4 * 1024 ** 2) return;
  cache.set(key, blob);
  total += blob.size;
  while (total > 20 * 1024 ** 2 || cache.size > 36) {
    const first = cache.keys().next().value!;
    total -= cache.get(first)!.size;
    cache.delete(first);
  }
}
export function purgePreview(url: string) {
  for (const [key, blob] of cache)
    if (key.startsWith(url)) {
      total -= blob.size;
      cache.delete(key);
    }
}

export function usePreview(
  url: string,
  recipe: Partial<Recipe>,
  full: boolean,
) {
  const payload = JSON.stringify(recipe);
  const key = url + "?full=" + full + ":" + payload;
  const [retry, again] = useState(0);
  const [result, set] = useState({ key: "", src: "", error: "" });
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const cached = cache.get(key);
    let timer: number;
    async function render(attempt = 0) {
      try {
        let blob = cached;
        if (!blob) {
          const res = await fetch(url + "?full=" + full, {
            method: "POST",
            body: payload,
            signal,
            headers: { "Content-Type": "application/json" },
          });
          if (res.status === 503 && attempt < 4 && !signal.aborted) {
            timer = window.setTimeout(
              () => render(attempt + 1),
              200 * (attempt + 1),
            );
            return;
          }
          if (!res.ok) {
            const detail = (await res.json().catch(() => null))?.detail;
            throw Error(
              typeof detail === "string"
                ? detail
                : "The preview could not be rendered.",
            );
          }
          blob = await res.blob();
          if (!full && !signal.aborted) cacheBlob(key, blob);
        }
        if (!signal.aborted)
          set({ key, src: URL.createObjectURL(blob), error: "" });
      } catch (e) {
        if (!signal.aborted)
          set({
            key,
            src: "",
            error:
              e instanceof TypeError
                ? "Preview unavailable. Check the local API."
                : String(e),
          });
      }
    }
    timer = window.setTimeout(() => render(), cached ? 0 : full ? 280 : 155);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [url, payload, full, key, retry]);
  useEffect(
    () => () => {
      if (result.src) URL.revokeObjectURL(result.src);
    },
    [result.src],
  );
  return {
    ...result,
    loading: result.key !== key,
    retry: () => again((v) => v + 1),
  };
}
