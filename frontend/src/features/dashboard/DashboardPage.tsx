import { useEffect, useState, type SVGProps } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../../api/client";
import type { LayoutClass, Stats } from "../../api/types";
import { BarList, ColumnSeries } from "../../components/charts";
import StatusBadge from "../../components/StatusBadge";
import { IconClock, IconCpu, IconFile, IconLayers, IconPages, IconShield, IconUpload } from "../../components/icons";
import { CLASS_COLORS, DOC_TYPE_LABELS, ENTITY_LABELS, timeAgo } from "../../lib/theme";

const CLASSES: LayoutClass[] = ["text", "title", "list", "table", "figure"];

/** Spec §4.1 Dashboard: overview, usage, job statuses — plus §14 class-distribution drift. */
export default function DashboardPage() {
  const [s, setS] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [days, setDays] = useState(14);

  useEffect(() => {
    let alive = true;
    const load = () => api.stats(days).then((d) => alive && setS(d)).catch((e) => alive && setError(errorMessage(e)));
    load();
    const t = setInterval(load, 5000);
    return () => { alive = false; clearInterval(t); };
  }, [days]);

  if (error) return <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>;
  if (!s) return <DashboardSkeleton />;
  const t = s.totals;
  const regionTotal = CLASSES.reduce((a, c) => a + (s.regionsByClass[c] ?? 0), 0);
  const entities = Object.entries(s.entitiesByType).sort((a, b) => b[1] - a[1]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <h1 className="page-title">Dashboard</h1>
          <p className="page-subtitle">Processing overview, queue health and model drift</p>
        </div>
        <div className="ml-auto flex items-center gap-2 text-sm text-slate-600">
          Window
          <select className="input w-auto py-1.5" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[7, 14, 30, 90].map((d) => <option key={d} value={d}>last {d} days</option>)}
          </select>
          <Link to="/documents" className="btn-primary"><IconUpload className="h-4 w-4" />Upload documents</Link>
        </div>
      </div>

      {/* overview */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Tile label="Documents" value={t.documents} Icon={IconFile} tone="brand" />
        <Tile label="Pages" value={t.pages} Icon={IconPages} tone="sky" />
        <Tile label="Inference runs" value={t.runs} Icon={IconCpu} tone="violet" />
        <Tile label="Layout regions" value={t.regions} Icon={IconLayers} tone="emerald" />
        <Tile label="Sensitive items" value={t.sensitiveEntities} Icon={IconShield} tone="pink" />
        <Tile label="Queue" value={t.queueDepth} hint={`${t.processing} processing`} Icon={IconClock} tone="amber" />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <section className="card p-5">
          <h2 className="section-title mb-1">Usage</h2>
          <p className="mb-3 text-xs text-slate-500">Inference runs per day · hover a day for uploads and mean processing time</p>
          <ColumnSeries rows={s.usage.map((u) => ({
            label: u.date, value: u.runs,
            hint: `${u.runs} runs · ${u.uploads} uploads${u.avgInferenceMs != null ? ` · avg ${(u.avgInferenceMs / 1000).toFixed(1)} s` : ""}`,
          }))} />
        </section>

        <section className="card p-5">
          <h2 className="section-title mb-3">Job statuses</h2>
          <div className="mb-4 flex flex-wrap gap-2">
            {["QUEUED", "PROCESSING", "COMPLETED", "FAILED"].map((k) => (
              <span key={k} className="flex items-center gap-1.5 text-sm"><StatusBadge status={k} /> <b className="tabular-nums">{s.jobsByStatus[k] ?? 0}</b></span>
            ))}
            <span className="ml-auto text-xs text-slate-500">
              {Object.entries(s.jobsByType).map(([k, v]) => `${k.toLowerCase()} ${v}`).join(" · ") || "no jobs yet"}
            </span>
          </div>
          <ul className="divide-y divide-slate-100 text-sm">
            {s.recentJobs.map((j) => (
              <li key={j.id} className="flex items-center gap-2 py-2">
                <StatusBadge status={j.status} />
                <span className="chip bg-slate-100 text-slate-600">{j.jobType}</span>
                <Link to={`/documents/${j.documentId}`} className="min-w-0 truncate font-medium text-slate-800 hover:text-brand-700 hover:underline">{j.filename}</Link>
                <span className="ml-auto flex-none text-xs text-slate-400">{timeAgo(j.queuedAt)}</span>
              </li>
            ))}
            {s.recentJobs.length === 0 && <li className="py-3 text-center text-slate-500">No jobs yet.</li>}
          </ul>
        </section>

        <section className="card p-5">
          <h2 className="section-title mb-1">Detected regions by class</h2>
          <p className="mb-3 text-xs text-slate-500">{regionTotal} regions in the last {days} days</p>
          <BarList rows={CLASSES.map((c) => ({ label: c, value: s.regionsByClass[c] ?? 0, color: CLASS_COLORS[c] }))} />
        </section>

        <section className="card p-5">
          <h2 className="section-title mb-1">Data drift</h2>
          {s.drift ? (
            <>
              <p className="mb-3 text-xs text-slate-500">
                D<sub>drift</sub> = Σ<sub>c</sub> |P<sub>inference</sub>(c) − P<sub>baseline</sub>(c)| over {s.drift.regions} regions vs the PubLayNet
                evaluation baseline (0 = same mix, 2 = disjoint).
              </p>
              <div className="mb-3 flex items-baseline gap-2">
                <span className="text-3xl font-semibold tabular-nums text-slate-900">{s.drift.value.toFixed(3)}</span>
                <span className={`chip ${s.drift.value < 0.3 ? "bg-emerald-100 text-emerald-800" : s.drift.value < 0.6 ? "bg-amber-100 text-amber-800" : "bg-red-100 text-red-800"}`}>
                  {s.drift.value < 0.3 ? "✓ in distribution" : s.drift.value < 0.6 ? "! moderate shift" : "⚠ strong shift"}
                </span>
              </div>
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-slate-500"><th>class</th><th className="text-right">now</th><th className="text-right">baseline</th></tr></thead>
                <tbody>
                  {CLASSES.map((c) => (
                    <tr key={c} className="border-t border-slate-100">
                      <td className="py-1 capitalize"><span className="mr-1.5 inline-block h-2.5 w-2.5 rounded-sm" style={{ background: CLASS_COLORS[c] }} />{c}</td>
                      <td className="text-right tabular-nums">{(s.drift!.current[c] * 100).toFixed(1)}%</td>
                      <td className="text-right tabular-nums text-slate-500">{((s.drift!.baseline[c] ?? 0) * 100).toFixed(1)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-2 text-xs text-slate-500">ID cards and contracts are not PubLayNet-like, so drift is expected when they dominate.</p>
            </>
          ) : (
            <p className="text-sm text-slate-500">Needs analysed documents and an evaluated production model (Model evaluation page).</p>
          )}
        </section>

        <section className="card p-5">
          <h2 className="section-title mb-3">Sensitive data found</h2>
          {entities.length ? (
            <BarList rows={entities.slice(0, 10).map(([k, v]) => ({ label: ENTITY_LABELS[k] ?? k, value: v, color: "#db2777" }))} />
          ) : <p className="text-sm text-slate-500">None yet.</p>}
        </section>

        <section className="card p-5">
          <h2 className="section-title mb-3">Documents</h2>
          <div className="mb-3 flex flex-wrap gap-2">
            {Object.entries(s.documentsByStatus).map(([k, v]) => (
              <span key={k} className="flex items-center gap-1.5 text-sm"><StatusBadge status={k} /> <b className="tabular-nums">{v}</b></span>
            ))}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(s.documentTypes).map(([k, v]) => (
              <span key={k} className="chip bg-slate-100 text-slate-700">{DOC_TYPE_LABELS[k] ?? k} · {v}</span>
            ))}
          </div>
          <h3 className="mb-1 mt-4 text-sm font-semibold">Production models</h3>
          <ul className="text-sm">
            {s.productionModels.map((m) => (
              <li key={m.id} className="flex justify-between gap-2 border-t border-slate-100 py-1">
                <span className="min-w-0 truncate font-mono text-xs">{m.version}</span>
                <span className="flex-none tabular-nums text-slate-600">{m.mIoU != null ? `mIoU ${m.mIoU.toFixed(3)}` : "not evaluated"}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}

const TONES = {
  brand: "bg-brand-50 text-brand-600 ring-brand-100",
  sky: "bg-sky-50 text-sky-600 ring-sky-100",
  violet: "bg-violet-50 text-violet-600 ring-violet-100",
  emerald: "bg-emerald-50 text-emerald-600 ring-emerald-100",
  pink: "bg-pink-50 text-pink-600 ring-pink-100",
  amber: "bg-amber-50 text-amber-600 ring-amber-100",
} as const;

function Tile({ label, value, hint, Icon, tone }: {
  label: string; value: number; hint?: string; Icon: (p: SVGProps<SVGSVGElement>) => JSX.Element; tone: keyof typeof TONES;
}) {
  return (
    <div className="card card-hover p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</div>
        <span className={`flex h-8 w-8 items-center justify-center rounded-lg ring-1 ${TONES[tone]}`}>
          <Icon className="h-4 w-4" />
        </span>
      </div>
      <div className="mt-1 text-3xl font-semibold tabular-nums tracking-tight text-slate-900">{value.toLocaleString()}</div>
      {hint && <div className="text-xs text-slate-400">{hint}</div>}
    </div>
  );
}

function DashboardSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading dashboard">
      <div className="h-10 w-64 animate-pulse rounded-lg bg-slate-200/70" />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {Array.from({ length: 6 }, (_, i) => <div key={i} className="card h-24 animate-pulse bg-slate-100/60" />)}
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {Array.from({ length: 4 }, (_, i) => <div key={i} className="card h-64 animate-pulse bg-slate-100/60" />)}
      </div>
    </div>
  );
}
