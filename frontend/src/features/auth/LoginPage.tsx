import { useState, type FormEvent } from "react";
import { errorMessage } from "../../api/client";
import { IconLayers, IconScan, IconShield, IconSparkles } from "../../components/icons";
import { CLASS_COLORS } from "../../lib/theme";
import { useAuth } from "./AuthContext";

const FEATURES = [
  { Icon: IconLayers, title: "Layout segmentation", text: "Text, title, list, table and figure regions with boxes and pixel masks (YOLOv8-seg, PubLayNet)." },
  { Icon: IconScan, title: "Region-anchored OCR", text: "PaddleOCR PP-OCR models read each region, keeping text tied to its layout node." },
  { Icon: IconShield, title: "Sensitive-data redaction", text: "Aadhaar, PAN, phone, address and more detected, masked and exported as a redacted PDF." },
  { Icon: IconSparkles, title: "Measured, versioned models", text: "Official mIoU and COCO AP on PubLayNet; every inference records its model version." },
];

export default function LoginPage() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen bg-white lg:grid-cols-[1.1fr_1fr]">
      {/* product panel */}
      <aside className="relative hidden overflow-hidden bg-slate-950 p-12 text-white lg:flex lg:flex-col lg:justify-center lg:gap-14">
        <div className="pointer-events-none absolute -left-24 -top-24 h-96 w-96 rounded-full bg-brand-600/30 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-32 right-0 h-96 w-96 rounded-full bg-violet-600/20 blur-3xl" />
        <PageMock />
        <div className="relative">
          <Logo dark />
          <h2 className="mt-10 max-w-md text-3xl font-semibold leading-tight tracking-tight">
            Turn PDFs and scans into structured, <span className="bg-gradient-to-r from-brand-300 to-violet-300 bg-clip-text text-transparent">layout-aware</span> data.
          </h2>
          <p className="mt-3 max-w-md text-sm leading-relaxed text-slate-400">
            Upload → segment → read → redact. Every region keeps its class, coordinates, mask and text.
          </p>
        </div>
        <ul className="relative grid max-w-lg gap-5">
          {FEATURES.map(({ Icon, title, text }) => (
            <li key={title} className="flex gap-3">
              <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-white/5 text-brand-300 ring-1 ring-white/10">
                <Icon className="h-5 w-5" />
              </span>
              <div>
                <p className="text-sm font-medium text-white">{title}</p>
                <p className="text-sm leading-relaxed text-slate-400">{text}</p>
              </div>
            </li>
          ))}
        </ul>
      </aside>

      {/* sign-in form */}
      <main className="flex items-center justify-center bg-gradient-to-b from-slate-50 to-white px-4 py-12">
        <form onSubmit={submit} className="w-full max-w-sm animate-fade-up">
          <div className="mb-8">
            <div className="lg:hidden"><Logo /></div>
            <h1 className="mt-6 text-2xl font-semibold tracking-tight text-slate-900 lg:mt-0">Sign in</h1>
            <p className="mt-1 text-sm text-slate-500">Layout analysis, OCR and sensitive-data redaction</p>
          </div>
          <label className="label" htmlFor="email">Email</label>
          <input id="email" className="input mb-4 py-2.5" type="email" autoComplete="username" value={email}
                 placeholder="you@company.com" onChange={(e) => setEmail(e.target.value)} required />
          <label className="label" htmlFor="password">Password</label>
          <input id="password" className="input mb-5 py-2.5" type="password" autoComplete="current-password" value={password}
                 placeholder="••••••••" onChange={(e) => setPassword(e.target.value)} required />
          {error && (
            <p role="alert" className="mb-4 rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>
          )}
          <button className="btn-primary w-full py-2.5" disabled={busy}>
            {busy && <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />}
            {busy ? "Signing in…" : "Sign in"}
          </button>
          <p className="mt-6 text-center text-xs text-slate-400">Access is role-based: viewer · operator · ML engineer · admin</p>
        </form>
      </main>
    </div>
  );
}

/** Decorative "analysed page": the five layout classes in their standard colours. */
function PageMock() {
  const r = (c: keyof typeof CLASS_COLORS) => ({ borderColor: CLASS_COLORS[c], background: `${CLASS_COLORS[c]}22` });
  return (
    <div aria-hidden className="pointer-events-none absolute right-10 top-12 w-56 rotate-6 rounded-xl bg-white/[0.04] p-4 opacity-70 ring-1 ring-white/10">
      <div className="mb-2 h-4 w-3/4 rounded border-2" style={r("title")} />
      <div className="mb-2 h-12 rounded border-2" style={r("text")} />
      <div className="mb-2 grid grid-cols-2 gap-2">
        <div className="h-14 rounded border-2" style={r("figure")} />
        <div className="h-14 rounded border-2" style={r("table")} />
      </div>
      <div className="h-8 w-2/3 rounded border-2" style={r("list")} />
    </div>
  );
}

export function Logo({ dark = false }: { dark?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden className="drop-shadow">
        <defs>
          <linearGradient id={dark ? "lg-d" : "lg-l"} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor={dark ? "#ffffff" : "#1e1b4b"} />
            <stop offset="1" stopColor={dark ? "#e0e7ff" : "#0f172a"} />
          </linearGradient>
        </defs>
        <rect width="32" height="32" rx="8" fill={`url(#${dark ? "lg-d" : "lg-l"})`} />
        <rect x="7" y="7" width="18" height="4" rx="1" fill="#22c55e" />
        <rect x="7" y="13" width="18" height="6" rx="1" fill="#3b82f6" />
        <rect x="7" y="21" width="10" height="4" rx="1" fill="#ef4444" />
        <rect x="19" y="21" width="6" height="4" rx="1" fill="#a855f7" />
      </svg>
      <span className={`text-sm font-semibold tracking-tight ${dark ? "text-white" : "text-slate-900"}`}>Document Layout Analyzer</span>
    </div>
  );
}
