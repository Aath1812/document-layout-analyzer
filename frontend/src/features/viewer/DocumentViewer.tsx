import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, errorMessage, saveBlob } from "../../api/client";
import type { AnalyzeOptions, DocumentDetail, Job, LayoutClass, ModelsResponse, PageRegions } from "../../api/types";
import { BUSY_STATUSES } from "../../api/types";
import StatusBadge from "../../components/StatusBadge";
import {
  IconChevronLeft, IconChevronRight, IconFile, IconHand, IconPanelRight, IconRefresh, IconScan, IconShield,
} from "../../components/icons";
import { CLASS_COLORS, DOC_TYPE_LABELS, ENTITY_LABELS } from "../../lib/theme";
import { useAuth } from "../auth/AuthContext";
import AnalyzeOptionsForm, { DEFAULT_OPTIONS } from "../documents/AnalyzeOptionsForm";
import Inspector from "./Inspector";
import PageCanvas, { type Layers } from "../canvas/PageCanvas";

const CLASSES: LayoutClass[] = ["text", "title", "list", "table", "figure"];

function useImage(blob: Blob | null) {
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  useEffect(() => {
    if (!blob) return setImg(null);
    const url = URL.createObjectURL(blob);
    const el = new Image();
    el.onload = () => setImg(el);
    el.src = url;
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  return img;
}

export default function DocumentViewer() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { can } = useAuth();
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [pageNo, setPageNo] = useState(1);
  const [data, setData] = useState<PageRegions | null>(null);
  const [variant, setVariant] = useState<"original" | "redacted">("original");
  const [blob, setBlob] = useState<Blob | null>(null);
  const [layers, setLayers] = useState<Layers>({ boxes: true, masks: true, labels: true, ocr: false, pii: true });
  const [minConf, setMinConf] = useState(0);
  const [hidden, setHidden] = useState<Set<LayoutClass>>(new Set());
  const [zoom, setZoom] = useState(1);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showRerun, setShowRerun] = useState(false);
  const [models, setModels] = useState<ModelsResponse | null>(null);
  const [rerunOpts, setRerunOpts] = useState<AnalyzeOptions>(DEFAULT_OPTIONS);
  const [renderMs, setRenderMs] = useState<number | null>(null);
  // spec §4.2 "Inspection Drawer: collapsible sidebar" — remembered per browser (storage may be unavailable)
  const [inspectorOpen, setInspectorOpen] = useState<boolean>(() => {
    try {
      return localStorage.getItem("dla.inspectorOpen") !== "0";
    } catch {
      return true;
    }
  });
  const toggleInspector = () =>
    setInspectorOpen((o) => {
      try {
        localStorage.setItem("dla.inspectorOpen", o ? "0" : "1");
      } catch {
        /* storage unavailable: keep the in-memory state only */
      }
      return !o;
    });
  const onRendered = useCallback((ms: number) => setRenderMs(ms), []);
  const image = useImage(blob);

  const loadDoc = useCallback(() => {
    return api.getDocument(id).then((d) => {
      setDoc(d);
      setJob(d.latestJob);
      return d;
    }).catch((e) => { setError(errorMessage(e)); return null; });
  }, [id]);

  useEffect(() => { loadDoc(); api.models().then(setModels).catch(() => undefined); }, [loadDoc]);

  // poll the active job
  const jobActive = job && (job.status === "QUEUED" || job.status === "PROCESSING");
  const hasPages = (doc?.pages.length ?? 0) > 0;
  useEffect(() => {
    if (!job || !jobActive) return;
    const t = setInterval(async () => {
      try {
        const j = await api.job(job.id);
        setJob(j);
        if (j.status === "COMPLETED" || j.status === "FAILED") {
          // /analyze = SEGMENTATION then a chained OCR job: loadDoc() switches to doc.latestJob if one follows
          const d = await loadDoc();
          const followUp = d?.latestJob && d.latestJob.id !== j.id && (d.latestJob.status === "QUEUED" || d.latestJob.status === "PROCESSING");
          if (!followUp && d?.latestRun?.hasRedactedPdf && j.status === "COMPLETED") setVariant("redacted");
        }
      } catch (e) {
        setError(errorMessage(e));
      }
    }, 1000);
    return () => clearInterval(t);
  }, [job, jobActive, loadDoc]);

  // The OCR job writes its lines, sensitive entities and redacted page into the SAME run as the segmentation job,
  // so the run id alone does not change when OCR finishes. Refetch whenever the run's content changes.
  const runVersion = `${doc?.latestRunId ?? ""}|${doc?.status ?? ""}|${doc?.latestRun?.hasRedactedPdf ?? false}|${doc?.latestRun?.modelVersions.ocr ?? ""}`;

  // page data
  useEffect(() => {
    if (!doc || !doc.pages.length) return; // pages are rendered by the worker when segmentation starts
    setSelected(null);
    api.pageRegions(id, pageNo).then(setData).catch((e) => setError(errorMessage(e)));
  }, [id, pageNo, runVersion, doc?.pages.length]); // eslint-disable-line react-hooks/exhaustive-deps

  // page image
  useEffect(() => {
    if (!doc || !doc.pages.length) return;
    const v = variant === "redacted" && doc.latestRun?.hasRedactedPdf ? "redacted" : "original";
    api.pageImage(id, pageNo, v).then(setBlob).catch(() => api.pageImage(id, pageNo, "original").then(setBlob));
  }, [id, pageNo, variant, runVersion, doc?.pages.length]); // eslint-disable-line react-hooks/exhaustive-deps

  async function rerun() {
    try {
      const r = await api.analyze(id, rerunOpts);
      setShowRerun(false);
      setVariant("original");
      setJob(await api.job(r.jobId));
      loadDoc();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function runOcr() {
    try {
      const opts = { ...DEFAULT_OPTIONS, ...(doc?.latestRun?.options as Partial<AnalyzeOptions> | undefined), redact: true };
      const r = await api.ocr(id, opts);
      setJob(await api.job(r.jobId));
      loadDoc();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function download(kind: "pdf" | "json") {
    if (!doc) return;
    const stem = doc.originalFilename.replace(/\.[^.]+$/, "");
    try {
      if (kind === "pdf") saveBlob(await api.redactedPdf(id), `${stem}.redacted.pdf`);
      else saveBlob(new Blob([JSON.stringify(await api.exportJson(id), null, 2)], { type: "application/json" }), `${stem}.layout.json`);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  if (!doc) return <p className="p-10 text-center text-slate-500">{error ?? "Loading…"}</p>;
  const run = doc.latestRun;
  const s = run?.summary;

  return (
    <div className="space-y-4">
      {/* header */}
      <div className="flex flex-wrap items-center gap-3">
        <button className="icon-btn h-9 w-9" onClick={() => navigate("/documents")} aria-label="Back" title="Back to documents">
          <IconChevronLeft className="h-5 w-5" />
        </button>
        <div className="min-w-0">
          <div className="flex items-center gap-2.5">
            <h1 className="page-title truncate">{doc.originalFilename}</h1>
            <StatusBadge status={jobActive ? (job!.jobType === "OCR" ? "OCR_PENDING" : job!.status) : doc.status} />
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            {doc.pageCount} page{doc.pageCount > 1 ? "s" : ""} · {doc.mediaType}
            {doc.docType && <> · <b className="font-semibold text-slate-700">{DOC_TYPE_LABELS[doc.docType] ?? doc.docType}</b> ({Math.round((doc.docTypeConfidence ?? 0) * 100)}%)</>}
          </p>
        </div>
        <div className="ml-auto flex flex-wrap gap-2">
          {can("OPERATOR") && run && !run.modelVersions.ocr && !jobActive && !BUSY_STATUSES.includes(doc.status) && (
            <button className="btn-primary" onClick={runOcr} title="POST /documents/{id}/ocr — OCR + sensitive-data masking over these regions"><IconScan className="h-4 w-4" />Run OCR</button>
          )}
          {can("OPERATOR") && <button className="btn-secondary" disabled={!!jobActive} onClick={() => { setRerunOpts({ ...DEFAULT_OPTIONS, ...(run?.options as Partial<AnalyzeOptions> | undefined) }); setShowRerun((v) => !v); }}><IconRefresh className="h-4 w-4" />Re-analyze</button>}
          <button className="btn-secondary" disabled={!run} onClick={() => download("json")}><IconFile className="h-4 w-4" />Export JSON</button>
          <button className="btn-primary" disabled={!run?.hasRedactedPdf} onClick={() => download("pdf")}><IconShield className="h-4 w-4" />Download redacted PDF</button>
        </div>
      </div>

      {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error} <button className="ml-2 underline" onClick={() => setError(null)}>dismiss</button></p>}

      {showRerun && (
        <div className="card animate-fade-up p-5">
          <AnalyzeOptionsForm value={rerunOpts} onChange={setRerunOpts} models={models} />
          <div className="mt-4 flex justify-end gap-2">
            <button className="btn-secondary" onClick={() => setShowRerun(false)}>Cancel</button>
            <button className="btn-primary" onClick={rerun}>{rerunOpts.mode === "segment" ? "Run segmentation" : "Run analysis"}</button>
          </div>
        </div>
      )}

      {job && jobActive && (
        <div className="card border-brand-100 p-4">
          <div className="mb-2 flex justify-between text-sm">
            <span className="flex items-center gap-2 font-medium text-slate-800">
              <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
              {job.stage ?? "queued"}
            </span>
            <span className="text-slate-500">{Math.round(job.progress * 100)}% · attempt {Math.max(job.attempts, 1)}/{job.maxAttempts}</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-slate-100">
            <div className="h-full rounded-full bg-gradient-to-r from-brand-500 to-violet-500 transition-all" style={{ width: `${Math.max(3, job.progress * 100)}%` }} />
          </div>
        </div>
      )}
      {job?.status === "FAILED" && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          <b>{job.jobType === "OCR" ? "OCR" : job.jobType === "SEGMENTATION" ? "Segmentation" : "Analysis"} failed:</b> <span className="whitespace-pre-wrap">{job.errorMessage?.split("\n")[0]}</span>
          {can("OPERATOR") && <button className="ml-3 underline" onClick={async () => setJob(await api.retryJob(job.id))}>Retry</button>}
        </div>
      )}

      {/* summary */}
      {run && s && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Stat label="Layout engine" value={run.engine} hint={run.modelVersions.layout} />
          <Stat label="Regions" value={String(s.regions ?? 0)} hint={Object.entries(s.byClass ?? {}).map(([k, v]) => `${k} ${v}`).join(" · ")} />
          <Stat label="OCR lines" value={String(s.lines ?? 0)} hint={run.modelVersions.ocr} />
          <Stat label="Sensitive items" value={String(s.pii ?? 0)} hint={Object.entries(s.byEntity ?? {}).map(([k, v]) => `${ENTITY_LABELS[k] ?? k} ${v}`).join(" · ")} accent={!!s.pii} />
          <Stat label="Processing time" value={`${(run.inferenceMs / 1000).toFixed(1)} s`} hint={`${run.device} · ${Object.entries(s.timingsMs ?? {}).map(([k, v]) => `${k} ${(v / 1000).toFixed(1)}s`).join(" · ")}`} />
        </div>
      )}

      <div className={`grid gap-4 ${inspectorOpen ? "xl:grid-cols-[minmax(0,1fr)_400px]" : "grid-cols-1"}`}>
        <div className="min-w-0 space-y-3">
          {/* control rail (spec §4.2): pages · image variant · layer toggles · confidence · zoom/pan · inspector */}
          <div className="card flex flex-wrap items-center gap-x-4 gap-y-3 px-4 py-3 text-sm">
            <div className="flex items-center gap-1.5">
              <button className="icon-btn" aria-label="Previous page" disabled={pageNo <= 1} onClick={() => setPageNo((p) => p - 1)}>
                <IconChevronLeft className="h-4 w-4" />
              </button>
              <span className="w-24 text-center font-medium tabular-nums text-slate-700">Page {pageNo} / {doc.pageCount}</span>
              <button className="icon-btn" aria-label="Next page" disabled={pageNo >= doc.pageCount} onClick={() => setPageNo((p) => p + 1)}>
                <IconChevronRight className="h-4 w-4" />
              </button>
            </div>
            <span className="hidden h-6 w-px bg-slate-200 sm:block" />
            <div className="segmented">
              {(["original", "redacted"] as const).map((v) => (
                <button key={v} aria-pressed={variant === v} disabled={v === "redacted" && !run?.hasRedactedPdf}
                        className="disabled:cursor-not-allowed disabled:opacity-40" onClick={() => setVariant(v)}>{v}</button>
              ))}
            </div>
            <span className="hidden h-6 w-px bg-slate-200 sm:block" />
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              {(Object.keys(layers) as (keyof Layers)[]).map((k) => (
                <label key={k} className="flex cursor-pointer select-none items-center gap-1.5 capitalize text-slate-700">
                  <input type="checkbox" checked={layers[k]} onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} />
                  {k === "pii" ? "sensitive" : k === "ocr" ? "OCR lines" : k}
                </label>
              ))}
            </div>
            <span className="hidden h-6 w-px bg-slate-200 sm:block" />
            <label className="flex items-center gap-2 text-slate-700">
              <span className="w-24 tabular-nums">min conf {minConf.toFixed(2)}</span>
              <input type="range" className="w-28" min={0} max={1} step={0.05} value={minConf} onChange={(e) => setMinConf(Number(e.target.value))} />
            </label>
            <div className="ml-auto flex items-center gap-1.5">
              <button className="icon-btn" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.25, z / 1.25))}>−</button>
              <button className="w-14 rounded-md py-1 text-center text-xs font-medium tabular-nums text-slate-600 hover:bg-slate-100"
                      title="Fit to width" onClick={() => setZoom(1)}>{Math.round(zoom * 100)}%</button>
              <button className="icon-btn" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(4, z * 1.25))}>+</button>
              <span className="ml-1 hidden items-center gap-1 text-xs text-slate-400 2xl:inline-flex" title="Drag the page to pan when zoomed in">
                <IconHand className="h-3.5 w-3.5" />drag to pan
              </span>
              <button className={`icon-btn ml-1 ${inspectorOpen ? "border-brand-200 bg-brand-50 text-brand-700" : ""}`}
                      aria-label={inspectorOpen ? "Hide inspector" : "Show inspector"} aria-pressed={inspectorOpen}
                      title={inspectorOpen ? "Hide inspector" : "Show inspector"} onClick={toggleInspector}>
                <IconPanelRight className="h-4 w-4" />
              </button>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            {CLASSES.map((c) => {
              const off = hidden.has(c);
              const count = data?.regions.filter((r) => r.className === c && r.confidence >= minConf).length ?? 0;
              return (
                <button key={c} onClick={() => { const n = new Set(hidden); if (off) n.delete(c); else n.add(c); setHidden(n); }}
                        aria-pressed={!off} title={off ? `Show ${c}` : `Hide ${c}`}
                        className={`chip border px-2.5 py-1 capitalize shadow-sm transition hover:brightness-110 ${off ? "border-slate-200 bg-white text-slate-400 line-through shadow-none" : "border-transparent text-white"}`}
                        style={off ? undefined : { background: CLASS_COLORS[c] }}>
                  {c} {count}
                </button>
              );
            })}
            <span className="chip border border-pink-200 bg-pink-50 px-2.5 py-1 text-pink-700">sensitive {data?.entities.length ?? 0}</span>
          </div>
          {hasPages ? (
            <PageCanvas image={image} data={data} layers={layers} minConfidence={minConf} hiddenClasses={hidden} zoom={zoom}
                        selectedId={selected} onSelect={setSelected} onRendered={onRendered} />
          ) : (
            <div className="card flex h-64 items-center justify-center p-6 text-center text-sm text-slate-500">
              {jobActive ? "The worker is rendering the pages…" : "Pages are rendered by the inference worker when segmentation runs. Start an analysis to view them."}
            </div>
          )}
          {renderMs !== null && (
            <p className="mt-1 text-right text-[11px] text-slate-400" title="OBJ-004: Canvas/SVG render < 500 ms">
              canvas render {renderMs.toFixed(0)} ms {renderMs < 500 ? "✓ < 500 ms" : "⚠ over 500 ms budget"}
            </p>
          )}
        </div>
        {inspectorOpen && <Inspector data={data} minConfidence={minConf} selectedId={selected} onSelect={setSelected} />}
      </div>
      <p className="text-xs text-slate-400">Document ID <span className="font-mono">{doc.id}</span> · SHA-256 <span className="font-mono">{doc.sha256Hash.slice(0, 16)}…</span> · <Link to="/jobs" className="underline">job history</Link></p>
    </div>
  );
}

function Stat({ label, value, hint, accent }: { label: string; value: string; hint?: string; accent?: boolean }) {
  return (
    <div className={`card p-4 ${accent ? "border-pink-100 bg-gradient-to-br from-white to-pink-50/60" : ""}`}>
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tracking-tight ${accent ? "text-pink-600" : "text-slate-900"}`}>{value}</div>
      {hint && <div className="mt-0.5 truncate text-xs text-slate-400" title={hint}>{hint}</div>}
    </div>
  );
}
