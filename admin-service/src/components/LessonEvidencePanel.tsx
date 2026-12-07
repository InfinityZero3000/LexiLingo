import React, { useState } from "react";
import { StatusPill } from "./StatusPill";
import { useI18n } from "../lib/i18n";
import { fillText } from "../lib/deletion";
import { reviewLesson } from "../lib/adminApi";
import {
  editedAfterVerification,
  exerciseEvidence,
  flaggedExercises,
  isAiOrigin,
  verificationSummary,
  type ExerciseEvidence,
  type LessonProvenance,
} from "../lib/contentEvidence";

type ReviewStatus = "needs_review" | "approved" | "legacy";

export const ExerciseEvidenceBadge = ({ state }: { state: ExerciseEvidence["state"] }) => {
  const c = useI18n().t.contentEvidence;
  const map = {
    verified: { tone: "success", label: c.exerciseVerified },
    edited: { tone: "warning", label: c.exerciseEdited },
    retyped: { tone: "warning", label: c.exerciseRetyped },
    unverifiable: { tone: "neutral", label: c.exerciseUnverifiable },
    dropped: { tone: "neutral", label: c.exerciseUnverifiable },
    none: { tone: "neutral", label: c.exerciseNone },
  } as const;
  const item = map[state];
  return <StatusPill tone={item.tone} label={item.label} />;
};

export const LessonEvidencePanel = ({
  lessonId,
  provenance,
  exercises,
  reviewStatus,
  dirty,
  onReviewChange,
}: {
  lessonId: string;
  provenance?: LessonProvenance | null;
  exercises: { id?: string; question?: string }[];
  reviewStatus?: ReviewStatus;
  dirty: boolean;
  onReviewChange: (status: ReviewStatus) => void;
}) => {
  const { t } = useI18n();
  const c = t.contentEvidence;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const status: ReviewStatus = reviewStatus ?? "needs_review";
  const origin = provenance?.origin ?? "legacy";
  const origins = c.origin as Record<string, string>;
  const ai = isAiOrigin(provenance);
  const counts = verificationSummary(exerciseEvidence(exercises, provenance));
  const flagged = flaggedExercises(exercises, provenance);
  const [confirmed, setConfirmed] = useState<string[]>([]);
  const acknowledged = flagged.map((item) => item.id).filter((id) => confirmed.includes(id));
  const unconfirmed = status !== "approved" && acknowledged.length < flagged.length;

  const toggle = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const approve = status !== "approved";
      const res = await reviewLesson(lessonId, approve, acknowledged);
      onReviewChange((res.data?.review_status as ReviewStatus) ?? (approve ? "approved" : "needs_review"));
    } catch (err: any) {
      setError(err?.message || c.approveFailed);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel stack" aria-label={c.provenanceTitle}>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <strong>{c.provenanceTitle}</strong>
        <StatusPill tone={ai ? "info" : "neutral"} label={origins[origin] ?? origin} />
        {ai && provenance?.model && <span className="table-meta">{c.model}: {provenance.model}</span>}
        {ai && provenance?.prompt_version && (
          <span className="table-meta">{c.promptVersion}: {provenance.prompt_version}</span>
        )}
        {editedAfterVerification(provenance) && <StatusPill tone="warning" label={c.editedAfterVerification} />}
        <StatusPill
          tone={status === "approved" ? "success" : status === "legacy" ? "neutral" : "warning"}
          label={c.review[status]}
        />
      </div>
      {ai && (
        <p className="form-hint">
          {provenance?.verification?.status && provenance.verification.status !== "none"
            ? fillText(c.verificationStatus, { status: provenance.verification.status })
            : c.verificationNone}
          {" - "}
          {fillText(c.verificationCounts, counts)}
        </p>
      )}
      {status !== "approved" && flagged.length > 0 && (
        <fieldset className="stack">
          <legend>{c.flagsTitle}</legend>
          {flagged.map((item) => (
            <label key={item.id} style={{ display: "flex", gap: 8, alignItems: "flex-start", minHeight: 44 }}>
              <input
                type="checkbox"
                checked={confirmed.includes(item.id)}
                onChange={(e) =>
                  setConfirmed((prev) => (e.target.checked ? [...prev, item.id] : prev.filter((id) => id !== item.id)))
                }
              />
              <span>
                <strong>{fillText(c.flagItem, { number: item.number })}</strong> {item.question}
                <span className="form-hint" style={{ display: "block" }}>{item.notes.join("; ")}</span>
              </span>
            </label>
          ))}
        </fieldset>
      )}
      <div className="table-actions">
        <button
          type="button"
          className={status === "approved" ? "ghost-button" : "primary-button"}
          disabled={busy || (dirty && status !== "approved") || unconfirmed}
          onClick={toggle}
        >
          {status === "approved" ? c.withdraw : c.approve}
        </button>
        <span className="form-hint">{dirty ? c.saveBeforeApprove : c.approveHint}</span>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
    </section>
  );
};
