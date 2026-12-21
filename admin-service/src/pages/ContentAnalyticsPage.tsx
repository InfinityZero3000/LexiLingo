import { fillText } from "../lib/deletion";
import { useI18n } from "../lib/i18n";
import React, { useEffect, useState } from "react";
import { SectionHeader } from "../components/SectionHeader";
import { StatCard } from "../components/StatCard";
import { DataTable } from "../components/DataTable";
import { StatusPill } from "../components/StatusPill";
import { EmptyState } from "../components/EmptyState";
import {
  getContentPerformance,
  getVocabEffectiveness,
  type ContentPerformance,
  type VocabEffectiveness,
} from "../lib/adminApi";

const RateBarCell = ({
  percent,
  tone,
  label,
}: {
  percent: number;
  tone: "success" | "warning" | "danger" | "info";
  label: string;
}) => {
  const clamped = Math.max(0, Math.min(100, percent));
  const fillColor =
    tone === "success"
      ? "var(--success)"
      : tone === "info"
        ? "#FF7A00"
        : tone === "warning"
          ? "#F59E0B"
          : "var(--danger)";

  return (
    <div style={{ display: "inline-flex", alignItems: "center", gap: 10, justifyContent: "center" }}>
      <div
        aria-hidden="true"
        style={{
          width: 64,
          height: 6,
          borderRadius: 999,
          background: "var(--panel-soft)",
          overflow: "hidden",
          flexShrink: 0,
        }}
      >
        <div
          style={{
            width: `${clamped}%`,
            height: "100%",
            borderRadius: 999,
            background: fillColor,
            transition: "width 0.35s ease",
          }}
        />
      </div>
      <StatusPill tone={tone} label={label} />
    </div>
  );
};

