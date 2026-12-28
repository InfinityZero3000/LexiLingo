import { apiFetch } from "./api";
import { ENV } from "./env";

export const REPORT_REASONS = ["wrong", "confusing", "inappropriate", "other"] as const;
export const REPORT_FILTERS = ["open", "resolved", "dismissed", "all"] as const;
export type ReportReason = (typeof REPORT_REASONS)[number];
export type ReportFilter = (typeof REPORT_FILTERS)[number];
export type ReportStatus = Exclude<ReportFilter, "all">;

/** The server never says who sent a report. */
export type AiReport = {
  id: string;
  source: "lexi_chat" | "topic_chat";
  question: string;
  answer: string;
  reason: ReportReason;
  note: string;
  status: ReportStatus;
  created_at: string;
  reviewed_at: string | null;
};

type Envelope<T> = { data: T };

const baseUrl = `${ENV.backendUrl}/admin/ai-reports`;

export const listAiReports = async (query: { status: ReportFilter; reason: ReportReason | ""; limit: number; offset: number }) => {
  const search = new URLSearchParams({ status: query.status, limit: String(query.limit), offset: String(query.offset) });
  if (query.reason) search.set("reason", query.reason);
  return (await apiFetch<Envelope<{ items: AiReport[]; total: number; open: number }>>(`${baseUrl}?${search}`)).data;
};

export const setAiReportStatus = async (id: string, status: ReportStatus) =>
  (await apiFetch<Envelope<AiReport>>(`${baseUrl}/${id}`, { method: "PATCH", body: JSON.stringify({ status }) })).data;
