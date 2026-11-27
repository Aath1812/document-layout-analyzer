import type { AnalyzeOptions, ModelsResponse, RedactionStyle } from "../../api/types";

export const DEFAULT_OPTIONS: AnalyzeOptions = {
  mode: "analyze",
  engine: "yolo",
  confidence: 0.35,
  ocr: true,
  ocrMode: "region",
  redact: true,
  redactionStyle: "masked_text",
  redactFaces: null,
  redactQr: null,
};

const STYLE_LABELS: Record<RedactionStyle, string> = {
  masked_text: "Masked text (XXXX 1234)",
  blur: "Blur",
  pixelate: "Pixelate",
  fill: "Solid fill",
};

export default function AnalyzeOptionsForm({
  value,
  onChange,
  models,
}: {
  value: AnalyzeOptions;
  onChange: (v: AnalyzeOptions) => void;
  models: ModelsResponse | null;
}) {
  const set = <K extends keyof AnalyzeOptions>(k: K, v: AnalyzeOptions[K]) => onChange({ ...value, [k]: v });
  const engines = models?.engines ?? [];
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <div className="sm:col-span-2">
        <span className="label">Pipeline</span>
        <div className="flex flex-wrap gap-4 text-sm text-slate-700">
          <label className="flex items-center gap-2">
            <input type="radio" name="mode" checked={(value.mode ?? "analyze") === "analyze"} onChange={() => set("mode", "analyze")} />
            Full analysis: layout → OCR → sensitive data → redaction
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" name="mode" checked={value.mode === "segment"} onChange={() => set("mode", "segment")} />
            Segmentation only (boxes + masks; run OCR later)
          </label>
        </div>
      </div>
      <div className="sm:col-span-2">
        <span className="label">Layout model</span>
        <div className="grid gap-2">
          {(engines.length ? engines : [{ engine: "yolo", label: "YOLOv8-seg", available: true, missingWeights: [] }])
            .map((e) => (
              <label key={e.engine}
                className={`flex cursor-pointer flex-col rounded-xl border p-3 text-sm transition ${value.engine === e.engine ? "border-brand-400 bg-brand-50/50 ring-1 ring-brand-400" : "border-slate-200 hover:border-slate-300"} ${!e.available ? "cursor-not-allowed opacity-50" : ""}`}>
                <span className="flex items-center gap-2 whitespace-nowrap font-medium text-slate-800">
                  <input type="radio" name="engine" disabled={!e.available} checked={value.engine === e.engine}
                         onChange={() => set("engine", e.engine as AnalyzeOptions["engine"])} />
                  {e.label}
                  <span className="ml-auto text-xs font-normal text-slate-500">boxes + pixel masks · PubLayNet</span>
                </span>
                {!e.available && (
                  <span className="mt-1 text-xs text-slate-500">weights missing: {e.missingWeights.join(", ") || "error"}</span>
                )}
              </label>
            ))}
          <p className="px-1 text-xs text-slate-400">Mask R-CNN (Detectron2) is planned as a second engine — see docs/future-mask-rcnn.md.</p>
        </div>
      </div>
      <div>
        <span className="label">Confidence threshold: {value.confidence.toFixed(2)}</span>
        <input type="range" min={0.05} max={0.95} step={0.05} value={value.confidence} className="w-full"
               onChange={(e) => set("confidence", Number(e.target.value))} />
      </div>
      <div className={value.mode === "segment" ? "pointer-events-none opacity-40" : ""}>
        <span className="label">Redaction style</span>
        <select className="input" value={value.redactionStyle}
                onChange={(e) => set("redactionStyle", e.target.value as RedactionStyle)} disabled={!value.redact}>
          {(models?.redactionStyles ?? (Object.keys(STYLE_LABELS) as RedactionStyle[])).map((s) => (
            <option key={s} value={s}>{STYLE_LABELS[s] ?? s}</option>
          ))}
        </select>
      </div>
      <div className={`flex flex-wrap gap-x-5 gap-y-2 text-sm text-slate-700 sm:col-span-2 ${value.mode === "segment" ? "pointer-events-none opacity-40" : ""}`}>
        <Toggle label="OCR" checked={value.ocr} onChange={(v) => set("ocr", v)} />
        <label className="flex items-center gap-2">
          OCR scope:
          <select className="rounded border border-slate-300 px-1.5 py-0.5 text-xs" value={value.ocrMode ?? "region"}
                  onChange={(e) => set("ocrMode", e.target.value as "page" | "region")}>
            <option value="region">isolated region crops (spec BR-010)</option>
            <option value="page">full page, anchored to regions</option>
          </select>
        </label>
        <Toggle label="Detect & mask sensitive data" checked={value.redact} onChange={(v) => set("redact", v)} />
        <TriToggle label="Faces" value={value.redactFaces ?? null} onChange={(v) => set("redactFaces", v)} />
        <TriToggle label="QR codes" value={value.redactQr ?? null} onChange={(v) => set("redactQr", v)} />
      </div>
    </div>
  );
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center gap-2">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

function TriToggle({ label, value, onChange }: { label: string; value: boolean | null; onChange: (v: boolean | null) => void }) {
  return (
    <label className="flex items-center gap-2">
      {label}:
      <select className="rounded border border-slate-300 px-1.5 py-0.5 text-xs" value={value === null ? "auto" : value ? "on" : "off"}
              onChange={(e) => onChange(e.target.value === "auto" ? null : e.target.value === "on")}>
        <option value="auto">auto (ID docs)</option>
        <option value="on">always</option>
        <option value="off">never</option>
      </select>
    </label>
  );
}