export const ContentAnalyticsPage = () => {
  const { t } = useI18n();
  const [perf, setPerf] = useState<ContentPerformance | null>(null);
  const [vocab, setVocab] = useState<VocabEffectiveness | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    Promise.allSettled([getContentPerformance(), getVocabEffectiveness()])
      .then((results) => {
        const [perfRes, vocabRes] = results;
        if (perfRes.status === "fulfilled") setPerf(perfRes.value.data || null);
        if (vocabRes.status === "fulfilled") setVocab(vocabRes.value.data || null);
        const failures = results.filter((r): r is PromiseRejectedResult => r.status === "rejected");
        if (failures.length) {
          setError(
            failures
              .map((r) => (r.reason instanceof Error && r.reason.message ? r.reason.message : t.contentMetrics.loadFailed))
              .join(" · "),
          );
        }
      })
      .finally(() => setLoading(false));
  }, [t.contentMetrics.loadFailed]);

  if (loading) return <div className="loading">{t.contentMetrics.loading}</div>;

  const totalEnrollments = perf?.courses?.reduce((s, c) => s + c.enrollments, 0) || 0;
  const avgCompletion = perf?.courses?.length
    ? Math.round(perf.courses.reduce((s, c) => s + c.completion_rate, 0) / perf.courses.length)
    : 0;
  const totalLessonAttempts = perf?.lessons?.reduce((s, l) => s + l.attempts, 0) || 0;

  return (
    <div className="stack">
      <SectionHeader title={t.contentMetrics.title} description={t.contentMetrics.description} />

      {error && <div className="form-error">{error}</div>}

      {/* Summary Cards */}
      <div className="card-grid">
        <StatCard
          label={t.contentMetrics.enrollments}
          value={totalEnrollments.toLocaleString()}
          trend={fillText(t.contentMetrics.courseCount, { 1: perf?.courses?.length || 0 })}
          variant="blue"
          accent="orange"
        />
        <StatCard
          label={t.contentMetrics.completionRate}
          value={`${avgCompletion}%`}
          trend={avgCompletion >= 50 ? t.contentMetrics.goodCompletion : t.contentMetrics.optimize}
          accent="teal"
        />
        <StatCard
          label={t.contentMetrics.lessonAttempts}
          value={totalLessonAttempts.toLocaleString()}
          trend={fillText(t.contentMetrics.lessonCount, { 1: perf?.lessons?.length || 0 })}
          accent="berry"
        />
        <StatCard
          label={t.contentMetrics.vocabulary}
          value={String(vocab?.total_words || 0)}
          trend={fillText(t.contentMetrics.mastery, { 1: Math.round(vocab?.avg_mastery_rate || 0) })}
          variant="dark"
          accent="ink"
        />
      </div>

      {/* Course Performance */}
      <div className="panel">
        <h3 className="panel-heading">{t.contentMetrics.coursePerformance}</h3>
        {!perf?.courses?.length ? (
          <EmptyState title={t.contentMetrics.noData} description={t.contentMetrics.noCourses} />
        ) : (
          <DataTable
            columns={[
              {
                header: t.contentMetrics.course,
                render: (row) => <span className="table-title">{row.course_title}</span>,
              },
              {
                header: t.contentMetrics.enrolled,
                render: (row) => (
                  <span className="table-meta" style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                    {row.enrollments.toLocaleString()}
                  </span>
                ),
                align: "center",
              },
              {
                header: t.contentMetrics.completed,
                render: (row) => (
                  <span className="table-meta" style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                    {row.completions.toLocaleString()}
                  </span>
                ),
                align: "center",
              },
              {
                header: t.contentMetrics.rate,
                render: (row) => (
                  <RateBarCell
                    percent={row.completion_rate}
                    tone={row.completion_rate >= 50 ? "success" : row.completion_rate >= 20 ? "warning" : "danger"}
                    label={`${Math.round(row.completion_rate)}%`}
                  />
                ),
                align: "center",
              },
              {
                header: t.contentMetrics.averageScore,
                render: (row) => (
                  <StatusPill
                    tone={row.avg_score >= 80 ? "success" : row.avg_score >= 50 ? "info" : "warning"}
                    label={`${Math.round(row.avg_score)}`}
                  />
                ),
                align: "center",
              },
              {
                header: t.contentMetrics.averageTime,
                render: (row) => (
                  <span className="status-pill neutral" style={{ fontVariantNumeric: "tabular-nums" }}>
                    {fillText(t.contentMetrics.minutes, { n: Math.round(row.avg_time_minutes) })}
                  </span>
                ),
                align: "center",
              },
            ]}
            rows={perf.courses}
          />
        )}
      </div>

      {/* Lesson Performance */}
      <div className="panel">
        <h3 className="panel-heading">{t.contentMetrics.lessonPerformance}</h3>
        {!perf?.lessons?.length ? (
          <EmptyState title={t.contentMetrics.noData} description={t.contentMetrics.noLessons} />
        ) : (
          <DataTable
            columns={[
              {
                header: t.contentMetrics.lesson,
                render: (row) => <span className="table-title">{row.lesson_title}</span>,
              },
              {
                header: t.contentMetrics.attempts,
                render: (row) => (
                  <span className="table-meta" style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                    {row.attempts.toLocaleString()}
                  </span>
                ),
                align: "center",
              },
              {
                header: t.contentMetrics.completed,
                render: (row) => {
                  const pct = row.attempts > 0 ? (row.completions / row.attempts) * 100 : 0;
                  return (
                    <RateBarCell
                      percent={pct}
                      tone={pct >= 60 ? "success" : pct >= 30 ? "info" : "warning"}
                      label={row.completions.toLocaleString()}
                    />
                  );
                },
                align: "center",
              },
              {
                header: t.contentMetrics.averageScore,
                render: (row) => (
                  <RateBarCell
                    percent={row.avg_score}
                    tone={row.avg_score >= 80 ? "success" : row.avg_score >= 50 ? "warning" : "danger"}
                    label={`${Math.round(row.avg_score)}`}
                  />
                ),
                align: "center",
              },
            ]}
            rows={perf.lessons}
          />
        )}
      </div>

      {/* Hardest Vocabulary */}
      <div className="panel">
        <h3 className="panel-heading">{t.contentMetrics.hardestWords}</h3>
        {!vocab?.hardest_words?.length ? (
          <EmptyState title={t.contentMetrics.noData} description={t.contentMetrics.noVocabulary} />
        ) : (
          <DataTable
            columns={[
              {
                header: t.contentMetrics.word,
                render: (row) => <span className="table-title">{row.word}</span>,
              },
              {
                header: t.contentMetrics.recallRate,
                render: (row) => (
                  <RateBarCell
                    percent={row.mastery_rate}
                    tone={row.mastery_rate >= 50 ? "success" : row.mastery_rate >= 25 ? "warning" : "danger"}
                    label={`${Math.round(row.mastery_rate)}%`}
                  />
                ),
                align: "center",
              },
              {
                header: t.contentMetrics.averageReviews,
                render: (row) => (
                  <span className="status-pill neutral" style={{ fontVariantNumeric: "tabular-nums" }}>
                    {Math.round(row.avg_reviews)}
                  </span>
                ),
                align: "center",
              },
            ]}
            rows={vocab.hardest_words}
          />
        )}
      </div>
    </div>
  );
};
