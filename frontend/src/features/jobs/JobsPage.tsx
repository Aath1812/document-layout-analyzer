import { Fragment, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../../api/client";
import type { Job } from "../../api/types";
import { IconChevronDown, IconInbox, IconRefresh } from "../../components/icons";
import StatusBadge from "../../components/StatusBadge";
import { timeAgo } from "../../lib/theme";
import { useAuth } from "../auth/AuthContext";

const FILTERS = ["ALL", "QUEUED", "PROCESSING", "COMPLETED", "FAILED"] as const;
type Filter = (typeof FILTERS)[number];

const secs = (a: string | null, b: string | null) =>
  a && b ? `${((new Date(b).getTime() - new Date(a).getTime()) / 1000).toFixed(1)} s` : "—";

/** Spec §4.1 "Inference Jobs (Worker Logs, Failure Retries)". */
export default function JobsPage() {
  const { can } = useAuth();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [filter, setFilter] = useState<Filter>("ALL");
  const [open, setOpen] = useState<string | null>(null);
  const [detail, setDetail] = useState<Record<string, Job>>({});
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    () =>
      api.jobs(100, filter === "ALL" ? undefined : filter)
        .then((j) => { setJobs(j); setLoaded(true); })
        .catch((e) => setError(errorMessage(e))),
    [filter],
  );

  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [load]);

  async function toggle(id: string) {
    if (open === id) return setOpen(null);
    setOpen(id);
    try {
      const d = await api.job(id);
      setDetail((m) => ({ ...m, [id]: d }));
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function retry(id: string) {
    try {
      await api.retryJob(id);
      load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const failed = jobs.filter((j) => j.status === "FAILED").length;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <h1 className="page-title">Inference jobs</h1>
          <p className="page-subtitle">Database-backed queue · automatic retry on worker failure · expand a job for its worker log</p>
        </div>
        <div className="segmented ml-auto">
          {FILTERS.map((f) => (
            <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)} className="!normal-case">
              {f === "ALL" ? "All" : f.charAt(0) + f.slice(1).toLowerCase()}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {failed > 0 && filter !== "FAILED" && (
        <p className="rounded-lg border border-red-100 bg-red-50/70 px-3 py-2 text-sm text-red-700">
          {failed} failed job{failed > 1 ? "s" : ""} — expand for the worker log{can("OPERATOR") ? " or press Retry" : ""}.
        </p>
      )}

      <section className="card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="table-head">
              <tr>
                <th className="w-8 px-3 py-3" />
                <th className="px-4 py-3">Job</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Engine</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Progress</th>
                <th className="px-4 py-3">Attempts</th>
                <th className="px-4 py-3">Queued</th>
                <th className="px-4 py-3">Duration</th>
                <th className="px-4 py-3">Error</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {jobs.map((j) => {
                const isOpen = open === j.id;
                const log = detail[j.id]?.attemptsLog ?? [];
                return (
                  <Fragment key={j.id}>
                    <tr className={`row-hover ${isOpen ? "bg-brand-50/40" : ""}`}>
                      <td className="px-3 py-2.5">
                        <button className="icon-btn h-7 w-7" aria-label={isOpen ? "Hide worker log" : "Show worker log"}
                                aria-expanded={isOpen} onClick={() => toggle(j.id)}>
                          <IconChevronDown className={`h-4 w-4 transition ${isOpen ? "rotate-180" : ""}`} />
                        </button>
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs">
                        <Link className="text-brand-700 hover:underline" to={`/documents/${j.documentId}`}>{j.id.slice(0, 8)}</Link>
                      </td>
                      <td className="px-4 py-2.5"><span className="chip bg-slate-100 text-slate-600">{j.jobType}</span></td>
                      <td className="px-4 py-2.5">{String(j.options.engine ?? "yolo")}</td>
                      <td className="px-4 py-2.5"><StatusBadge status={j.status} /></td>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <div className="h-1.5 w-20 overflow-hidden rounded-full bg-slate-100">
                            <div className={`h-full rounded-full ${j.status === "FAILED" ? "bg-red-400" : "bg-brand-500"}`}
                                 style={{ width: `${Math.round(j.progress * 100)}%` }} />
                          </div>
                          <span className="tabular-nums text-slate-600">{Math.round(j.progress * 100)}%</span>
                        </div>
                        {j.stage && <div className="mt-0.5 text-xs text-slate-400">{j.stage}</div>}
                      </td>
                      <td className="px-4 py-2.5 tabular-nums">{j.attempts}/{j.maxAttempts}</td>
                      <td className="px-4 py-2.5 text-slate-500">{timeAgo(j.queuedAt)}</td>
                      <td className="px-4 py-2.5 tabular-nums text-slate-500">{secs(j.startedAt, j.completedAt)}</td>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <span className="max-w-xs truncate text-xs text-red-600" title={j.errorMessage ?? ""}>{j.errorMessage?.split("\n")[0]}</span>
                          {j.status === "FAILED" && can("OPERATOR") && (
                            <button className="btn-secondary px-2.5 py-1 text-xs" onClick={() => retry(j.id)}>
                              <IconRefresh className="h-3.5 w-3.5" />Retry
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                    {isOpen && (
                      <tr className="bg-slate-50/70">
                        <td />
                        <td colSpan={9} className="px-4 pb-4 pt-1">
                          <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Worker log</p>
                          {!detail[j.id] ? (
                            <p className="text-xs text-slate-500">Loading…</p>
                          ) : log.length === 0 ? (
                            <p className="text-xs text-slate-500">No attempts yet — the job is waiting for a worker.</p>
                          ) : (
                            <ol className="space-y-1.5">
                              {log.map((a) => (
                                <li key={a.attemptNumber} className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-sm">
                                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                                    <span className="font-semibold text-slate-700">Attempt {a.attemptNumber}</span>
                                    <StatusBadge status={a.status} />
                                    <span className="text-slate-500">worker <span className="font-mono text-slate-700">{a.workerId ?? "—"}</span></span>
                                    <span className="text-slate-500">started {new Date(a.startedAt).toLocaleString()}</span>
                                    <span className="text-slate-500">took {secs(a.startedAt, a.finishedAt)}</span>
                                  </div>
                                  {a.errorMessage && (
                                    <pre className="mt-1.5 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-red-50 p-2 font-mono text-[11px] text-red-700">{a.errorMessage}</pre>
                                  )}
                                </li>
                              ))}
                            </ol>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
          {loaded && !jobs.length && (
            <div className="flex flex-col items-center gap-2 p-12 text-center text-sm text-slate-500">
              <IconInbox className="h-8 w-8 text-slate-300" />
              {filter === "ALL" ? "No jobs yet." : `No ${filter.toLowerCase()} jobs.`}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
