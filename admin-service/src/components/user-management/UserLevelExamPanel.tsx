import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StatusPill } from "../StatusPill";
import { DataTable, Column } from "../DataTable";
import { EmptyState } from "../EmptyState";
import { ReasonDialog } from "./ReasonDialog";
import {
  EXCUSE_MIN_REASON,
  excuseLevelExamSitting,
  getUserLevelExam,
  type LevelExamSitting,
} from "../../lib/userSupportApi";
import { useI18n } from "../../lib/i18n";

const failure = (err: unknown, fallback: string) => (err instanceof Error && err.message ? err.message : fallback);

// An open sitting past its deadline is a lapse: the server already counts it as one.
const shownStatus = (s: LevelExamSitting) => (s.status === "in_progress" && s.excusable ? "expired" : s.status);
const tone = (s: LevelExamSitting) => (s.excusable ? "warning" : s.result_level ? "success" : "neutral");

/** Promotion-exam sittings for support, with a way to excuse a failed one (audited, reason required). */
export const UserLevelExamPanel = ({ userId, canExcuse }: { userId: string; canExcuse: boolean }) => {
  const { t, locale } = useI18n();
  const x = t.levelExamSupport;
  const queryClient = useQueryClient();
  const [target, setTarget] = useState<LevelExamSitting | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = ["support-level-exam", userId];
  const query = useQuery({ queryKey: key, queryFn: () => getUserLevelExam(userId) });
  const excuse = useMutation({
    mutationFn: (reason: string) => excuseLevelExamSitting(userId, target!.id, reason),
    onSuccess: (data) => {
      queryClient.setQueryData(key, data);
      setTarget(null);
      setError(null);
    },
    onError: (err) => setError(failure(err, x.excuseFailed)),
  });
  const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString(locale === "vi" ? "vi-VN" : "en-GB") : "—");
  const data = query.data;

  const columns: Column<LevelExamSitting>[] = [
    { header: x.started, render: (s) => when(s.started_at) },
    { header: x.levels, render: (s) => `${s.from_level} → ${s.levels.join(", ") || "—"}` },
    {
      header: x.status,
      render: (s) => (
        <StatusPill tone={tone(s)} label={x[`status_${shownStatus(s)}`]} />
      ),
    },
    { header: x.result, render: (s) => (s.result_level ? x.passed.replace("{level}", s.result_level) : s.excusable ? x.failed : "—") },
    ...(canExcuse
      ? [{
          header: "",
          render: (s: LevelExamSitting) =>
            s.excusable ? (
              <button
                className="ghost-button"
                style={{ borderRadius: "9999px" }}
                onClick={() => { setError(null); setTarget(s); }}
              >
                {x.excuse}
              </button>
            ) : null,
        }]
      : []),
  ];

  return (
    <div className="stack">
      <p className="text-muted">{x.hint}</p>
      {query.error && <div className="form-error" role="alert">{failure(query.error, t.support.loadFailed)}</div>}
      {query.isLoading && <p className="text-muted">{t.common.loading}</p>}
      {data && (
        <StatusPill
          tone={data.retry_at ? "warning" : "success"}
          label={data.retry_at ? x.cooldownUntil.replace("{time}", when(data.retry_at)) : x.noCooldown}
        />
      )}
      {data && data.sittings.length === 0 && <EmptyState title={x.none} />}
      {data && data.sittings.length > 0 && <DataTable columns={columns} rows={data.sittings} rowKey={(s) => s.id} />}
      {target && (
        <ReasonDialog
          title={x.excuseTitle}
          description={x.excuseHint}
          confirmLabel={x.excuse}
          minLength={EXCUSE_MIN_REASON}
          hint={x.reasonHint.replace("{count}", String(EXCUSE_MIN_REASON))}
          busy={excuse.isPending}
          error={error}
          onSubmit={(reason) => excuse.mutate(reason)}
          onClose={() => setTarget(null)}
        />
      )}
    </div>
  );
};
