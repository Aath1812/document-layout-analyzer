import { useEffect, useState } from "react";
import { api, errorMessage } from "../../api/client";
import type { Evaluation, LayoutClass, Manifest, ModelsResponse, RegistryModel } from "../../api/types";
import { BarList, GroupedBars, LineChart } from "../../components/charts";
import { IconRefresh } from "../../components/icons";
import { useAuth } from "../auth/AuthContext";
import { CLASS_COLORS, ENTITY_LABELS } from "../../lib/theme";

const CLASSES: LayoutClass[] = ["text", "title", "list", "table", "figure"];
const STATUS_STYLE: Record<RegistryModel["status"], string> = {
  PRODUCTION: "bg-emerald-100 text-emerald-800",
  STAGING: "bg-amber-100 text-amber-800",
  TRAINING: "bg-slate-100 text-slate-700",
};

/** Spec §4.1 "Model Evaluation (mIoU Charts, Loss Metrics)" + §3.2 model registry & versioning. */
export default function ModelsPage() {
  const { can } = useAuth();
  const [m, setM] = useState<ModelsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const load = () => api.models().then((d) => {
    setM(d);
    setSelected((cur) => cur ?? d.registry.find((r) => r.status === "PRODUCTION" && r.manifest.evaluation)?.id ?? d.registry[0]?.id ?? null);
  }).catch((e) => setError(errorMessage(e)));
  useEffect(() => { load(); }, []);

  if (error) return <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>;
  if (!m)
    return (
      <div className="space-y-5" aria-busy="true">
        <div className="h-10 w-72 animate-pulse rounded-lg bg-slate-200/70" />
        <div className="card h-24 animate-pulse bg-slate-100/60" />
        <div className="grid gap-5 lg:grid-cols-2"><div className="card h-80 animate-pulse bg-slate-100/60" /><div className="card h-80 animate-pulse bg-slate-100/60" /></div>
      </div>
    );
  const model = m.registry.find((r) => r.id === selected) ?? null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <h1 className="page-title">Model evaluation</h1>
          <p className="page-subtitle">
            Registry, official PubLayNet mIoU and COCO AP, training curves · inference device{" "}
            <span className="chip bg-slate-100 font-mono text-slate-700">{m.device}</span>
          </p>
        </div>
        {can("ML_ENGINEER") && (
          <button className="btn-secondary ml-auto" onClick={() => api.syncModels().then(load).catch((e) => setError(errorMessage(e)))}>
            <IconRefresh className="h-4 w-4" />Re-scan weights
          </button>
        )}
      </div>

      {/* registry */}
      <section className="card overflow-x-auto">
        <table className="w-full min-w-[760px] text-sm">
          <thead className="table-head">
            <tr><th className="px-4 py-3">Model</th><th>Engine</th><th>Version</th><th className="text-right">mIoU</th><th className="text-right">mask AP</th><th className="text-right">AP50</th><th className="text-right">AP75</th><th className="px-3">Status</th></tr>
          </thead>
          <tbody>
            {m.registry.map((r) => {
              const ev = r.manifest.evaluation;
              return (
                <tr key={r.id} onClick={() => setSelected(r.id)}
                    className={`cursor-pointer border-t border-slate-100 transition-colors ${r.id === selected ? "bg-brand-50/60 shadow-[inset_3px_0_0] shadow-brand-500" : "hover:bg-slate-50"}`}>
                  <td className="px-4 py-3"><div className="font-medium text-slate-900">{r.name}</div><div className="text-xs text-slate-500">{r.architecture} · {r.framework}</div></td>
                  <td>{r.engine}</td>
                  <td className="font-mono text-xs">{r.version}</td>
                  <td className="text-right font-semibold tabular-nums text-slate-900">{fmt(ev?.mIoU)}</td>
                  <td className="text-right tabular-nums">{fmt(ev?.segm.AP)}</td>
                  <td className="text-right tabular-nums">{fmt(ev?.segm.AP50 ?? num(r.metrics.mask_mAP50))}</td>
                  <td className="text-right tabular-nums">{fmt(ev?.segm.AP75)}</td>
                  <td className="px-3" onClick={(e) => e.stopPropagation()}>
                    {can("ML_ENGINEER") ? (
                      <select className={`chip cursor-pointer border-0 py-1 ${STATUS_STYLE[r.status]}`} value={r.status}
                              onChange={(e) => api.setModelStatus(r.id, e.target.value as RegistryModel["status"]).then(load).catch((er) => setError(errorMessage(er)))}>
                        {(["PRODUCTION", "STAGING", "TRAINING"] as const).map((s) => <option key={s}>{s}</option>)}
                      </select>
                    ) : <span className={`chip ${STATUS_STYLE[r.status]}`}>{r.status}</span>}
                  </td>
                </tr>
              );
            })}
            {m.registry.length === 0 && <tr><td colSpan={8} className="p-6 text-center text-slate-500">No weights registered — put files in models/weights/.</td></tr>}
          </tbody>
        </table>
      </section>

      {model && <ModelDetail model={model} />}

      {/* engines */}
      <section className="card p-5">
        <h2 className="section-title mb-3">Layout engines available for inference</h2>
        <div className="grid gap-3 md:grid-cols-3">
          {m.engines.map((e) => (
            <div key={e.engine} className="rounded-xl border border-slate-200 bg-gradient-to-br from-white to-slate-50 p-4">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-slate-900">{e.label}</span>
                <span className={`chip ${e.available ? "bg-emerald-100 text-emerald-700" : "bg-amber-100 text-amber-800"}`}>{e.available ? (e.loaded ? "loaded" : "ready") : "unavailable"}</span>
              </div>
              <p className="mt-1 font-mono text-xs text-slate-500">engine={e.engine}</p>
              {!e.available && <p className="mt-2 text-xs text-amber-800">Missing: {e.missingWeights.join(", ") || e.error}</p>}
            </div>
          ))}
        </div>
      </section>

      <section className="grid gap-5 md:grid-cols-2">
        <div className="card p-5">
          <h3 className="section-title mb-3">Layout classes (PubLayNet, spec §10.3)</h3>
          <div className="flex flex-wrap gap-2">
            {m.layoutClasses.map((c, i) => <span key={c} className="chip text-white" style={{ background: CLASS_COLORS[c] }}>{i}: {c}</span>)}
          </div>
        </div>
        <div className="card p-5">
          <h3 className="section-title mb-3">Sensitive entity types</h3>
          <div className="flex flex-wrap gap-1.5">
            {m.entityTypes.map((t) => <span key={t} className="chip bg-pink-50 text-pink-700">{ENTITY_LABELS[t] ?? t}</span>)}
          </div>
        </div>
      </section>
    </div>
  );
}

