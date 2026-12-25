import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { StatCard } from "./StatCard";
import { StatusPill } from "./StatusPill";
import { Skeleton } from "./Skeleton";
import { useI18n } from "../lib/i18n";
import { fmt } from "../lib/kgPrerequisiteForm";
import { getLabelReport, type LabelVerdict } from "../lib/productiveLabelsApi";

const TONE: Record<LabelVerdict, "success" | "warning" | "info" | "danger" | "neutral"> = {
  passed: "success",
  failed: "danger",
  inconclusive: "warning",
  insufficient: "neutral",
};

const fixed = (value: number | null | undefined, digits = 2) => (value == null ? "—" : value.toFixed(digits));

export const ProductiveLabelReportPanel = () => {
  const { t } = useI18n();
  const r = t.productiveLabels.report;
  const query = useQuery({ queryKey: ["productive-labels", "report"], queryFn: getLabelReport });
  const data = query.data;
  const agreement = data?.agreement ?? null;
  const gate = (name: string) => {
    const state = agreement?.gates[name];
    return state == null ? r.gateOpen : state ? r.gatePass : r.gateFail;
  };
  const oneRater = data !== undefined && data.counts.labels > 0 && (agreement ? agreement.rater_kappa == null : data.counts.double_rated_items === 0);

  return (
    <section className="panel stack" aria-label={r.title}>
      <div className="cluster cluster--between">
        <div>
          <h2>{r.title}</h2>
          <p className="text-muted">{r.hint}</p>
        </div>
        <button type="button" className="ghost-button small" onClick={() => void query.refetch()} disabled={query.isFetching}>
          <RefreshCw size={14} aria-hidden="true" /> {r.refresh}
        </button>
      </div>

      {query.isLoading && <Skeleton height={120} />}
      {query.isError && <div className="form-error" role="alert">{r.loadFailed}</div>}

      {data && (
        <>
          <div className="cluster">
            <StatusPill tone={TONE[data.verdict]} label={`${r.verdictTitle}: ${r.verdicts[data.verdict]}`} />
            <StatusPill
              tone="neutral"
              label={data.current_versions ? fmt(r.versions, { grader: data.current_versions.grader, rubric: data.current_versions.rubric }) : r.noVersions}
            />
          </div>
          <p className="text-muted">
            {fmt(r.verdictHint, { double: data.thresholds.min_double_rated, kappa: data.thresholds.rater_kappa })}
          </p>
          <p>{fmt(r.progress, { n: agreement?.n ?? 0, min: data.thresholds.min_labelled })}</p>
          {data.reasons.length > 0 && (
            <ul aria-label={r.details} className="table-sub">
              {data.reasons.map((reason) => <li key={reason}>{reason}</li>)}
            </ul>
          )}
          {oneRater && <div className="form-error" role="status">{r.oneRater}</div>}

          <div className="card-grid">
            <StatCard label={r.items} value={String(data.counts.items)} accent="teal" />
            <StatCard label={r.labels} value={String(data.counts.labels)} accent="orange" note={`${r.unratable}: ${data.counts.unratable}`} />
            <StatCard label={r.doubleRated} value={String(data.counts.double_rated_items)} accent="ink" />
            {(["holdout", "calibration"] as const).map((split) => (
              <StatCard
                key={split}
                label={r[split]}
                value={String(data.counts.by_split[split].items)}
                note={fmt(r.split, data.counts.by_split[split])}
                accent="ink"
              />
            ))}
          </div>

          {agreement && (
            <div className="stack">
              <h3>{r.agreementTitle}</h3>
              <div className="card-grid">
                <StatCard label={r.mae} value={fixed(agreement.mae, 1)} note={gate("mae")} accent="ink" />
                <StatCard label={r.kappa} value={fixed(agreement.kappa_vs_human)} note={gate("kappa")} accent="ink" />
                <StatCard
                  label={r.falsePasses}
                  value={`${agreement.false_passes}/${agreement.human_fails}`}
                  note={gate("false_pass")}
                  accent="ink"
                />
                <StatCard
                  label={r.raterKappa}
                  value={agreement.rater_kappa == null ? r.notMeasured : fixed(agreement.rater_kappa)}
                  note={`${agreement.double_rated}`}
                  accent="ink"
                />
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
};
