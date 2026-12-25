import { apiFetch } from "./api";
import { ENV } from "./env";

export const LABEL_CRITERIA = ["task_fulfilment", "coherence", "grammar", "vocabulary"] as const;
export type LabelCriterion = (typeof LABEL_CRITERIA)[number];
export const LABEL_SCALE = [0, 1, 2, 3] as const;

export type LabelItem = { question_attempt_id: string; cefr: string; prompt: string; answer: string };

export type LabelRating =
  | { unratable: true; note?: string }
  | ({ unratable?: false; note?: string } & Record<LabelCriterion, number>);

export type LabelVerdict = "insufficient" | "failed" | "inconclusive" | "passed";

export type LabelAgreement = {
  n: number;
  rater_kappa: number | null;
  double_rated: number;
  rater_disagreements: number;
  mae: number;
  mae_ci: [number, number];
  kappa_vs_human: number | null;
  human_fails: number;
  false_passes: number;
  false_pass_rate: number | null;
  false_pass_ci: [number, number];
  gates: Record<string, boolean | null>;
  verdict: string;
};

export type LabelReport = {
  counts: {
    items: number;
    labels: number;
    unratable: number;
    double_rated_items: number;
    by_split: Record<"calibration" | "holdout", { items: number; labels: number }>;
  };
  current_versions: { grader: string; rubric: string } | null;
  agreement: LabelAgreement | null;
  verdict: LabelVerdict;
  reasons: string[];
  thresholds: { min_labelled: number; min_double_rated: number; rater_kappa: number; pass_score: number };
};

type Envelope<T> = { success?: boolean; data: T };

const baseUrl = `${ENV.backendUrl}/admin/productive-labels`;

export const getNextLabelItem = async (skip: string[] = []): Promise<LabelItem | null> => {
  const search = new URLSearchParams();
  skip.forEach((id) => search.append("skip", id));
  const query = search.toString();
  const body = await apiFetch<Envelope<{ item: LabelItem | null }>>(`${baseUrl}/next${query ? `?${query}` : ""}`);
  return body.data.item;
};

export const submitLabelRating = async (questionAttemptId: string, rating: LabelRating): Promise<void> => {
  await apiFetch(`${baseUrl}/${questionAttemptId}/ratings`, { method: "POST", body: JSON.stringify(rating) });
};

export const getLabelReport = async (): Promise<LabelReport> =>
  (await apiFetch<Envelope<LabelReport>>(`${baseUrl}/report`)).data;
