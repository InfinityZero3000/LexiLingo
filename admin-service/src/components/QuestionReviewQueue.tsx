import React, { useCallback, useEffect, useState } from "react";
import { CefrPill } from "./CefrPill";
import { SectionHeader } from "./SectionHeader";
import { ApiError } from "../lib/api";
import { type QuestionItem, listQuestions, reviewQuestion } from "../lib/adminApi";
import { fillText } from "../lib/deletion";
import { useI18n } from "../lib/i18n";

const MIN_REASON = 20;

/** The option the stored answer points at, whatever shape the row keeps it in. */
export const keyOf = (item: QuestionItem): string => {
  let answer: unknown = item.answer;
  if (answer && typeof answer === "object" && !Array.isArray(answer)) {
    const record = answer as Record<string, unknown>;
    answer = record.correct ?? record.answer ?? record.value;
  }
  if (Array.isArray(answer) && answer.length === 1) answer = answer[0];
  if (typeof answer === "number") return String(item.options?.[answer] ?? "");
  return typeof answer === "string" ? answer : "";
};

export const QuestionReviewQueue = ({ onChanged }: { onChanged?: () => void }) => {
  const { t } = useI18n();
  const q = t.contentLabPage.questionReview;
  const [items, setItems] = useState<QuestionItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState<string | null>(null);
  const [reason, setReason] = useState("");

  const load = useCallback(async () => {
    try {
      const res = await listQuestions({ review_state: "needs_review", limit: 50 });
      setItems((res.data || []).filter((item) => item.review_state === "needs_review"));
    } catch (err: any) {
      setError(err?.message || q.loadFailed);
    }
  }, [q.loadFailed]);

  useEffect(() => {
    void load();
  }, [load]);

  const describe = (err: unknown): string => {
    const details = err instanceof ApiError ? err.payload?.error?.details : undefined;
    if (details?.reason === "lint_unavailable") return q.lintUnavailable;
    if (details?.reason === "lint_blocking") return fillText(q.lintBlocking, { issues: (details.blocking ?? []).join("; ") });
    if (details?.reason === "reason_required") return q.reasonRequired;
    return err instanceof Error && err.message ? err.message : q.failed;
  };

  const decide = async (item: QuestionItem, decision: "approve" | "reject") => {
    setBusyId(item.id);
    setError(null);
    try {
      await reviewQuestion(item.id, decision === "reject" ? { decision, reason: reason.trim() } : { decision, expected_hash: item.content_hash });
      setRejecting(null);
      setReason("");
      await load();
      onChanged?.();
    } catch (err) {
      setError(describe(err));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="panel-inner" aria-label={q.title}>
      <SectionHeader title={`${q.title} (${items.length})`} />
      {error && <div className="error-banner" role="alert">{error}</div>}
      {items.length === 0 && !error && <p className="table-sub">{q.empty}</p>}
      {items.map((item) => {
        const key = keyOf(item);
        const verification = item.provenance?.verification;
        const blueprint = item.provenance?.blueprint;
        const warnings = item.provenance?.lint_warnings ?? [];
        const picks: [string, string | null | undefined][] = [
          [q.blindOriginal, verification?.original_pick],
          [q.blindShuffled, verification?.shuffled_pick],
        ];
        return (
          <article key={item.id} className="panel-inner" data-testid={`review-${item.id}`}>
            <div className="table-sub">
              <CefrPill level={item.difficulty_level} /> {q.target}: {[blueprint?.kind, blueprint?.focus].filter(Boolean).join(" / ")}
            </div>
            <p className="table-title">{item.prompt}</p>
            <ul>
              {(item.options ?? []).map((option, index) => (
                <li key={index}>{String(option)}{String(option) === key ? ` (${q.key})` : ""}</li>
              ))}
            </ul>
            {picks.map(([label, pick]) => (
              <div key={label} className="table-sub">{label}: {pick ?? "—"}{pick && pick === key ? " ✓" : ""}</div>
            ))}
            <div className="table-sub">{q.accepted}: {(verification?.accepted_options ?? []).join(", ") || "—"}</div>
            <div className="table-sub">{q.lintWarnings}: {warnings.length ? warnings.join("; ") : q.noWarnings}</div>
            {item.explanation && <div className="table-sub">{item.explanation}</div>}
            {rejecting === item.id ? (
              <div className="form">
                <label>
                  {q.rejectReason}
                  <textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
                </label>
                <div className="form-row">
                  <button
                    className="primary-button"
                    type="button"
                    disabled={busyId === item.id || reason.trim().length < MIN_REASON}
                    onClick={() => decide(item, "reject")}
                  >
                    {q.confirmReject}
                  </button>
                  <button className="ghost-button" type="button" onClick={() => { setRejecting(null); setReason(""); }}>
                    {q.cancel}
                  </button>
                </div>
              </div>
            ) : (
              <div className="form-row">
                <button className="primary-button" type="button" disabled={busyId === item.id} onClick={() => decide(item, "approve")}>
                  {q.approve}
                </button>
                <button className="ghost-button" type="button" disabled={busyId === item.id} onClick={() => { setRejecting(item.id); setReason(""); }}>
                  {q.reject}
                </button>
              </div>
            )}
          </article>
        );
      })}
    </div>
  );
};
