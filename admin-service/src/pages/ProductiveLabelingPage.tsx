import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { EmptyState } from "../components/EmptyState";
import { ProductiveLabelReportPanel } from "../components/ProductiveLabelReportPanel";
import { SectionHeader } from "../components/SectionHeader";
import { Skeleton } from "../components/Skeleton";
import { StatusPill } from "../components/StatusPill";
import { ApiError } from "../lib/api";
import { useI18n } from "../lib/i18n";
import {
  LABEL_CRITERIA,
  LABEL_SCALE,
  getNextLabelItem,
  submitLabelRating,
  type LabelCriterion,
  type LabelItem,
  type LabelRating,
} from "../lib/productiveLabelsApi";
import { usePermissions } from "../lib/usePermissions";

type Scores = Partial<Record<LabelCriterion, number>>;

const RatingCard = ({ item, busy, error, onSkip, onSubmit }: {
  item: LabelItem;
  busy: boolean;
  error: string | null;
  onSkip: () => void;
  onSubmit: (rating: LabelRating) => void;
}) => {
  const { t } = useI18n();
  const r = t.productiveLabels.rate;
  const [scores, setScores] = useState<Scores>({});
  const [unratable, setUnratable] = useState(false);
  const [note, setNote] = useState("");
  const complete = unratable || LABEL_CRITERIA.every((c) => scores[c] !== undefined);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!complete || busy) return;
    const trimmed = note.trim() || undefined;
    onSubmit(
      unratable
        ? { unratable: true, note: trimmed }
        : { ...(scores as Record<LabelCriterion, number>), note: trimmed },
    );
  };

  return (
    <form className="panel stack" onSubmit={submit} aria-label={t.productiveLabels.title}>
      <div className="cluster">
        <StatusPill tone="info" label={`${r.level}: ${item.cefr}`} />
      </div>
      <div className="stack">
        <h3>{r.prompt}</h3>
        <p className="label-text">{item.prompt}</p>
        <h3>{r.answer}</h3>
        <p className="label-text" data-testid="label-answer">{item.answer}</p>
      </div>

      <h3>{r.criteriaTitle}</h3>
      {LABEL_CRITERIA.map((criterion) => (
        <fieldset key={criterion} className="label-criterion" disabled={unratable || busy}>
          <legend>{r.criteria[criterion].name}</legend>
          <span className="table-sub">{r.criteria[criterion].hint}</span>
          <div className="label-scale" role="radiogroup" aria-label={r.criteria[criterion].name}>
            {LABEL_SCALE.map((value) => (
              <label key={value}>
                <input
                  type="radio"
                  name={criterion}
                  value={value}
                  checked={scores[criterion] === value}
                  onChange={() => setScores((current) => ({ ...current, [criterion]: value }))}
                />
                <span>{r.scale[value]}</span>
              </label>
            ))}
          </div>
        </fieldset>
      ))}

      <label className="cluster" style={{ minHeight: 44 }}>
        <input type="checkbox" checked={unratable} disabled={busy} onChange={(e) => setUnratable(e.target.checked)} />
        <span>
          {r.unratable} <span className="table-sub">{r.unratableHint}</span>
        </span>
      </label>

      <label className="stack">
        <span>{r.note}</span>
        <textarea rows={2} maxLength={1000} value={note} disabled={busy} onChange={(e) => setNote(e.target.value)} />
      </label>

      {error && <div className="form-error" role="alert">{error}</div>}
      {!complete && <div className="table-sub">{r.incomplete}</div>}
      <div className="cluster">
        <button type="submit" className="primary-button" style={{ minHeight: 44 }} disabled={!complete || busy}>
          {busy ? r.submitting : r.submit}
        </button>
        <button type="button" className="ghost-button" style={{ minHeight: 44 }} disabled={busy} onClick={onSkip}>
          {r.skip}
        </button>
      </div>
    </form>
  );
};

export const ProductiveLabelingPage = () => {
  const { t } = useI18n();
  const r = t.productiveLabels.rate;
  const { can } = usePermissions();
  const canRate = can("productive_labels:rate");
  const canRead = can("productive_labels:read");
  const queryClient = useQueryClient();
  const [skipped, setSkipped] = useState<string[]>([]);
  const [flash, setFlash] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const next = useQuery({
    queryKey: ["productive-labels", "next", skipped],
    queryFn: () => getNextLabelItem(skipped),
    enabled: canRate,
    staleTime: Infinity,
    gcTime: 0,
  });
  const item = next.data ?? null;

  const rate = useMutation({
    mutationFn: ({ id, rating }: { id: string; rating: LabelRating }) => submitLabelRating(id, rating),
    onSuccess: () => {
      setError(null);
      setFlash(r.saved);
      void queryClient.invalidateQueries({ queryKey: ["productive-labels"] });
    },
    onError: (failure) => {
      const already = failure instanceof ApiError && failure.status === 409;
      setError(already ? r.alreadyRated : r.submitFailed);
      if (already) void queryClient.invalidateQueries({ queryKey: ["productive-labels", "next"] });
    },
  });

  return (
    <div className="stack">
      <SectionHeader title={t.productiveLabels.title} description={t.productiveLabels.description} />
      {flash && <div className="kg-flash" role="status"><span>{flash}</span></div>}

      {canRate && (
        <>
          {next.isLoading && <Skeleton height={320} />}
          {next.isError && (
            <div className="form-error" role="alert">
              <span>{r.loadFailed}</span>{" "}
              <button type="button" className="ghost-button small" onClick={() => void next.refetch()}>
                <RefreshCw size={14} aria-hidden="true" /> {r.retry}
              </button>
            </div>
          )}
          {next.isSuccess && !item && <EmptyState title={r.empty.title} description={r.empty.description} />}
          {item && (
            <RatingCard
              key={item.question_attempt_id}
              item={item}
              busy={rate.isPending || next.isFetching}
              error={error}
              onSkip={() => {
                setError(null);
                setFlash(null);
                setSkipped((current) => [...current, item.question_attempt_id]);
              }}
              onSubmit={(rating) => {
                setFlash(null);
                rate.mutate({ id: item.question_attempt_id, rating });
              }}
            />
          )}
        </>
      )}

      {canRead && <ProductiveLabelReportPanel />}
    </div>
  );
};
