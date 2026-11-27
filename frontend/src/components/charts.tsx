import { useState } from "react";

/**
 * Minimal SVG charts (no chart library): thin marks, 4px rounded data-ends, recessive axes,
 * hover tooltips, a legend for >= 2 series and visible values so identity is never colour-alone.
 * Series colours = reference categorical slots 1-3 (validated all-pairs, light mode).
 */
export const SERIES = ["#2a78d6", "#eb6834", "#1baf7a"] as const;

const INK = { primary: "#0f172a", secondary: "#475569", muted: "#94a3b8", grid: "#e2e8f0" };

function Tooltip({ x, y, children }: { x: number | string; y: number; children: React.ReactNode }) {
  return (
    <div className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full whitespace-nowrap rounded-md bg-slate-900 px-2 py-1 text-xs text-white shadow"
         style={{ left: x, top: y - 6 }}>
      {children}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
      {items.map((i) => (
        <span key={i.label} className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm" style={{ background: i.color }} />
          {i.label}
        </span>
      ))}
    </div>
  );
}

/** Horizontal bars, one series. `color` per row lets class charts use the spec's class colours. */
export function BarList({ rows, max, format = (v) => String(v), target }: {
  rows: { label: string; value: number | null; color?: string; hint?: string }[];
  max?: number;
  format?: (v: number) => string;
  target?: { value: number; label: string };
}) {
  const [hover, setHover] = useState<number | null>(null);
  const top = max ?? Math.max(1e-9, ...rows.map((r) => r.value ?? 0));
  return (
    <div className="relative space-y-1.5">
      {rows.map((r, i) => (
        <div key={r.label} className="grid grid-cols-[88px_1fr_56px] items-center gap-2 text-sm"
             onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
          <span className="truncate capitalize text-slate-700">{r.label}</span>
          <div className="relative h-5">
            {target && <div className="absolute inset-y-0 border-l border-dashed" style={{ left: `${(target.value / top) * 100}%`, borderColor: INK.secondary }} />}
            <div className="h-full rounded-r transition-[width]"
                 style={{ width: `${r.value == null ? 0 : Math.max(0.5, (r.value / top) * 100)}%`, background: r.color ?? SERIES[0],
                          opacity: hover === null || hover === i ? 1 : 0.55 }} />
            {hover === i && r.hint && <Tooltip x={0} y={0}><span>{r.hint}</span></Tooltip>}
          </div>
          <span className="text-right tabular-nums text-slate-800">{r.value == null ? "n/a" : format(r.value)}</span>
        </div>
      ))}
      {target && <p className="pt-1 text-xs text-slate-500">┆ dashed line: {target.label}</p>}
    </div>
  );
}

