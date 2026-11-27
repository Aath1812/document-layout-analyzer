import { Fragment, useState } from "react";
import type { Entity, PageRegions, Region } from "../../api/types";
import { CLASS_COLORS, ENTITY_LABELS, PII_COLOR } from "../../lib/theme";

type Tab = "regions" | "sensitive" | "text";

export default function Inspector({
  data,
  minConfidence,
  selectedId,
  onSelect,
}: {
  data: PageRegions | null;
  minConfidence: number;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
}) {
  const [tab, setTab] = useState<Tab>("regions");
  const [sortBy, setSortBy] = useState<"confidence" | "reading">("confidence");
  const regions = (data?.regions ?? []).filter((r) => r.confidence >= minConfidence);
  const selected = regions.find((r) => r.id === selectedId) ?? null;
  const entities = data?.entities ?? [];
  const unassigned = (data?.lines ?? []).filter((l) => !l.regionId);

  return (
    <div className="card flex max-h-[calc(100vh-150px)] animate-fade-up flex-col overflow-hidden xl:sticky xl:top-24">
      <div className="flex items-center justify-between px-4 pt-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
        Region inspector
        <span className="font-normal normal-case tracking-normal">click a region on the page or in the list</span>
      </div>
      <div className="flex border-b border-slate-200 px-2 text-sm">
        {(
          [
            ["regions", `Regions (${regions.length})`],
            ["sensitive", `Sensitive (${entities.length})`],
            ["text", "Text"],
          ] as [Tab, string][]
        ).map(([k, label]) => (
          <button key={k} onClick={() => setTab(k)}
                  aria-selected={tab === k} role="tab"
                  className={`-mb-px flex-1 border-b-2 px-3 py-2.5 font-medium transition ${tab === k ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-800"}`}>
            {label}
          </button>
        ))}
      </div>
      <div className="flex-1 overflow-y-auto p-3">
        {!data?.runId && <p className="p-4 text-center text-sm text-slate-500">No analysis results for this page yet.</p>}
        {tab === "regions" && data?.runId && (
          <>
            {selected && <RegionDetail region={selected} entities={entities.filter((e) => e.regionId === selected.id)} />}
            <div className="mb-2 flex items-center justify-end gap-1.5 text-xs text-slate-500">
              sort by
              <select className="rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-slate-700 shadow-sm" value={sortBy} onChange={(e) => setSortBy(e.target.value as "confidence" | "reading")}>
                <option value="confidence">confidence</option>
                <option value="reading">reading order</option>
              </select>
            </div>
            <ul className="space-y-1">
              {[...regions].sort((a, b) => (sortBy === "confidence" ? b.confidence - a.confidence : a.readingOrder - b.readingOrder)).map((r) => (
                <li key={r.id}>
                  <button onClick={() => onSelect(r.id === selectedId ? null : r.id)}
                          className={`group flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm transition ${r.id === selectedId ? "bg-brand-50 ring-1 ring-brand-200" : "hover:bg-slate-50"}`}>
                    <span className="h-2.5 w-2.5 flex-none rounded-sm" style={{ background: CLASS_COLORS[r.className] }} />
                    <span className="w-6 text-xs text-slate-400">#{r.readingOrder + 1}</span>
                    <span className="font-medium capitalize text-slate-800">{r.className}</span>
                    <span className="min-w-0 truncate text-xs text-slate-500">{r.text?.split("\n")[0] ?? ""}</span>
                    {r.piiCount > 0 && <span className="chip ml-auto flex-none bg-pink-100 text-pink-700">{r.piiCount} PII</span>}
                    <span className={`flex flex-none items-center gap-1.5 text-xs tabular-nums text-slate-500 ${r.piiCount > 0 ? "" : "ml-auto"}`}>
                      <span className="h-1 w-10 overflow-hidden rounded-full bg-slate-100">
                        <span className="block h-full rounded-full" style={{ width: `${r.confidence * 100}%`, background: CLASS_COLORS[r.className] }} />
                      </span>
                      {(r.confidence * 100).toFixed(0)}%
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
        {tab === "sensitive" && data?.runId && <EntityList entities={entities} regions={regions} onSelect={onSelect} />}
        {tab === "text" && data?.runId && (
          <div className="space-y-3 text-sm">
            {[...regions].sort((a, b) => a.readingOrder - b.readingOrder).filter((r) => r.text).map((r) => (
              <div key={r.id} className="rounded-lg border border-slate-200 bg-white p-2.5 shadow-sm" style={{ borderLeft: `3px solid ${CLASS_COLORS[r.className]}` }}>
                <div className="mb-1 flex items-center gap-2 text-xs font-semibold uppercase" style={{ color: CLASS_COLORS[r.className] }}>
                  #{r.readingOrder + 1} {r.className}
                </div>
                <p className="whitespace-pre-wrap text-slate-800">{r.text}</p>
              </div>
            ))}
            {unassigned.length > 0 && (
              <div className="rounded-lg border border-dashed border-slate-300 p-2.5">
                <div className="mb-1 text-xs font-semibold uppercase text-slate-500">Outside detected regions</div>
                <p className="whitespace-pre-wrap text-slate-700">{unassigned.map((l) => l.text).join("\n")}</p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function RegionDetail({ region, entities }: { region: Region; entities: Entity[] }) {
  const b = region.bbox;
  const engines = Object.entries(region.sources);
  return (
    <div className="mb-3 animate-fade-up rounded-xl border border-brand-100 bg-gradient-to-br from-brand-50/60 to-white p-3 text-sm shadow-sm">
      <div className="mb-2 flex items-center gap-2">
        <span className="h-3 w-3 rounded-sm" style={{ background: CLASS_COLORS[region.className] }} />
        <span className="font-semibold capitalize">{region.className}</span>
        <span className="text-slate-500">{(region.confidence * 100).toFixed(1)}%</span>
      </div>
      <dl className="grid grid-cols-[90px_1fr] gap-y-1 text-xs">
        <dt className="text-slate-500">[x, y, w, h]</dt>
        <dd className="font-mono">[{b.xMin.toFixed(0)}, {b.yMin.toFixed(0)}, {(b.xMax - b.xMin).toFixed(0)}, {(b.yMax - b.yMin).toFixed(0)}]</dd>
        <dt className="text-slate-500">x/y min–max</dt>
        <dd className="font-mono">[{b.xMin.toFixed(0)}, {b.yMin.toFixed(0)}, {b.xMax.toFixed(0)}, {b.yMax.toFixed(0)}]</dd>
        {region.polygon && (<><dt className="text-slate-500">mask</dt><dd>{region.polygon.length}-point polygon{region.mask?.available ? " · PNG stored" : ""}</dd></>)}
        {region.mask?.storageKey && (<><dt className="text-slate-500">mask key</dt><dd className="break-all font-mono text-[10px]">{region.mask.storageKey}</dd></>)}
        {engines.map(([name, v]) => (
          <Fragment key={name}><dt className="text-slate-500">{name}</dt><dd>{v.class} · {((v.confidence ?? 0) * 100).toFixed(1)}%</dd></Fragment>
        ))}
        {region.textConfidence != null && (<><dt className="text-slate-500">OCR conf.</dt><dd>{(region.textConfidence * 100).toFixed(1)}%</dd></>)}
      </dl>
      {region.text && <p className="mt-2 max-h-40 overflow-y-auto whitespace-pre-wrap rounded bg-white p-2 text-xs text-slate-800">{region.text}</p>}
      {entities.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {entities.map((e) => <span key={e.id} className="chip bg-pink-100 text-pink-700">{ENTITY_LABELS[e.entityType] ?? e.entityType}</span>)}
        </div>
      )}
    </div>
  );
}

function EntityList({ entities, regions, onSelect }: { entities: Entity[]; regions: Region[]; onSelect: (id: string | null) => void }) {
  if (!entities.length) return <p className="p-4 text-center text-sm text-slate-500">No sensitive information detected on this page.</p>;
  const byType = entities.reduce<Record<string, Entity[]>>((acc, e) => ((acc[e.entityType] ??= []).push(e), acc), {});
  return (
    <div className="space-y-3">
      {Object.entries(byType).map(([type, list]) => (
        <div key={type}>
          <div className="mb-1 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide" style={{ color: PII_COLOR }}>
            {ENTITY_LABELS[type] ?? type} <span className="text-slate-400">({list.length})</span>
          </div>
          <ul className="space-y-1">
            {list.map((e) => (
              <li key={e.id}>
                <button className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-slate-50"
                        onClick={() => e.regionId && regions.some((r) => r.id === e.regionId) && onSelect(e.regionId)}>
                  <span className="font-mono text-slate-800">{e.maskedValue}</span>
                  {e.validated && <span className="chip bg-emerald-100 text-emerald-700" title="checksum / structure verified">✓ verified</span>}
                  <span className="ml-auto text-xs text-slate-400" title={e.recognizer}>{(e.confidence * 100).toFixed(0)}%</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
      <p className="text-xs text-slate-400">Raw values are never stored or returned — only masked forms and keyed hashes.</p>
    </div>
  );
}
