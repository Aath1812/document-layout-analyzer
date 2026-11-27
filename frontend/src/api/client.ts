import axios, { AxiosError } from "axios";
import type {
  AnalyzeOptions,
  DocumentDetail,
  DocumentSummary,
  Job,
  ModelsResponse,
  PageRegions,
  RegistryModel,
  Stats,
  TokenResponse,
  User,
} from "./types";

const TOKEN_KEY = "dla.token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable (private mode) – token lives for this tab only */
  }
}

export const http = axios.create({
  baseURL: (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "/api/v1",
  timeout: 120_000,
});

http.interceptors.request.use((cfg) => {
  const t = getToken();
  if (t) cfg.headers.Authorization = `Bearer ${t}`;
  return cfg;
});

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

http.interceptors.response.use(
  (r) => r,
  (err: AxiosError) => {
    if (err.response?.status === 401 && onUnauthorized) onUnauthorized();
    return Promise.reject(err);
  },
);

export function errorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as { error?: { message?: string }; detail?: unknown } | undefined;
    if (data?.error?.message) return data.error.message;
    if (Array.isArray(data?.detail))
      return (data!.detail as { msg: string; loc: string[] }[]).map((d) => `${d.loc.slice(-1)[0]}: ${d.msg}`).join("; ");
    if (err.code === "ECONNABORTED") return "The request timed out.";
    if (!err.response) return "Cannot reach the API server.";
    return `${err.response.status} ${err.response.statusText}`;
  }
  return err instanceof Error ? err.message : String(err);
}

export const api = {
  login: (email: string, password: string) =>
    http.post<TokenResponse>("/auth/login", { email, password }).then((r) => r.data),
  me: () => http.get<User>("/auth/me").then((r) => r.data),

  models: () => http.get<ModelsResponse>("/models").then((r) => r.data),

  listDocuments: (params: { page?: number; pageSize?: number; q?: string; status?: string } = {}) =>
    http
      .get<{ items: DocumentSummary[]; total: number; page: number; pageSize: number }>("/documents", { params })
      .then((r) => r.data),
  getDocument: (id: string) => http.get<DocumentDetail>(`/documents/${id}`).then((r) => r.data),
  deleteDocument: (id: string) => http.delete(`/documents/${id}`),
  upload: (file: File, onProgress?: (pct: number) => void) => {
    const fd = new FormData();
    fd.append("file", file);
    return http
      .post<DocumentSummary>("/documents", fd, {
        onUploadProgress: (e) => onProgress?.(e.total ? Math.round((e.loaded / e.total) * 100) : 0),
      })
      .then((r) => r.data);
  },
  analyze: (id: string, options: AnalyzeOptions) => {
    const { mode = "analyze", ...body } = options;
    return http.post<{ jobId: string; status: string }>(`/documents/${id}/${mode}`, body).then((r) => r.data);
  },
  ocr: (id: string, options: Partial<AnalyzeOptions> = {}) => {
    const { redact, redactionStyle, ocrMode, entityTypes, redactFaces, redactQr } = options;
    return http
      .post<{ jobId: string; status: string }>(`/documents/${id}/ocr`, { redact, redactionStyle, ocrMode, entityTypes, redactFaces, redactQr })
      .then((r) => r.data);
  },
  stats: (days = 14) => http.get<Stats>("/stats", { params: { days } }).then((r) => r.data),
  syncModels: () => http.post<RegistryModel[]>("/models/sync").then((r) => r.data),
  setModelStatus: (id: string, status: RegistryModel["status"]) =>
    http.patch<RegistryModel>(`/models/${id}`, { status }).then((r) => r.data),
  job: (id: string) => http.get<Job>(`/jobs/${id}`).then((r) => r.data),
  jobs: (limit = 50, status?: string) => http.get<Job[]>("/jobs", { params: { limit, status } }).then((r) => r.data),
  retryJob: (id: string) => http.post<Job>(`/jobs/${id}/retry`).then((r) => r.data),
  pageRegions: (id: string, page: number) =>
    http.get<{ data: PageRegions }>(`/documents/${id}/pages/${page}/regions`).then((r) => r.data.data),
  pageImage: (id: string, page: number, variant: "original" | "redacted") =>
    http
      .get<Blob>(`/documents/${id}/pages/${page}/image`, { params: { variant }, responseType: "blob" })
      .then((r) => r.data),
  exportJson: (id: string) => http.get(`/documents/${id}/export`).then((r) => r.data),
  redactedPdf: (id: string) =>
    http.get<Blob>(`/documents/${id}/redacted.pdf`, { responseType: "blob" }).then((r) => r.data),
};

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
