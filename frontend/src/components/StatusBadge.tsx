const STYLES: Record<string, string> = {
  UPLOADED: "bg-slate-100 text-slate-700",
  QUEUED: "bg-amber-100 text-amber-800",
  PROCESSING: "bg-blue-100 text-blue-800",
  COMPLETED: "bg-emerald-100 text-emerald-800",
  OCR_PENDING: "bg-violet-100 text-violet-800",
  OCR_COMPLETED: "bg-emerald-100 text-emerald-800",
  FAILED: "bg-red-100 text-red-800",
  RETRY: "bg-orange-100 text-orange-800",
};

export default function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`chip ${STYLES[status] ?? "bg-slate-100 text-slate-700"}`}>
      {(status === "PROCESSING" || status === "QUEUED" || status === "RETRY" || status === "OCR_PENDING") && (
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />
      )}
      {status.replace(/_/g, " ")}
    </span>
  );
}
