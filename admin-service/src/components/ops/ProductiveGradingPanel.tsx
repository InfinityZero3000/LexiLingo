import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { StatCard } from "../StatCard";
import { StatusPill } from "../StatusPill";
import { DataTable, Column } from "../DataTable";
import { EmptyState } from "../EmptyState";
import { BentoTooltip } from "../dashboard/BentoChartPrimitives";
import { getProductiveGrading, type GradingWindow, type ProductiveGradingOverview } from "../../lib/opsApi";
import { useI18n } from "../../lib/i18n";

type Cell = ProductiveGradingOverview["by_skill_cefr"][number];

const percent = (value: number | null | undefined) => (value == null ? "—" : `${Math.round(value * 100)}%`);
const score = (value: number | null | undefined) => (value == null ? "—" : value.toFixed(1));
const seconds = (ms: number | null | undefined) => (ms == null ? "—" : `${(ms / 1000).toFixed(1)} s`);

export const ProductiveGradingPanel = () => {
  const { t } = useI18n();
  const g = t.grading;
  const query = useQuery({ queryKey: ["ops-productive-grading"], queryFn: getProductiveGrading, refetchInterval: 60_000 });
  const data = query.data;

  const modeLabel = data?.mode === "shadow" ? g.modeShadow : data?.mode === "off" ? g.modeOff : g.modeOther;
  const firing = data ? firingRules(data, t.grading) : [];

  const windows: [string, GradingWindow][] = data
    ? [[g.window1, data.windows["1d"]], [g.window7, data.windows["7d"]], [g.window30, data.windows["30d"]]]
    : [];
  const reasons = Object.entries(data?.windows["30d"].abstain_reasons ?? {}).sort((a, b) => b[1] - a[1]);
  const skipped = Object.entries(data?.windows["30d"].skipped ?? {});
  const cellColumns: Column<Cell>[] = [
    { header: g.skill, render: (c) => g.skills[c.skill] ?? c.skill },
    { header: g.level, render: (c) => c.cefr },
    { header: g.count, render: (c) => c.n },
    { header: g.meanScore, render: (c) => score(c.mean_score) },
    { header: g.passRate, render: (c) => percent(c.pass_rate) },
  ];

  return (
    <section className="panel stack" aria-label={g.title}>
      <div>
        <h2>{g.title}</h2>
        <p className="text-muted">{g.hint}</p>
      </div>
      {query.error && <div className="form-error" role="alert">{query.error instanceof Error && query.error.message ? query.error.message : g.loadFailed}</div>}

      {data && (
        <>
          <div className="cluster">
            <StatusPill tone={data.mode === "shadow" ? "success" : "neutral"} label={`${g.mode}: ${modeLabel}`} />
            <StatusPill tone="neutral" label={`${g.cap}: ${data.thresholds.daily_cap} (${g.capHint})`} />
            <StatusPill tone="neutral" label={`${g.last}: ${data.last_graded_day ?? g.never}`} />
            <StatusPill tone={firing.length ? "danger" : "success"} label={firing.length ? `${g.firing}: ${firing.length}` : g.quiet} />
          </div>
          {firing.map((line) => <div key={line} className="form-error" role="alert">{line}</div>)}

          {data.windows["30d"].n === 0 ? (
            <EmptyState title={g.empty} description={g.emptyHint} />
          ) : (
            <>
              {windows.map(([label, w]) => (
                <div key={label} className="stack">
                  <h3>{label}</h3>
                  <div className="card-grid">
                    <StatCard label={g.graded} value={String(w.graded)} accent="teal" />
                    <StatCard
                      label={g.abstainRate}
                      value={percent(w.abstain_rate)}
                      note={w.abstain_ci ? `${g.ci}: ${percent(w.abstain_ci[0])}–${percent(w.abstain_ci[1])}` : undefined}
                      accent={w.abstain_rate != null && w.abstain_rate > data.thresholds.abstain_lower_bound ? "berry" : "ink"}
                    />
                    <StatCard label={g.passRate} value={percent(w.pass_rate)} note={`${g.meanScore}: ${score(w.mean_score)}`} accent="orange" />
                    <StatCard label={g.latency} value={seconds(w.mean_latency_ms)} accent="ink" />
                  </div>
                </div>
              ))}

              <h3>{g.trend}</h3>
              <div className="chart-container">
                <ResponsiveContainer width="100%" height={220}>
                  <BarChart data={data.series} margin={{ top: 5, right: 20, left: 0, bottom: 5 }}>
                    <CartesianGrid strokeDasharray="4 4" vertical={false} stroke="var(--line)" />
                    <XAxis dataKey="day" tick={{ fontSize: 12, fill: "var(--muted)" }} axisLine={false} tickLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: "var(--muted)" }} axisLine={false} tickLine={false} />
                    <Tooltip content={<BentoTooltip dark={false} />} cursor={{ fill: "rgba(148, 163, 184, 0.1)" }} />
                    <Legend />
                    <Bar dataKey="graded" stackId="a" fill="#FF4D00" name={g.graded} radius={[6, 6, 6, 6]} />
                    <Bar dataKey="abstained" stackId="a" fill="#FDBA74" name={g.abstained} radius={[6, 6, 6, 6]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>

              <h3>{g.reasons}</h3>
              <div className="cluster">
                {reasons.map(([reason, count]) => (
                  <StatusPill key={reason} tone={reason === "grader_unreachable" ? "danger" : "neutral"} label={`${reason}: ${count}`} />
                ))}
                {skipped.map(([kind, count]) => (
                  <StatusPill key={kind} tone="warning" label={`${g.outcomes[kind] ?? kind}: ${count}`} />
                ))}
                {reasons.length === 0 && <span className="text-muted">{g.noReasons}</span>}
              </div>

              <h3>{g.cells}</h3>
              <DataTable columns={cellColumns} rows={data.by_skill_cefr} rowKey={(c) => `${c.skill}:${c.cefr}`} />
            </>
          )}

          <h3>{g.alerts}</h3>
          <p className="text-muted">{g.alertsHint.replace("{days}", String(data.thresholds.window_days)).replace("{n}", String(data.thresholds.min_n))}</p>
          <ul>
            <li>{g.ruleUnreachable.replace("{v}", percent(data.thresholds.unreachable_rate))}</li>
            <li>{g.ruleAbstain.replace("{v}", percent(data.thresholds.abstain_lower_bound))}</li>
            <li>{g.ruleLatency.replace("{v}", String(data.thresholds.mean_latency_ms / 1000))}</li>
          </ul>
        </>
      )}
    </section>
  );
};

const firingRules = (data: ProductiveGradingOverview, g: typeof import("../../lib/i18n/vi").default.grading): string[] => {
  const w = data.alert_window;
  const th = data.thresholds;
  if (w.n < th.min_n) return [];
  const rules: string[] = [];
  if ((w.unreachable_rate ?? 0) >= th.unreachable_rate) rules.push(g.ruleUnreachable.replace("{v}", percent(th.unreachable_rate)));
  if ((w.abstain_ci?.[0] ?? 0) > th.abstain_lower_bound) rules.push(g.ruleAbstain.replace("{v}", percent(th.abstain_lower_bound)));
  if ((w.mean_latency_ms ?? 0) > th.mean_latency_ms) rules.push(g.ruleLatency.replace("{v}", String(th.mean_latency_ms / 1000)));
  return rules;
};
