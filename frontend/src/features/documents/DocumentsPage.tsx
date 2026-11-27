import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorMessage } from "../../api/client";
import type { AnalyzeOptions, DocumentSummary, ModelsResponse } from "../../api/types";
import { BUSY_STATUSES } from "../../api/types";
import StatusBadge from "../../components/StatusBadge";
import { IconFile, IconInbox, IconSearch, IconUpload } from "../../components/icons";
import { DOC_TYPE_LABELS, formatBytes, timeAgo } from "../../lib/theme";
import { useAuth } from "../auth/AuthContext";
import AnalyzeOptionsForm, { DEFAULT_OPTIONS } from "./AnalyzeOptionsForm";

const ACCEPT = ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.webp";

export default function DocumentsPage() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [models, setModels] = useState<ModelsResponse | null>(null);
  const [options, setOptions] = useState<AnalyzeOptions>(DEFAULT_OPTIONS);
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(() => {
    api.listDocuments({ pageSize: 50, q: q || undefined })
      .then((r) => { setDocs(r.items); setTotal(r.total); })
      .catch((e) => setError(errorMessage(e)));
  }, [q]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    api.models().then((m) => {
      setModels(m);
      const firstAvailable = m.engines.find((e) => e.available)?.engine;
      if (firstAvailable) setOptions((o) => ({ ...o, engine: m.engines.find((e) => e.engine === o.engine)?.available ? o.engine : firstAvailable, confidence: m.defaults.confidence }));
    }).catch(() => undefined);
  }, []);
  // refresh while anything is in flight
  useEffect(() => {
    if (!docs.some((d) => BUSY_STATUSES.includes(d.status))) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [docs, load]);

  async function submit() {
    if (!file) return;
    setError(null);
    setProgress(0);
    try {
      const doc = await api.upload(file, setProgress);
      await api.analyze(doc.id, options);
      navigate(`/documents/${doc.id}`);
    } catch (e) {
      setError(errorMessage(e));
      load();
    } finally {
      setProgress(null);
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDrag(false);
    const f = e.dataTransfer.files?.[0];
    if (f) setFile(f);
  }

  async function remove(id: string) {
    if (!confirm("Delete this document and all its results?")) return;
    try {
      await api.deleteDocument(id);
      load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const noEngine = models && !models.engines.some((e) => e.available);

  return (
    <div className="space-y-5">
    <div>
      <h1 className="page-title">Documents</h1>
      <p className="page-subtitle">Upload PDFs and images, choose the pipeline, then open a document to inspect its regions</p>
    </div>
    <div className="grid gap-6 lg:grid-cols-[420px_1fr]">
      <section className="card h-fit p-5 lg:sticky lg:top-24">
        <h2 className="section-title text-base">Analyze a document</h2>
        <p className="mb-4 text-sm text-slate-500">
          YOLOv8 layout regions → OCR per region → sensitive-data detection → masked output.
        </p>
        {!can("OPERATOR") ? (
          <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-600">Your role is read-only.</p>
        ) : (
          <>
            <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}
                 onClick={() => inputRef.current?.click()}
                 className={`group mb-4 flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-8 text-center transition ${drag ? "border-brand-500 bg-brand-50" : file ? "border-brand-300 bg-brand-50/40" : "border-slate-300 bg-slate-50/50 hover:border-brand-300 hover:bg-brand-50/30"}`}>
              <span className={`mb-2 flex h-11 w-11 items-center justify-center rounded-full transition ${file ? "bg-brand-100 text-brand-600" : "bg-white text-slate-400 shadow-sm ring-1 ring-slate-200 group-hover:text-brand-500"}`}>
                {file ? <IconFile className="h-5 w-5" /> : <IconUpload className="h-5 w-5" />}
              </span>
              {file ? (
                <span className="text-sm font-medium text-slate-800">{file.name} <span className="text-slate-500">({formatBytes(file.size)})</span></span>
              ) : (
                <span className="text-sm text-slate-600">Drop a PDF / image here, or <span className="font-medium text-brand-700 underline decoration-brand-300 underline-offset-2">browse</span></span>
              )}
              <span className="mt-1 text-xs text-slate-400">PDF, PNG, JPEG, TIFF, BMP, WEBP · up to 50 MB · 100 pages</span>
              <input ref={inputRef} type="file" accept={ACCEPT} hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </div>
            <AnalyzeOptionsForm value={options} onChange={setOptions} models={models} />
            {noEngine && (
              <p className="mt-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-800">
                No layout model weights installed yet. Copy <code>best.pt</code> from Colab to <code>models/weights/yolov8_publaynet_seg.pt</code> (see Models page).
              </p>
            )}
            {error && <p className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
            <button className="btn-primary mt-4 w-full py-2.5" disabled={!file || progress !== null || !!noEngine} onClick={submit}>
              {progress !== null ? `Uploading… ${progress}%` : "Upload & analyze"}
            </button>
            {progress !== null && (
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-100">
                <div className="h-full rounded-full bg-gradient-to-r from-brand-500 to-violet-500 transition-all" style={{ width: `${progress}%` }} />
              </div>
            )}
          </>
        )}
      </section>

      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 px-5 py-4">
          <h2 className="section-title text-base">Documents <span className="font-normal text-slate-400">({total})</span></h2>
          <div className="relative ml-auto w-full max-w-xs">
            <IconSearch className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input className="input pl-9" placeholder="Search filename…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        </div>
        {docs.length === 0 ? (
          <div className="flex flex-col items-center gap-2 p-12 text-center text-sm text-slate-500">
            <IconInbox className="h-9 w-9 text-slate-300" />
            {q ? <>No documents match “{q}”.</> : <>No documents yet. Upload one to get started.</>}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="table-head">
                <tr>
                  <th className="px-4 py-3">File</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Pages</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Uploaded</th>
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {docs.map((d) => (
                  <tr key={d.id} className="row-hover">
                    <td className="max-w-[320px] px-4 py-2.5">
                      <div className="flex min-w-0 items-center gap-3">
                        <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-[10px] font-bold uppercase ring-1 ${d.mediaType === "application/pdf" ? "bg-red-50 text-red-600 ring-red-100" : "bg-sky-50 text-sky-600 ring-sky-100"}`}>
                          {d.mediaType === "application/pdf" ? "PDF" : "IMG"}
                        </span>
                        <div className="min-w-0">
                          <Link to={`/documents/${d.id}`} className="block truncate font-medium text-slate-900 hover:text-brand-700 hover:underline">{d.originalFilename}</Link>
                          <div className="text-xs text-slate-400">{formatBytes(d.fileSizeBytes)}</div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{d.docType ? DOC_TYPE_LABELS[d.docType] ?? d.docType : "—"}</td>
                    <td className="px-4 py-2.5 text-slate-600">{d.pageCount}</td>
                    <td className="px-4 py-2.5"><StatusBadge status={d.status} /></td>
                    <td className="px-4 py-2.5 text-slate-500">{timeAgo(d.createdAt)}</td>
                    <td className="px-4 py-2.5 text-right">
                      {can("OPERATOR") && (
                        <button className="rounded-md px-2 py-1 text-xs font-medium text-red-600 transition hover:bg-red-50 disabled:opacity-40" disabled={BUSY_STATUSES.includes(d.status)}
                                onClick={() => remove(d.id)}>Delete</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
    </div>
  );
}