function ModelDetail({ model }: { model: RegistryModel }) {
  const ev: Evaluation | undefined = model.manifest.evaluation;
  const history = (model.manifest as Manifest).history ?? [];
  const train = model.metrics;
  return (
    <section className="grid gap-5 lg:grid-cols-2">
      <div className="card p-5">
        <h2 className="section-title">Per-class IoU — {model.name}</h2>
        {ev ? (
          <>
            <p className="mb-3 text-xs text-slate-500">
              {ev.dataset.pages.toLocaleString()} pages · {ev.dataset.instances.toLocaleString()} instances · {ev.dataset.source.split(/[\\/]/).pop()} ({ev.dataset.split})
              {ev.classGain && Object.keys(ev.classGain).length > 0 && (
                <> · served config, score gain {Object.entries(ev.classGain).map(([c, g]) => `${c} ×${g}`).join(", ")}</>
              )}
            </p>
            <div className="mb-4 flex items-baseline gap-3">
              <span className="text-4xl font-semibold tabular-nums text-slate-900">{ev.mIoU.toFixed(3)}</span>
              <span className="text-sm text-slate-500">mIoU</span>
              <span className={`chip ${ev.target.passed ? "bg-emerald-100 text-emerald-800" : "bg-red-100 text-red-800"}`}>
                {ev.target.passed ? "✓ passes" : "✗ below"} target ≥ {ev.target.mIoU}
              </span>
            </div>
            <BarList max={1} format={(v) => v.toFixed(3)} target={{ value: ev.target.mIoU, label: `OBJ-002 target mIoU ≥ ${ev.target.mIoU}` }}
                     rows={CLASSES.map((c) => ({ label: c, value: ev.perClassIoU[c] ?? null, color: CLASS_COLORS[c] }))} />
          </>
        ) : (
          <p className="mt-2 text-sm text-slate-500">
            Not evaluated yet. Run <code className="rounded bg-slate-100 px-1">python -m inference.app.eval.evaluate --engine {model.engine} --data &lt;PubLayNet val&gt; --update-manifest</code>, then Re-scan weights.
          </p>
        )}
      </div>

      <div className="card p-5">
        <h2 className="section-title mb-3">COCO AP by class (IoU 0.50:0.95)</h2>
        {ev ? (
          <>
            <GroupedBars categories={CLASSES}
                         series={[
                           { label: "pixel IoU", values: CLASSES.map((c) => ev.perClassIoU[c] ?? null) },
                           { label: "mask AP", values: CLASSES.map((c) => ev.segm.perClassAP[c] ?? null) },
                           { label: "box AP", values: CLASSES.map((c) => ev.bbox.perClassAP[c] ?? null) },
                         ]} />
            <table className="mt-3 w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-500"><th /><th className="text-right">AP</th><th className="text-right">AP50</th><th className="text-right">AP75</th></tr></thead>
              <tbody>
                {(["segm", "bbox"] as const).map((k) => (
                  <tr key={k} className="border-t border-slate-100">
                    <td className="py-1">{k === "segm" ? "mask" : "box"}</td>
                    <td className="text-right tabular-nums">{ev[k].AP.toFixed(3)}</td>
                    <td className="text-right tabular-nums">{ev[k].AP50.toFixed(3)}</td>
                    <td className="text-right tabular-nums">{ev[k].AP75.toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-xs text-slate-500">Latency {ev.latencyMs.mean} ms mean / {ev.latencyMs.p95} ms p95 per page on {ev.device} · evaluated {new Date(ev.evaluatedAt).toLocaleString()}</p>
          </>
        ) : <p className="text-sm text-slate-500">No evaluation recorded.</p>}
      </div>

      <div className="card p-5 lg:col-span-2">
        <h2 className="section-title mb-1">Training metrics</h2>
        {history.length > 0 ? (
          <div className="mt-3 grid gap-6 md:grid-cols-2">
            <div>
              <p className="mb-2 text-xs text-slate-500">
                Training loss per epoch (box + seg + cls + dfl) · {history[0].loss.toFixed(2)} → {history[history.length - 1].loss.toFixed(2)}
              </p>
              <LineChart points={history.map((h) => ({ x: h.epoch, y: h.loss }))} xLabel="epoch" yLabel="loss" />
            </div>
            {history.some((h) => typeof h.mask_mAP50_95 === "number") && (
              <div>
                <p className="mb-2 text-xs text-slate-500">
                  Validation mask mAP50-95 per epoch · best {Math.max(...history.map((h) => h.mask_mAP50_95 ?? 0)).toFixed(3)}
                </p>
                <LineChart points={history.filter((h) => typeof h.mask_mAP50_95 === "number").map((h) => ({ x: h.epoch, y: h.mask_mAP50_95! }))}
                           xLabel="epoch" yLabel="mask mAP50-95" color="#059669" />
              </div>
            )}
          </div>
        ) : (
          <p className="mb-2 text-xs text-slate-500">No per-epoch loss history in this manifest (the Colab notebook keeps it in results.csv); validation metrics reported at the end of training:</p>
        )}
        <div className="mt-2 flex flex-wrap gap-2">
          {Object.entries(train).filter(([, v]) => typeof v === "number").map(([k, v]) => (
            <span key={k} className="chip bg-slate-100 text-slate-700">{k} {(v as number).toFixed(3)}</span>
          ))}
        </div>
        <p className="mt-3 break-all font-mono text-[11px] text-slate-400">sha256 {model.sha256} · {model.weightsStorageKey}</p>
      </div>
    </section>
  );
}

function num(v: unknown): number | undefined {
  return typeof v === "number" ? v : undefined;
}

function fmt(v: number | undefined | null) {
  return v == null ? "—" : v.toFixed(3);
}