/** Grouped vertical bars: categories on x, up to 3 series. */
export function GroupedBars({ categories, series, max = 1, height = 180, format = (v) => v.toFixed(3) }: {
  categories: string[];
  series: { label: string; values: (number | null)[] }[];
  max?: number;
  height?: number;
  format?: (v: number) => string;
}) {
  const [hover, setHover] = useState<{ c: number; s: number } | null>(null);
  const W = 560, padL = 32, padB = 22, padT = 8;
  const plotW = W - padL, plotH = height - padB - padT;
  const groupW = plotW / categories.length;
  const barW = Math.min(22, (groupW - 12) / series.length - 2);
  const y = (v: number) => padT + plotH - (v / max) * plotH;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max);
  const hv = hover ? series[hover.s].values[hover.c] : null;
  return (
    <div className="space-y-2">
      <Legend items={series.map((s, i) => ({ label: s.label, color: SERIES[i] }))} />
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${height}`} className="w-full" role="img" aria-label="grouped bar chart">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={padL} x2={W} y1={y(t)} y2={y(t)} stroke={INK.grid} />
              <text x={padL - 4} y={y(t) + 3} textAnchor="end" fontSize="9" fill={INK.muted}>{t.toFixed(2)}</text>
            </g>
          ))}
          {categories.map((c, ci) => {
            const gx = padL + ci * groupW + (groupW - series.length * (barW + 2)) / 2;
            return (
              <g key={c}>
                {series.map((s, si) => {
                  const v = s.values[ci];
                  if (v == null) return null;
                  const x = gx + si * (barW + 2);
                  const h = Math.max(1, (v / max) * plotH);
                  return (
                    <g key={s.label} onMouseEnter={() => setHover({ c: ci, s: si })} onMouseLeave={() => setHover(null)}>
                      <rect x={x - 1} y={padT} width={barW + 2} height={plotH} fill="transparent" />
                      <path d={roundedTop(x, y(v), barW, h)} fill={SERIES[si]}
                            opacity={hover === null || (hover.c === ci && hover.s === si) ? 1 : 0.5} />
                    </g>
                  );
                })}
                <text x={padL + ci * groupW + groupW / 2} y={height - 6} textAnchor="middle" fontSize="11" fill={INK.secondary}>{c}</text>
              </g>
            );
          })}
        </svg>
        {hover && hv != null && (
          <Tooltip x={`${((padL + hover.c * groupW + groupW / 2) / W) * 100}%`} y={0}>
            <b>{categories[hover.c]}</b> · {series[hover.s].label}: {format(hv)}
          </Tooltip>
        )}
      </div>
    </div>
  );
}

function roundedTop(x: number, top: number, w: number, h: number) {
  const r = Math.min(4, w / 2, h);
  const bottom = top + h;
  return `M${x},${bottom} L${x},${top + r} Q${x},${top} ${x + r},${top} L${x + w - r},${top} Q${x + w},${top} ${x + w},${top + r} L${x + w},${bottom} Z`;
}

/** Single-series line with crosshair tooltip (e.g. training loss per epoch). */
export function LineChart({ points, xLabel, yLabel, height = 200, color = SERIES[0] }: {
  points: { x: number; y: number }[];
  xLabel: string;
  yLabel: string;
  height?: number;
  color?: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  if (points.length === 0) return null;
  const W = 560, padL = 40, padB = 24, padT = 8;
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), yMax = Math.max(...ys) * 1.1, yMin = 0;
  const sx = (v: number) => padL + ((v - x0) / Math.max(1e-9, x1 - x0)) * (W - padL - 8);
  const sy = (v: number) => padT + (1 - (v - yMin) / Math.max(1e-9, yMax - yMin)) * (height - padT - padB);
  const d = points.map((p, i) => `${i ? "L" : "M"}${sx(p.x)},${sy(p.y)}`).join(" ");
  const h = hover != null ? points[hover] : null;
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${height}`} className="w-full" role="img" aria-label={`${yLabel} by ${xLabel}`}
           onMouseLeave={() => setHover(null)}
           onMouseMove={(e) => {
             const rect = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
             const vx = ((e.clientX - rect.left) / rect.width) * W;
             let best = 0;
             points.forEach((p, i) => { if (Math.abs(sx(p.x) - vx) < Math.abs(sx(points[best].x) - vx)) best = i; });
             setHover(best);
           }}>
        {[0, 0.5, 1].map((t) => {
          const v = yMin + t * (yMax - yMin);
          return (
            <g key={t}>
              <line x1={padL} x2={W - 8} y1={sy(v)} y2={sy(v)} stroke={INK.grid} />
              <text x={padL - 4} y={sy(v) + 3} textAnchor="end" fontSize="9" fill={INK.muted}>{v.toFixed(2)}</text>
            </g>
          );
        })}
        <path d={`${d} L${sx(x1)},${sy(yMin)} L${sx(x0)},${sy(yMin)} Z`} fill={color} opacity={0.08} />
        <path d={d} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" />
        {points.map((p, i) => (hover === i || points.length <= 20) && (
          <circle key={i} cx={sx(p.x)} cy={sy(p.y)} r={hover === i ? 4.5 : 2.5} fill={color} stroke="#fff" strokeWidth={1.5} />
        ))}
        {h && <line x1={sx(h.x)} x2={sx(h.x)} y1={padT} y2={height - padB} stroke={INK.muted} strokeDasharray="3 3" />}
        <text x={(W + padL) / 2} y={height - 4} textAnchor="middle" fontSize="10" fill={INK.secondary}>{xLabel}</text>
      </svg>
      {h && (
        <Tooltip x={`${(sx(h.x) / W) * 100}%`} y={0}>
          {xLabel} {h.x}: {yLabel} {h.y.toFixed(4)}
        </Tooltip>
      )}
    </div>
  );
}

/** Vertical bars over time (dashboard usage). */
export function ColumnSeries({ rows, height = 120 }: { rows: { label: string; value: number; hint?: string }[]; height?: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 560, padB = 18, padT = 6;
  const max = Math.max(1, ...rows.map((r) => r.value));
  const bw = W / rows.length;
  const plotH = height - padB - padT;
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${height}`} className="w-full" role="img" aria-label="daily usage">
        <line x1={0} x2={W} y1={padT + plotH} y2={padT + plotH} stroke={INK.grid} />
        {rows.map((r, i) => {
          const h = (r.value / max) * plotH;
          const x = i * bw + 2;
          return (
            <g key={r.label} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={i * bw} y={padT} width={bw} height={plotH} fill="transparent" />
              {r.value > 0 && <path d={roundedTop(x, padT + plotH - h, bw - 4, h)} fill={SERIES[0]} opacity={hover === null || hover === i ? 1 : 0.55} />}
              {(i === 0 || i === rows.length - 1 || i % 7 === 0) && (
                <text x={i * bw + bw / 2} y={height - 4} textAnchor="middle" fontSize="9" fill={INK.muted}>{r.label.slice(5)}</text>
              )}
            </g>
          );
        })}
      </svg>
      {hover != null && (
        <Tooltip x={`${((hover * bw + bw / 2) / W) * 100}%`} y={0}>
          {rows[hover].label}: {rows[hover].hint ?? rows[hover].value}
        </Tooltip>
      )}
    </div>
  );
}
