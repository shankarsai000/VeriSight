import type { MouseEvent, ReactNode } from "react";

export type Marker = { x: number; y: number; color: string; label?: string };

/** Image with an SVG overlay in normalized [0, 1000] space - the same coordinates the verifier uses. */
export function Overlay(props: {
  src: string;
  width: number;
  height: number;
  target?: number[][] | null;
  labels?: number[][][];
  markers?: Marker[];
  onPick?: (x: number, y: number) => void;
  children?: ReactNode;
}) {
  const { src, width, height, target, labels, markers = [], onPick } = props;
  const click = (e: MouseEvent<HTMLDivElement>) => {
    if (!onPick) return;
    const r = e.currentTarget.getBoundingClientRect();
    onPick(Math.round(((e.clientX - r.left) / r.width) * 1000), Math.round(((e.clientY - r.top) / r.height) * 1000));
  };
  const pts = (p: number[][]) => p.map(([x, y]) => `${x},${y}`).join(" ");
  return (
    <div
      className={`relative overflow-hidden rounded-md border border-slate-200 bg-white leading-[0] dark:border-slate-700 ${onPick ? "cursor-crosshair" : ""}`}
      style={{ aspectRatio: `${width} / ${height}` }}
      onClick={click}
    >
      <img src={src} alt="" className="block h-full w-full select-none" draggable={false} />
      <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" className="pointer-events-none absolute inset-0 h-full w-full">
        {labels?.map((p, i) => (
          <polygon key={i} points={pts(p)} fill="none" stroke="#eab308" strokeWidth={1} vectorEffect="non-scaling-stroke" />
        ))}
        {target && (
          <polygon points={pts(target)} fill="rgba(16,185,129,0.14)" stroke="#059669" strokeWidth={2.5} vectorEffect="non-scaling-stroke" />
        )}
      </svg>
      {markers.map((m, i) => (
        <div key={i} className="pointer-events-none absolute" style={{ left: `${m.x / 10}%`, top: `${m.y / 10}%` }}>
          <div className="absolute -left-[9px] -top-[9px] h-[18px] w-[18px] rounded-full border-2 border-white shadow" style={{ background: m.color }} />
          <div className="absolute -left-[18px] top-0 h-px w-9" style={{ background: m.color }} />
          <div className="absolute -top-[18px] left-0 h-9 w-px" style={{ background: m.color }} />
          {m.label && (
            <span className="absolute left-3 top-2 whitespace-nowrap rounded bg-slate-900/85 px-1.5 py-0.5 text-[11px] leading-4 text-white">{m.label}</span>
          )}
        </div>
      ))}
      {props.children}
    </div>
  );
}

export function Flag({ ok, children }: { ok: boolean; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center rounded px-1.5 py-0.5 text-xs font-semibold ${
        ok ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/50 dark:text-emerald-300" : "bg-rose-100 text-rose-800 dark:bg-rose-900/50 dark:text-rose-300"
      }`}
    >
      {children}
    </span>
  );
}
