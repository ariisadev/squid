import { zipSync } from "fflate";

export const styles = [
  "Natural",
  "Cinematic",
  "Monochrome",
  "Vibrant",
] as const;
export type Look = (typeof styles)[number];
export type Frame = {
  file: File;
  thumb: string;
  light: number;
  detail: number;
  signature: Uint8Array;
  keep: boolean;
  duplicate: boolean;
};

async function draw(file: File, max: number) {
  const image = new Image();
  const url = URL.createObjectURL(file);
  try {
    image.src = url;
    await image.decode();
    const scale = Math.min(
      1,
      max / Math.max(image.naturalWidth, image.naturalHeight),
    );
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    return ctx;
  } finally {
    URL.revokeObjectURL(url);
  }
}

export async function inspect(file: File): Promise<Frame> {
  if (
    !["image/jpeg", "image/png", "image/webp"].includes(file.type) ||
    file.size > 25 * 1024 ** 2
  )
    throw Error("Unsupported photo");
  const { canvas } = await draw(file, 1280);
  const tiny = document.createElement("canvas");
  tiny.width = tiny.height = 32;
  const ctx = tiny.getContext("2d")!;
  ctx.drawImage(canvas, 0, 0, 32, 32);
  const data = ctx.getImageData(0, 0, 32, 32).data;
  let light = 0,
    detail = 0;
  const pixels = new Uint8Array(1024);
  for (let i = 0; i < 1024; i++) {
    const j = i * 4;
    pixels[i] = 0.299 * data[j] + 0.587 * data[j + 1] + 0.114 * data[j + 2];
    light += pixels[i];
    if (i % 32) detail += Math.abs(pixels[i] - pixels[i - 1]);
    if (i >= 32) detail += Math.abs(pixels[i] - pixels[i - 32]);
  }
  return {
    file,
    light: light / 1024,
    detail: detail / 1984,
    signature: new Uint8Array(data),
    thumb: canvas.toDataURL("image/jpeg", 0.88),
    keep: true,
    duplicate: false,
  };
}
function similar(a: Frame, b: Frame) {
  let distance = 0;
  for (let i = 0; i < a.signature.length; i++) {
    distance += Math.abs(a.signature[i] - b.signature[i]);
    if (distance > 3 * a.signature.length) return false;
  }
  return true;
}
export function shortlist(photos: Frame[]) {
  const score = (p: Frame) => p.detail - 0.15 * Math.abs(p.light - 128);
  const picked: Frame[] = [];
  for (const p of [...photos].sort((a, b) => score(b) - score(a))) {
    p.duplicate = picked.some((other) => similar(other, p));
    if (!p.duplicate) picked.push(p);
    p.keep = !p.duplicate && p.light > 18 && p.light < 242;
  }
  if (picked.length && !picked.some((p) => p.keep)) picked[0].keep = true;
  return photos;
}
export async function render(
  photo: Frame,
  style: Look,
  brightness: number,
  limit: number,
) {
  const ctx = await draw(photo.file, limit);
  const { width, height } = ctx.canvas;
  const image = ctx.getImageData(0, 0, width, height);
  const data = image.data;
  const saturation =
    style === "Vibrant"
      ? 1.5
      : style === "Cinematic"
        ? 0.85
        : style === "Monochrome"
          ? 0
          : 1;
  const contrast = style === "Natural" ? 1 : 1.12;
  const warmth = style === "Cinematic" ? 10 : 0;
  const gain = Math.pow(2, brightness / 100);
  for (let j = 0; j < data.length; j += 4) {
    const l = 0.299 * data[j] + 0.587 * data[j + 1] + 0.114 * data[j + 2];
    for (let c = 0; c < 3; c++) {
      const value = l + (data[j + c] - l) * saturation;
      data[j + c] = ((value - 128) * contrast + 128 + warmth * (1 - c)) * gain;
    }
  }
  ctx.putImageData(image, 0, 0);
  return ctx.canvas;
}
export async function download(
  photos: Frame[],
  style: Look,
  brightness: number,
  progress: (s: string) => void,
) {
  const files: Record<string, Uint8Array> = {};
  for (const [index, p] of photos.entries()) {
    progress("Exporting " + (index + 1) + " / " + photos.length);
    const canvas = await render(p, style, brightness, 2048);
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, "image/jpeg", 0.93),
    );
    if (!blob) throw Error("Could not encode photo");
    files["Squid-" + String(index + 1).padStart(3, "0") + ".jpg"] =
      new Uint8Array(await blob.arrayBuffer());
    canvas.width = 0;
  }
  const a = document.createElement("a");
  const url = URL.createObjectURL(
    new Blob([new Uint8Array(zipSync(files, { level: 0 }))], {
      type: "application/zip",
    }),
  );
  a.href = url;
  a.download = "Squid.zip";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
