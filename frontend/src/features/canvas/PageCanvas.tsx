import { useEffect, useRef, useState, type MouseEvent, type PointerEvent } from "react";
import type { Entity, LayoutClass, PageRegions, Region } from "../../api/types";
import { CLASS_COLORS, PII_COLOR } from "../../lib/theme";

export interface Layers {
  boxes: boolean;
  masks: boolean;
  labels: boolean;
  ocr: boolean;
  pii: boolean;
}

interface Props {
  image: HTMLImageElement | null;
  data: PageRegions | null;
  layers: Layers;
  minConfidence: number;
  hiddenClasses: Set<LayoutClass>;
  zoom: number; // 1 = fit width
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  /** time to paint page + overlays, for the OBJ-004 budget (Canvas/SVG render < 500 ms) */
  onRendered?: (ms: number) => void;
}

function hexA(hex: string, a: number) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

function quadPath(ctx: CanvasRenderingContext2D, pts: number[][], s: number) {
  ctx.beginPath();
  pts.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x * s, y * s) : ctx.lineTo(x * s, y * s)));
  ctx.closePath();
}

/** HTML5 Canvas overlay engine (spec §19 features/canvas): page raster + boxes, masks, labels, OCR, sensitive spans. */
export default function PageCanvas({ image, data, layers, minConfidence, hiddenClasses, zoom, selectedId, onSelect, onRendered }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(800);
  const [hover, setHover] = useState<{ x: number; y: number; text: string } | null>(null);
  const [panning, setPanning] = useState(false);
  const drag = useRef<{ x: number; y: number; left: number; top: number; moved: boolean } | null>(null);
  const suppressClick = useRef(false);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(320, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const natW = image?.naturalWidth || data?.dimensions.width || 1;
  const natH = image?.naturalHeight || data?.dimensions.height || 1;
  const scale = (width / natW) * zoom;

  const visible = (data?.regions ?? []).filter((r) => r.confidence >= minConfidence && !hiddenClasses.has(r.className));

  useEffect(() => {
    const t0 = performance.now();
    const draw = () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const cw = Math.round(natW * scale);
    const ch = Math.round(natH * scale);
    // Browsers refuse canvases beyond ~16k px per side / a few hundred M px, and huge ones exhaust GPU memory,
    // so the backing-store resolution is capped. The on-screen size (cw x ch) is unchanged, only slightly softer.
    const dpr = Math.min(window.devicePixelRatio || 1, 8192 / Math.max(cw, ch), Math.sqrt(32_000_000 / (cw * ch)));
    canvas.width = Math.round(cw * dpr);
    canvas.height = Math.round(ch * dpr);
    canvas.style.width = `${cw}px`;
    canvas.style.height = `${ch}px`;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cw, ch);
    if (image) ctx.drawImage(image, 0, 0, cw, ch);
    else {
      ctx.fillStyle = "#f1f5f9";
      ctx.fillRect(0, 0, cw, ch);
    }
    if (!data) return;

    if (layers.ocr) {
      ctx.lineWidth = 1;
      for (const ln of data.lines) {
        ctx.strokeStyle = ln.hasPii ? hexA(PII_COLOR, 0.5) : "rgba(100,116,139,0.55)";
        quadPath(ctx, ln.quad, scale);
        ctx.stroke();
      }
    }

    for (const r of visible) {
      const color = CLASS_COLORS[r.className];
      const sel = r.id === selectedId;
      if (layers.masks && r.polygon && r.polygon.length > 2) {
        quadPath(ctx, r.polygon, scale);
        ctx.fillStyle = hexA(color, sel ? 0.32 : 0.16);
        ctx.fill();
      }
      if (layers.boxes || sel) {
        ctx.lineWidth = sel ? 3 : 1.75;
        ctx.strokeStyle = color;
        ctx.strokeRect(r.bbox.xMin * scale, r.bbox.yMin * scale, (r.bbox.xMax - r.bbox.xMin) * scale, (r.bbox.yMax - r.bbox.yMin) * scale);
      }
      if (layers.labels) {
        const label = `${r.readingOrder + 1}· ${r.className} ${(r.confidence * 100).toFixed(0)}%`;
        ctx.font = "600 11px Inter, system-ui, sans-serif";
        const tw = ctx.measureText(label).width + 8;
        const lx = r.bbox.xMin * scale;
        const ly = Math.max(0, r.bbox.yMin * scale - 16);
        ctx.fillStyle = color;
        ctx.fillRect(lx, ly, tw, 16);
        ctx.fillStyle = "#fff";
        ctx.fillText(label, lx + 4, ly + 12);
      }
    }

    if (layers.pii) {
      ctx.setLineDash([5, 3]);
      ctx.lineWidth = 2;
      for (const e of data.entities) {
        if (!e.quad) continue;
        ctx.strokeStyle = PII_COLOR;
        quadPath(ctx, e.quad, scale);
        ctx.stroke();
        ctx.fillStyle = hexA(PII_COLOR, 0.12);
        ctx.fill();
      }
      ctx.setLineDash([]);
    }
    };
    draw();
    if (image && data) onRendered?.(performance.now() - t0);
  }, [image, data, layers, scale, natW, natH, selectedId, visible, onRendered]);

  function pick(ev: MouseEvent<HTMLCanvasElement>): { region: Region | null; entity: Entity | null; x: number; y: number } {
    const rect = ev.currentTarget.getBoundingClientRect();
    const x = (ev.clientX - rect.left) / scale;
    const y = (ev.clientY - rect.top) / scale;
    const inside = (b: Region["bbox"]) => x >= b.xMin && x <= b.xMax && y >= b.yMin && y <= b.yMax;
    const region = visible
      .filter((r) => inside(r.bbox))
      .sort((a, b) => (a.bbox.xMax - a.bbox.xMin) * (a.bbox.yMax - a.bbox.yMin) - (b.bbox.xMax - b.bbox.xMin) * (b.bbox.yMax - b.bbox.yMin))[0] ?? null;
    const entity = layers.pii
      ? (data?.entities ?? []).find((e) => {
          if (!e.quad) return false;
          const xs = e.quad.map((p) => p[0]);
          const ys = e.quad.map((p) => p[1]);
          return x >= Math.min(...xs) && x <= Math.max(...xs) && y >= Math.min(...ys) && y <= Math.max(...ys);
        }) ?? null
      : null;
    return { region, entity, x: ev.clientX - rect.left, y: ev.clientY - rect.top };
  }

  // spec §4.2 "zoom/pan controls": drag the page to pan the scroll viewport. A press that moves < 4 px is a click
  // (selects a region); anything further pans and the click that follows the release is swallowed.
  function onPointerDown(e: PointerEvent<HTMLDivElement>) {
    const el = wrapRef.current;
    if (!el || e.button !== 0 || e.pointerType === "touch") return; // touch keeps native scrolling
    drag.current = { x: e.clientX, y: e.clientY, left: el.scrollLeft, top: el.scrollTop, moved: false };
  }
  function onPointerMove(e: PointerEvent<HTMLDivElement>) {
    const d = drag.current;
    const el = wrapRef.current;
    if (!d || !el) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!d.moved && Math.abs(dx) + Math.abs(dy) < 4) return;
    if (!d.moved) {
      d.moved = true;
      setPanning(true);
      setHover(null);
      el.setPointerCapture?.(e.pointerId);
    }
    el.scrollLeft = d.left - dx;
    el.scrollTop = d.top - dy;
  }
  function endPan(e: PointerEvent<HTMLDivElement>) {
    if (drag.current?.moved) {
      suppressClick.current = true;
      wrapRef.current?.releasePointerCapture?.(e.pointerId);
    }
    drag.current = null;
    setPanning(false);
  }

  return (
    <div ref={wrapRef} className="relative w-full overflow-auto rounded-xl bg-slate-200/50 ring-1 ring-inset ring-slate-200"
         style={{ maxHeight: "calc(100vh - 220px)" }}
         onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={endPan} onPointerCancel={endPan}>
      <canvas
        ref={canvasRef}
        className={`block ${panning ? "cursor-grabbing" : "cursor-crosshair"}`}
        onClick={(e) => {
          if (suppressClick.current) {
            suppressClick.current = false;
            return;
          }
          onSelect(pick(e).region?.id ?? null);
        }}
        onMouseMove={(e) => {
          if (drag.current?.moved) return;
          const p = pick(e);
          if (p.entity) setHover({ x: p.x, y: p.y, text: `${p.entity.entityType} · ${p.entity.maskedValue}` });
          else if (p.region) setHover({ x: p.x, y: p.y, text: `${p.region.className} · ${(p.region.confidence * 100).toFixed(1)}%` });
          else setHover(null);
        }}
        onMouseLeave={() => setHover(null)}
      />
      {hover && (
        <div className="pointer-events-none absolute z-10 rounded bg-slate-900/90 px-2 py-1 text-xs text-white shadow"
             style={{ left: hover.x + 12, top: hover.y + 12 }}>
          {hover.text}
        </div>
      )}
    </div>
  );
}
