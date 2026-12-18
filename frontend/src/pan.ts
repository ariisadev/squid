export function pan(e: React.PointerEvent<HTMLDivElement>) {
  if (e.button !== 0 || (e.target as HTMLElement).closest("button")) return;
  const view = e.currentTarget;
  const x = e.clientX + view.scrollLeft,
    y = e.clientY + view.scrollTop;
  view.setPointerCapture(e.pointerId);
  view.onpointermove = (move) => {
    view.scrollLeft = x - move.clientX;
    view.scrollTop = y - move.clientY;
  };
  view.onlostpointercapture = () => {
    view.onpointermove = null;
  };
}
