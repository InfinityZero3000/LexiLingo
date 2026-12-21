import { fillText } from "../lib/deletion";
import { useI18n } from "../lib/i18n";
import React, { useCallback, useEffect, useState } from "react";
import { Activity, AlertTriangle, CheckCircle2, Clock, Gauge, RefreshCw } from "lucide-react";
import { DataTable } from "../components/DataTable";
import { EmptyState } from "../components/EmptyState";
import { SectionHeader } from "../components/SectionHeader";
import { StatCard } from "../components/StatCard";
import { StatusPill } from "../components/StatusPill";
import {
  getAiQualitySummary,
  type AiQualityEndpointBreakdown,
  type AiQualityFailure,
  type AiQualityResponse,
} from "../lib/aiQualityApi";

const pctTone = (value: number): "success" | "warning" | "danger" =>
  value >= 95 ? "success" : value >= 85 ? "warning" : "danger";

export const AiQualityDashboardPage = () => {
  const { t } = useI18n();
  const [data, setData] = useState<AiQualityResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await getAiQualitySummary(500));
    } catch (err: any) {
      setError(err?.message || t.aiQualityMetrics.loadFailed);
    } finally {
      setLoading(false);
    }
  }, [t.aiQualityMetrics.loadFailed]);

  useEffect(() => {
    void load();
  }, [load]);

  const summary = data?.summary;
  const hasEvents = Boolean(summary?.total_events);

  return (
    <div className="stack">
      <SectionHeader
        title={t.aiQualityMetrics.title}
        description={t.aiQualityMetrics.description}
        action={
          <button className="ghost-button small with-icon" onClick={load} disabled={loading}>
            <RefreshCw size={14} className={loading ? "is-spinning" : undefined} aria-hidden="true" />
            {t.aiQualityMetrics.refresh}
          </button>
        }
      />

      {error && <div className="form-error">{error}</div>}
      {loading && <div className="loading">{t.aiQualityMetrics.loading}</div>}

      {!loading && !error && !hasEvents ? (
        <EmptyState
          icon={<AlertTriangle />}
          title={t.aiQualityMetrics.noEvents}
          description={t.aiQualityMetrics.noEventsDescription}
        />
      ) : summary ? (
        <>
          <div className="card-grid">
            <StatCard
              label={t.aiQualityMetrics.events}
              value={String(summary.total_events)}
              accent="ink"
              note={data?.source}
              icon={<Activity size={16} aria-hidden="true" />}
            />
            <StatCard
              label={t.aiQualityMetrics.successRate}
              value={`${summary.success_rate.toFixed(1)}%`}
              accent="teal"
              variant="blue"
              icon={<CheckCircle2 size={16} aria-hidden="true" />}
            />
            <StatCard
              label={t.aiQualityMetrics.averageLatency}
              value={`${Math.round(summary.average_latency_ms)} ms`}
              accent="orange"
              icon={<Clock size={16} aria-hidden="true" />}
            />
            <StatCard
              label={t.aiQualityMetrics.p95Latency}
              value={`${Math.round(summary.p95_latency_ms)} ms`}
              accent="berry"
              variant="dark"
              icon={<Gauge size={16} aria-hidden="true" />}
            />
          </div>

          <div className="card-grid">
            <StatCard label={t.aiQualityMetrics.lexiEvents} value={String(summary.lexi.events)} note={fillText(t.aiQualityMetrics.lexiFailures, { 1: summary.lexi.failures })} accent="teal" />
            <StatCard label={t.aiQualityMetrics.sttFailures} value={String(summary.stt.failures)} accent="berry" />
            <StatCard label={t.aiQualityMetrics.ttsFailures} value={String(summary.tts.failures)} accent="orange" />
            <StatCard label={t.aiQualityMetrics.correctionScore} value={summary.correction.average_score ? summary.correction.average_score.toFixed(2) : "--"} note={fillText(t.aiQualityMetrics.correctionEvents, { 1: summary.correction.events })} accent="ink" />
          </div>

          <div className="panel">
            <div className="cluster cluster--between" style={{ padding: "4px 4px 0" }}>
              <h3 className="panel-heading" style={{ padding: 0, margin: 0 }}>{t.aiQualityMetrics.endpointBreakdown}</h3>
              <StatusPill tone="neutral" label={fillText(t.aiQualityMetrics.endpoints, { 1: summary.endpoint_breakdown.length })} />
            </div>
            {!summary.endpoint_breakdown.length ? (
              <EmptyState title={t.aiQualityMetrics.noEndpoints} description={t.aiQualityMetrics.noEndpointsDescription} />
            ) : (
              <DataTable<AiQualityEndpointBreakdown>
                rows={summary.endpoint_breakdown}
                columns={[
                  {
                    header: t.aiQualityMetrics.endpoint,
                    render: (row) => <span className="table-title">{row.endpoint}</span>,
                  },
                  {
                    header: t.aiQualityMetrics.eventCount,
                    render: (row) => <span className="table-meta">{row.total}</span>,
                    align: "center",
                  },
                  {
                    header: t.aiQualityMetrics.failures,
                    render: (row) => (
                      <StatusPill
                        tone={row.failures ? "danger" : "success"}
                        label={fillText(t.aiQualityMetrics.failed, { 1: row.failures })}
                      />
                    ),
                    align: "center",
                  },
                  {
                    header: t.aiQualityMetrics.averageLatency,
                    render: (row) => <span className="table-meta">{Math.round(row.average_latency_ms)} ms</span>,
                    align: "right",
                  },
                ]}
              />
            )}
          </div>

          <div className="panel">
            <div className="cluster cluster--between" style={{ padding: "4px 4px 0" }}>
              <h3 className="panel-heading" style={{ padding: 0, margin: 0 }}>{t.aiQualityMetrics.latestFailures}</h3>
              <StatusPill
                tone={summary.latest_failures.length ? "danger" : "success"}
                label={summary.latest_failures.length ? fillText(t.aiQualityMetrics.incidents, { 1: summary.latest_failures.length }) : t.aiQualityMetrics.zeroIncidents}
              />
            </div>
            {!summary.latest_failures.length ? (
              <EmptyState title={t.aiQualityMetrics.noFailures} description={t.aiQualityMetrics.noFailuresDescription} />
            ) : (
              <DataTable<AiQualityFailure>
                rows={summary.latest_failures}
                columns={[
                  {
                    header: t.aiQualityMetrics.request,
                    render: (row) => (
                      <div>
                        <div className="table-title">{row.request_id || "unknown"}</div>
                        <div className="table-sub">{row.user_id || t.aiQualityMetrics.unknownUser}</div>
                      </div>
                    ),
                  },
                  {
                    header: t.aiQualityMetrics.endpoint,
                    render: (row) => <span className="table-meta">{row.endpoint || "unknown"}</span>,
                  },
                  {
                    header: t.aiQualityMetrics.status,
                    render: (row) => <StatusPill tone="danger" label={row.status || "failed"} />,
                    align: "center",
                  },
                  {
                    header: t.aiQualityMetrics.latency,
                    render: (row) => <span className="table-meta">{row.latency_ms ? `${Math.round(row.latency_ms)} ms` : "--"}</span>,
                    align: "right",
                  },
                  {
                    header: t.aiQualityMetrics.error,
                    render: (row) => <span className="table-sub">{row.error || t.aiQualityMetrics.noMessage}</span>,
                  },
                ]}
              />
            )}
          </div>

          <div className="card cluster cluster--between" style={{ padding: "16px 22px" }}>
            <div className="cluster" style={{ gap: 10 }}>
              <StatusPill tone={pctTone(summary.success_rate)} label={fillText(t.aiQualityMetrics.success, { 1: summary.success_rate.toFixed(1) })} />
              <StatusPill tone={summary.failure_count ? "danger" : "neutral"} label={fillText(t.aiQualityMetrics.failed, { 1: summary.failure_count })} />
            </div>
            <span className="table-sub">
              {fillText(t.aiQualityMetrics.failureSummary, { failed: summary.failure_count, total: summary.total_events })}
            </span>
          </div>
        </>
      ) : null}
    </div>
  );
};
