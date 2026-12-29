import { useQuery } from "@tanstack/react-query";
import { Skeleton } from "./Skeleton";
import { getLearningOutcomes, type DelayedRetention } from "../lib/analyticsApi";
import { useI18n } from "../lib/i18n";

const RELIABLE_N = 30;
const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

const rateText = (r: DelayedRetention) =>
  r.rate === null || r.ci_low === null || r.ci_high === null
    ? "—"
    : `${pct(r.rate)} (95% CI ${pct(r.ci_low)} – ${pct(r.ci_high)})`;

export const LearningOutcomesPanel = ({ days }: { days: number }) => {
  const { t } = useI18n();
  const text = t.activationFunnel.outcomes;
  const q = useQuery({ queryKey: ["learning-outcomes", days], queryFn: () => getLearningOutcomes(days) });

  if (q.isLoading) {
    return (
      <div className="panel" aria-busy="true">
        <Skeleton height={28} />
        <Skeleton height={28} />
      </div>
    );
  }
  if (q.error || !q.data) {
    return (
      <div className="form-error" role="alert">
        {q.error instanceof Error && q.error.message ? q.error.message : text.loadFailed}
      </div>
    );
  }

  const d = q.data;
  const r = d.delayed_retention;
  const errK = Object.entries(d.err_k);

  return (
    <div className="panel">
      <h3 className="panel-heading">{text.title}</h3>
      <p className="funnel-note">{text.hint}</p>
      <p>
        <span className="text-muted">{text.retention}: </span>
        <strong style={{ fontVariantNumeric: "tabular-nums" }}>{rateText(r)}</strong>
      </p>
      <p className="funnel-note">
        {text.reviews.replace("{n}", String(r.n)).replace("{learners}", String(r.learners))}
      </p>
      {!!r.awaiting && <p className="funnel-note">{text.awaiting.replace("{n}", String(r.awaiting))}</p>}
      {r.n === 0 && <p className="funnel-note">{text.none}</p>}
      {r.n > 0 && r.n < RELIABLE_N && (
        <p className="form-error" role="status">{text.small}</p>
      )}
      {r.unknown > 0 && <p className="funnel-note">{text.unknown.replace("{n}", String(r.unknown))}</p>}

      {errK.length > 0 && (
        <p>
          <span className="text-muted">{text.errK}: </span>
          {errK.map(([k, v]) => `k=${k}: ${pct(v)}`).join(" · ")}
        </p>
      )}

      {d.weekly.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <h4>{text.weekly}</h4>
          <table className="cohort-table">
            <thead>
              <tr>
                <th>{text.weekOf}</th>
                <th>n</th>
                <th>{text.retention}</th>
                <th>{text.learners}</th>
              </tr>
            </thead>
            <tbody>
              {d.weekly.map((w) => (
                <tr key={w.week_start}>
                  <td style={{ fontWeight: 600 }}>{w.week_start}</td>
                  <td>{w.n}</td>
                  <td>
                    {rateText(w)}
                    {w.n < RELIABLE_N && <span className="text-muted"> · {text.smallShort}</span>}
                  </td>
                  <td>{w.learners}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {d.source_data_since && (
        <p className="funnel-note">{text.sourceSince.replace("{date}", d.source_data_since.slice(0, 10))}</p>
      )}
    </div>
  );
};
