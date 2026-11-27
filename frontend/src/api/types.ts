export type Role = "ADMIN" | "OPERATOR" | "ML_ENGINEER" | "VIEWER";
export type LayoutClass = "text" | "title" | "list" | "table" | "figure";
export type EngineName = "yolo";
export type RedactionStyle = "masked_text" | "blur" | "pixelate" | "fill";

export interface User {
  id: string | null;
  email: string;
  role: Role;
}

export interface TokenResponse {
  accessToken: string;
  tokenType: string;
  expiresIn: number;
  user: User;
}

/** Spec 3.4: UPLOADED -> QUEUED -> PROCESSING -> COMPLETED [-> OCR_PENDING -> OCR_COMPLETED] | FAILED */
export type DocumentStatus = "UPLOADED" | "QUEUED" | "PROCESSING" | "COMPLETED" | "FAILED" | "RETRY" | "OCR_PENDING" | "OCR_COMPLETED";
export const BUSY_STATUSES: string[] = ["QUEUED", "PROCESSING", "RETRY", "OCR_PENDING"];

export interface DocumentSummary {
  id: string;
  originalFilename: string;
  mediaType: string;
  fileSizeBytes: number;
  sha256Hash: string;
  pageCount: number;
  status: DocumentStatus;
  docType: string | null;
  docTypeConfidence: number | null;
  latestRunId: string | null;
  createdAt: string;
}

export interface PageInfo {
  pageNumber: number;
  widthPixels: number;
  heightPixels: number;
}

export interface RunInfo {
  id: string;
  modelId: string | null;
  engine: EngineName;
  modelVersions: Record<string, string>;
  options: Record<string, unknown>;
  confidenceThreshold: number;
  device: string;
  inferenceMs: number;
  summary: {
    regions?: number;
    lines?: number;
    pii?: number;
    byClass?: Record<string, number>;
    byEntity?: Record<string, number>;
    docType?: string;
    docTypeConfidence?: number;
    timingsMs?: Record<string, number>;
    pages?: number;
    drift?: { value: number; baseline: Record<string, number> } | null;
  };
  hasRedactedPdf: boolean;
  createdAt: string;
}

export interface Job {
  id: string;
  documentId: string;
  jobType: "SEGMENTATION" | "OCR";
  runId: string | null;
  status: "QUEUED" | "PROCESSING" | "COMPLETED" | "FAILED";
  progress: number;
  stage: string | null;
  attempts: number;
  maxAttempts: number;
  errorMessage: string | null;
  options: Record<string, unknown>;
  queuedAt: string;
  startedAt: string | null;
  completedAt: string | null;
  attemptsLog?: {
    attemptNumber: number;
    workerId: string | null;
    status: string;
    errorMessage: string | null;
    startedAt: string;
    finishedAt: string | null;
  }[];
}

export interface DocumentDetail extends DocumentSummary {
  pages: PageInfo[];
  latestRun: RunInfo | null;
  latestJob: Job | null;
}

export interface Region {
  id: string;
  readingOrder: number;
  className: LayoutClass;
  confidence: number;
  bbox: { xMin: number; yMin: number; xMax: number; yMax: number };
  mask: { available: boolean; storageKey: string | null; url: string | null };
  polygon: number[][] | null;
  sources: Record<string, { class?: string; confidence?: number }>;
  text: string | null;
  textConfidence: number | null;
  piiCount: number;
}

export interface TextLine {
  id: string;
  regionId: string | null;
  lineIndex: number;
  text: string;
  confidence: number;
  quad: number[][];
  hasPii: boolean;
}

export interface Entity {
  id: string;
  regionId: string | null;
  entityType: string;
  maskedValue: string;
  confidence: number;
  recognizer: string;
  validated: boolean;
  quad: number[][] | null;
  redacted: boolean;
}

export interface PageRegions {
  pageNumber: number;
  dimensions: { width: number; height: number };
  runId: string | null;
  regions: Region[];
  lines: TextLine[];
  entities: Entity[];
}

export interface EngineStatus {
  engine: EngineName;
  label: string;
  available: boolean;
  loaded: boolean;
  missingWeights: string[];
  error: string | null;
  info?: Record<string, unknown>;
}

export interface ModelsResponse {
  device: string;
  engines: EngineStatus[];
  defaultEngine: EngineName;
  layoutClasses: LayoutClass[];
  entityTypes: string[];
  redactionStyles: RedactionStyle[];
  defaults: { confidence: number };
  registry: RegistryModel[];
  manifests: Manifest[];
}

export interface RegistryModel {
  id: string;
  name: string;
  engine: "yolo";
  version: string;
  framework: string;
  architecture: string;
  weightsStorageKey: string;
  sha256: string;
  metrics: Record<string, unknown>;
  manifest: Manifest;
  status: "TRAINING" | "STAGING" | "PRODUCTION";
  createdAt: string;
}

export interface Evaluation {
  mIoU: number;
  perClassIoU: Record<string, number | null>;
  segm: { AP: number; AP50: number; AP75: number; perClassAP: Record<string, number | null> };
  bbox: { AP: number; AP50: number; AP75: number; perClassAP: Record<string, number | null> };
  dataset: { source: string; split: string; pages: number; instances: number };
  latencyMs: { mean: number; p50: number; p95: number };
  device: string;
  target: { mIoU: number; passed: boolean };
  evaluatedAt: string;
  modelVersion: string;
  classGain?: Record<string, number>; // score calibration the evaluation was run with (weak-class fix)
}

export interface Manifest {
  name?: string;
  engine?: string;
  architecture?: string;
  dataset?: string;
  epochs?: number;
  file?: string;
  manifestFile?: string;
  metrics?: Record<string, unknown>;
  evaluation?: Evaluation;
  history?: { epoch: number; loss: number; sec?: number; mask_mAP50_95?: number; box_mAP50?: number; mask_mAP50?: number }[];
  classDistribution?: Record<string, number>;
  [k: string]: unknown;
}

export interface Stats {
  totals: { documents: number; pages: number; runs: number; regions: number; sensitiveEntities: number; queueDepth: number; processing: number };
  documentsByStatus: Record<string, number>;
  jobsByStatus: Record<string, number>;
  jobsByType: Record<string, number>;
  regionsByClass: Record<LayoutClass, number>;
  entitiesByType: Record<string, number>;
  documentTypes: Record<string, number>;
  usage: { date: string; uploads: number; runs: number; avgInferenceMs: number | null }[];
  drift: { value: number; current: Record<string, number>; baseline: Record<string, number>; regions: number; windowDays: number } | null;
  recentJobs: { id: string; documentId: string; filename: string; jobType: string; status: string; progress: number; stage: string | null; queuedAt: string }[];
  productionModels: { id: string; engine: string; version: string; mIoU: number | null; maskAP: number | null }[];
}

export interface AnalyzeOptions {
  /** UI-only: which endpoint to call. analyze = full pipeline; segment = layout + masks only (spec /segment). */
  mode?: "analyze" | "segment";
  engine: EngineName;
  confidence: number;
  ocr: boolean;
  ocrMode?: "page" | "region";
  redact: boolean;
  redactionStyle: RedactionStyle;
  entityTypes?: string[] | null;
  redactFaces?: boolean | null;
  redactQr?: boolean | null;
}
