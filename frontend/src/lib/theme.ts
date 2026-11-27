import type { LayoutClass } from "../api/types";

/** Spec §4.2 class colours: text blue, title green, list orange, table red, figure purple. */
export const CLASS_COLORS: Record<LayoutClass, string> = {
  text: "#2563eb",
  title: "#16a34a",
  list: "#ea580c",
  table: "#dc2626",
  figure: "#9333ea",
};

export const PII_COLOR = "#db2777";

export const ENTITY_LABELS: Record<string, string> = {
  AADHAAR: "Aadhaar number",
  AADHAAR_VID: "Aadhaar VID",
  PAN: "PAN",
  PASSPORT: "Passport no.",
  VOTER_ID: "Voter ID (EPIC)",
  DRIVING_LICENSE: "Driving licence",
  GSTIN: "GSTIN",
  IFSC: "IFSC",
  BANK_ACCOUNT: "Bank account",
  CREDIT_CARD: "Card number",
  PHONE: "Phone",
  EMAIL: "Email",
  DATE_OF_BIRTH: "Date of birth",
  PIN_CODE: "PIN code",
  PERSON_NAME: "Name",
  FATHER_NAME: "Father / guardian name",
  ADDRESS: "Address",
  MRZ: "Passport MRZ",
  IP_ADDRESS: "IP address",
  FACE: "Face photo",
  QR_CODE: "QR code",
};

export const DOC_TYPE_LABELS: Record<string, string> = {
  AADHAAR: "Aadhaar card",
  PAN: "PAN card",
  PASSPORT: "Passport",
  VOTER_ID: "Voter ID",
  DRIVING_LICENSE: "Driving licence",
  LEGAL: "Legal document",
  FINANCIAL: "Financial document",
  GENERAL: "General document",
};

export function formatBytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function timeAgo(iso: string) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}
