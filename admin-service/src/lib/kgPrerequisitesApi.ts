import { ApiError, apiFetch } from "./api";
import { ENV } from "./env";

export const KG_CEFR_ORDER = ["A1", "A2", "B1", "B2", "C1", "C2"] as const;

export type KgEdgeStatus = "proposed" | "approved" | "rejected" | "retired";

export type KgEdge = {
  id: string;
  prerequisite_id: string;
  dependent_id: string;
  prerequisite_title: string | null;
  dependent_title: string | null;
  prerequisite_level: string | null;
  dependent_level: string | null;
  status: KgEdgeStatus | "file";
  rationale: string;
  proposed_by_name: string | null;
  reviewed_by_name: string | null;
  reviewed_at: string | null;
  review_note: string | null;
  created_at: string | null;
};

export type KgEdgeCounts = Record<KgEdgeStatus, number>;

export type KgEdgeList = { items: KgEdge[]; total: number; counts: KgEdgeCounts };

export type KgConceptOption = { id: string; title: string | null; level: string | null };

export type KgCoverageRow = {
  id: string;
  title: string | null;
  prerequisites_file: number;
  prerequisites_approved: number;
};

export type KgListParams = { status?: KgEdgeStatus; q?: string; page?: number; pageSize?: number };

export type KgProposal = { prerequisite_id: string; dependent_id: string; rationale: string };

type Envelope<T> = { success?: boolean; data?: T } | T;

const baseUrl = `${ENV.backendUrl}/admin/kg/prerequisites`;

const unwrap = <T>(payload: Envelope<T>): T =>
  payload && typeof payload === "object" && "data" in payload && (payload as { data?: T }).data !== undefined
    ? ((payload as { data: T }).data)
    : (payload as T);

const query = (params: Record<string, string | number | undefined>) => {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== "") search.set(key, String(value));
  });
  const text = search.toString();
  return text ? `?${text}` : "";
};

const post = async <T>(path: string, body: unknown): Promise<T> =>
  unwrap(await apiFetch<Envelope<T>>(`${baseUrl}${path}`, { method: "POST", body: JSON.stringify(body) }));

export const listKgEdges = async (params: KgListParams = {}): Promise<KgEdgeList> =>
  unwrap(
    await apiFetch<Envelope<KgEdgeList>>(
      `${baseUrl}${query({ status: params.status, q: params.q?.trim(), page: params.page, page_size: params.pageSize })}`,
    ),
  );

export const listKgFileEdges = async (): Promise<KgEdge[]> => {
  const data = unwrap(await apiFetch<Envelope<KgEdge[] | { items: KgEdge[] }>>(`${baseUrl}/file-edges`));
  return Array.isArray(data) ? data : data.items;
};

export const searchKgConcepts = async (q: string, limit = 20): Promise<KgConceptOption[]> =>
  unwrap(await apiFetch<Envelope<KgConceptOption[]>>(`${baseUrl}/concepts${query({ q: q.trim(), limit })}`));

export const getKgCoverage = async (): Promise<KgCoverageRow[]> => {
  const data = unwrap(await apiFetch<Envelope<KgCoverageRow[] | { items: KgCoverageRow[] }>>(`${baseUrl}/coverage`));
  return Array.isArray(data) ? data : data.items;
};

export const proposeKgEdge = (proposal: KgProposal): Promise<KgEdge> =>
  post<KgEdge>("", {
    prerequisite_id: proposal.prerequisite_id,
    dependent_id: proposal.dependent_id,
    rationale: proposal.rationale.trim(),
  });

export const approveKgEdge = (id: string, reviewNote?: string): Promise<KgEdge> =>
  post<KgEdge>(`/${encodeURIComponent(id)}/approve`, reviewNote?.trim() ? { review_note: reviewNote.trim() } : {});

export const rejectKgEdge = (id: string, reviewNote: string): Promise<KgEdge> =>
  post<KgEdge>(`/${encodeURIComponent(id)}/reject`, { review_note: reviewNote.trim() });

export const retireKgEdge = (id: string, reviewNote: string): Promise<KgEdge> =>
  post<KgEdge>(`/${encodeURIComponent(id)}/retire`, { review_note: reviewNote.trim() });

export const KG_REFUSAL_REASONS = [
  "self_loop",
  "unknown_concept",
  "duplicate",
  "cycle",
  "rationale_too_short",
  "invalid_transition",
  "kg_unavailable",
  "note_too_short",
  "not_found",
  "invalid_status",
] as const;
export type KgRefusalReason = (typeof KG_REFUSAL_REASONS)[number];

export type KgRefusal = { reason: KgRefusalReason | null; cycle: string[] };

const asRecord = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;

const cycleOf = (details: Record<string, unknown>): string[] => {
  const raw = details.cycle ?? details.cycle_path ?? details.path;
  if (!Array.isArray(raw)) return [];
  return raw
    .map((node) => (typeof node === "string" ? node : String(asRecord(node)?.id ?? "")))
    .filter(Boolean);
};

/** Reads the machine-readable refusal (`error.details.reason`) the server attaches to a 4xx/503. */
export const kgRefusalOf = (error: unknown): KgRefusal => {
  const payload = error instanceof ApiError ? asRecord(error.payload) : null;
  const err = asRecord(payload?.error) ?? asRecord(asRecord(payload?.detail)?.error) ?? asRecord(payload?.detail);
  const details = asRecord(err?.details) ?? err ?? {};
  const reason = String(details.reason ?? "");
  return {
    reason: (KG_REFUSAL_REASONS as readonly string[]).includes(reason) ? (reason as KgRefusalReason) : null,
    cycle: cycleOf(details),
  };
};
