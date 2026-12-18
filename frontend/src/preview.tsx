import { pan } from "./pan";
import { useState, useEffect } from "react";
import type { Recipe } from "./api";

import { usePreview } from "./usePreview";
export function Compare({
  url,
  recipe,
  dirty,
  held,
  onRendered,
}: {
  url: string;
  recipe: Recipe;
  dirty: boolean;
  held: boolean;
  onRendered: (recipe: Recipe) => void;
}) {
  const [position, move] = useState(0);
  const split = held ? 100 : position;
  const [zoom, setZoom] = useState(false);
  const [size, resize] = useState<{
    src: string;
    width: number;
    height: number;
  }>();
  // Align comparison layers by applying the same geometry to the ungraded side.
  const before = usePreview(
    url,
    {
      crop: recipe.crop,
      straighten: recipe.straighten,
      rotation: recipe.rotation,
    },
    zoom,
  );
  const after = usePreview(url, recipe, zoom);
  const loading = after.loading || before.loading;
  const error = after.error || before.error;
  useEffect(() => {
    if (!after.loading && after.src && size?.src === after.src)
      onRendered(recipe);
  }, [after.loading, after.src, size, recipe, onRendered]);
  return (
    <>
      <div className="tools">
        <button
          title="Hold B for before"
          aria-pressed={split === 100}
          onClick={() => move(100)}
        >
          Before
        </button>
        <button aria-pressed={split === 0} onClick={() => move(0)}>
          After
        </button>
        <button aria-pressed={split === 50} onClick={() => move(50)}>
          Split
        </button>
        <button aria-pressed={zoom} onClick={() => setZoom(!zoom)}>
          {zoom ? "Fit" : "100%"}
        </button>
        <span role="status">
          {loading
            ? "Rendering…"
            : error
              ? "Preview failed"
              : dirty
                ? "Unsaved draft"
                : "Saved"}
        </span>
      </div>
      <div
        className={zoom ? "viewport magnified" : "viewport"}
        onPointerDown={zoom ? pan : undefined}
      >
        {error && !loading ? (
          <div className="previewError" role="alert">
            {error}
            <button
              onClick={() => {
                before.retry();
                after.retry();
              }}
            >
              Retry preview
            </button>
          </div>
        ) : (
          <div
            className="compare"
            style={
              zoom && size
                ? { width: size.width, height: size.height }
                : undefined
            }
          >
            {before.src && (
              <img draggable={false} src={before.src} alt="Before" />
            )}
            {after.src && (
              <img
                draggable={false}
                src={after.src}
                alt="After"
                style={{ clipPath: "inset(0 0 0 " + split + "%)" }}
                onLoad={(e) =>
                  resize({
                    src: after.src,
                    width: e.currentTarget.naturalWidth,
                    height: e.currentTarget.naturalHeight,
                  })
                }
              />
            )}
            {split > 0 && split < 100 && <i style={{ left: split + "%" }} />}
          </div>
        )}
      </div>
      <input
        aria-label="Comparison position"
        type="range"
        value={split}
        onChange={(e) => move(+e.target.value)}
      />
      <div className="flex justify-between">
        <span>Before</span>
        <span>
          {zoom && size?.src === after.src
            ? size.width + " × " + size.height + " · Drag to pan"
            : "After"}
        </span>
      </div>
    </>
  );
}
