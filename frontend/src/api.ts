export const origin = (
  import.meta.env.VITE_API_ORIGIN || "http://127.0.0.1:8000"
).replace(/\/+$/, "");
export const api = origin + "/api";
export type Project = {
  id: string;
  name: string;
  created_at: string;
  photo_count: number;
};
export type Recipe = {
  style: string;
  exposure: number;
  contrast: number;
  saturation: number;
  warmth: number;
  tint: number;
  highlights: number;
  shadows: number;
  blacks: number;
  whites: number;
  sharpness: number;
  denoise: number;
  shadow_warmth: number;
  highlight_warmth: number;
  rotation: number;
  straighten: number;
  crop: { left: number; top: number; right: number; bottom: number } | null;
};
export type Photo = {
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
export type Job = {
  id: string;
  status: string;
  stage: string;
  progress: number;
  error: string | null;
  warnings: string[];
  download_url: string | null;
  kind: string;
  is_current: boolean;
  options: { duration?: number; resolution?: string; style?: string } | null;
};
export type Health = {
  video: boolean;
  video_styles: string[];
  ai: boolean;
  provider: string;
  styles: string[];
};
export async function request<T>(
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
  }).catch(() => {
    throw Error(
      "Squid cannot reach the local API at " +
        origin +
        ". Check that the backend is running.",
    );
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
