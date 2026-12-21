import { useQuery } from "@tanstack/react-query";
import { StatCard } from "../StatCard";
import { StatusPill } from "../StatusPill";
import { DataTable, Column } from "../DataTable";
import { EmptyState } from "../EmptyState";
import { getUserProductiveGrading, type UserGradingItem } from "../../lib/userSupportApi";
import { useI18n } from "../../lib/i18n";

const failure = (err: unknown, fallback: string) => (err instanceof Error && err.message ? err.message : fallback);
const percent = (value: number | null) => (value == null ? "—" : `${Math.round(value * 100)}%`);

export const UserProductiveGradingPanel = ({ userId }: { userId: string }) => {
  const { t, locale } = useI18n();
  const g = t.grading;
  const query = useQuery({ queryKey: ["support-productive-grading", userId], queryFn: () => getUserProductiveGrading(userId) });
  const data = query.data;
  const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString(locale === "vi" ? "vi-VN" : "en-GB") : "—");

  const columns: Column<UserGradingItem>[] = [
    { header: g.user.when, render: (i) => when(i.graded_at) },
    { header: g.skill, render: (i) => g.skills[i.skill] ?? i.skill },
    {
      header: g.user.result,
      render: (i) =>
        i.outcome === "graded"
          ? <StatusPill tone={i.passed ? "success" : "warning"} label={`${i.score?.toFixed(0)} / 100`} />
          : <StatusPill tone="neutral" label={`${g.abstained}: ${i.outcome}`} />,
    },
  ];

  return (
    <div className="stack">
      <p className="text-muted">{g.user.hint}</p>
      {query.error && <div className="form-error" role="alert">{failure(query.error, g.user.loadFailed)}</div>}
      {query.isLoading && <p className="text-muted">{t.common.loading}</p>}
      {data && data.skills.length === 0 && <EmptyState title={g.user.none} description={g.user.noneHint} />}
      {data?.skills.map((s) => (
        <div key={s.skill} className="stack">
          <h3>{g.skills[s.skill] ?? s.skill}</h3>
          <div className="card-grid">
            <StatCard label={g.user.gradedCount} value={String(s.graded)} accent="teal" />
            <StatCard label={g.user.abstainedCount} value={String(s.abstained)} accent="ink" />
            <StatCard label={g.meanScore} value={s.mean_score == null ? "—" : s.mean_score.toFixed(1)} note={`${g.passRate}: ${percent(s.pass_rate)}`} accent="orange" />
            <StatCard label={g.user.lastGraded} value={when(s.last_graded_at)} accent="ink" />
          </div>
        </div>
      ))}
      {data && data.recent.length > 0 && (
        <>
          <h3>{g.user.recent}</h3>
          <DataTable columns={columns} rows={data.recent} rowKey={(i) => `${i.skill}:${i.graded_at}:${i.outcome}`} />
        </>
      )}
      {data && <p className="text-muted text-small">{g.user.retention.replace("{days}", String(data.retention_days))}</p>}
    </div>
  );
};
