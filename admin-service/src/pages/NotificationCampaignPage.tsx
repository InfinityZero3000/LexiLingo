import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Bell, Calendar, Eye, Loader2, MessageSquare, Plus, Radio } from "lucide-react";

import { NotificationCampaignDrawer } from "../components/notification-campaign/NotificationCampaignDrawer";
import { NotificationCampaignModal } from "../components/notification-campaign/NotificationCampaignModal";
import { EmptyState } from "../components/EmptyState";
import { SectionHeader } from "../components/SectionHeader";
import { StatusPill } from "../components/StatusPill";
import { matchesDateRange } from "../lib/dateFilter";
import { useI18n } from "../lib/i18n";
import { fillText } from "../lib/deletion";
import {
  listNotificationCampaignJobs,
  needsAttention,
  type NotificationCampaignJob,
  type NotificationCampaignJobStatus,
} from "../lib/notificationCampaignApi";
import { RowAction } from "../components/RowAction";

const JOB_TYPE_ICONS: Record<string, React.ReactNode> = {
  targeted_push: <Bell size={16} aria-hidden="true" />,
  in_app_broadcast: <MessageSquare size={16} aria-hidden="true" />,
  scheduled_push: <Calendar size={16} aria-hidden="true" />,
};

const STATUS_TONE: Record<
  NotificationCampaignJobStatus,
  "success" | "warning" | "danger" | "info" | "neutral"
> = {
  queued: "neutral",
  segmenting: "info",
  generating: "info",
  validating: "info",
  sending: "warning",
  preview_ready: "warning",
  scheduled: "info",
  completed: "success",
  failed: "danger",
  cancelled: "neutral",
};

function formatDate(iso: string, locale: string): string {
  return new Date(iso).toLocaleString(locale === "vi" ? "vi-VN" : "en-GB", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function NotificationCampaignPage() {
  const { t, locale } = useI18n();
  const nc = t.notificationCampaigns;
  const [jobs, setJobs] = useState<NotificationCampaignJob[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showModal, setShowModal] = useState(false);
  const [activeJob, setActiveJob] = useState<NotificationCampaignJob | null>(null);
  const [typeFilter, setTypeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const loadJobs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listNotificationCampaignJobs(50, 0);
      setJobs(data);
      // Auto-open the first job that needs attention (active or awaiting apply)
      const inProgress = data.find((j) => needsAttention(j.status));
      if (inProgress) {
        setActiveJob((prev) => prev ?? inProgress);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : nc.loadFailed);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadJobs();
  }, []);

  const handleJobCreated = useCallback((job: NotificationCampaignJob) => {
    setJobs((prev) => [job, ...prev]);
    setShowModal(false);
    setActiveJob(job);
  }, []);

  const handleJobUpdated = useCallback((updated: NotificationCampaignJob) => {
    setJobs((prev) => prev.map((j) => (j.id === updated.id ? updated : j)));
    setActiveJob((current) => current?.id === updated.id ? updated : current);
  }, []);

  const filteredJobs = useMemo(
    () =>
      jobs.filter((job) => {
        if (typeFilter && job.job_type !== typeFilter) return false;
        if (statusFilter && job.status !== statusFilter) return false;
        if (!matchesDateRange(job.created_at, dateFrom, dateTo)) return false;
        return true;
      }),
    [jobs, typeFilter, statusFilter, dateFrom, dateTo],
  );
  const hasFilters = Boolean(typeFilter || statusFilter || dateFrom || dateTo);

  return (
    <div className="stack">
      <SectionHeader
        title={nc.title}
        description={nc.pageDescription}
        action={
          <button
            className="primary-button"
            style={{ borderRadius: 9999 }}
            onClick={() => setShowModal(true)}
          >
            <Plus size={16} aria-hidden="true" />
            {nc.createCampaign}
          </button>
        }
      />

      {error && <div className="form-error" style={{ marginBottom: 16 }}>{error}</div>}

      <div className="panel filter-panel">
        <div className="filter-bar">
          <select
            className="filter-select"
            aria-label={t.shop.type}
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
          >
            <option value="">{t.shop.allTypes}</option>
            {Object.entries(nc.jobType).map(([key, label]) => (
              <option key={key} value={key}>{label}</option>
            ))}
          </select>
          <select
            className="filter-select"
            aria-label={t.common.status}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">{t.courses.allStatus}</option>
            {Object.entries(nc.jobStatus).map(([key, label]) => (
              <option key={key} value={key}>{label}</option>
            ))}
          </select>
          <label className="filter-date">
            <span>{t.common.dateFrom}</span>
            <input
              type="date"
              aria-label={t.common.dateFrom}
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
            />
          </label>
          <label className="filter-date">
            <span>{t.common.dateTo}</span>
            <input
              type="date"
              aria-label={t.common.dateTo}
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
            />
          </label>
          {hasFilters && (
            <button
              type="button"
              className="ghost-button small"
              style={{ borderRadius: 999 }}
              onClick={() => {
                setTypeFilter("");
                setStatusFilter("");
                setDateFrom("");
                setDateTo("");
              }}
            >
              {t.common.clearFilters}
            </button>
          )}
        </div>
      </div>

      {loading && jobs.length === 0 ? (
        <EmptyState icon={<Loader2 className="is-spinning" size={32} />} title={t.common.loading} />
      ) : filteredJobs.length === 0 ? (
        <EmptyState
          icon={<Radio size={36} />}
          title={nc.emptyTitle}
          description={nc.emptyDescription}
        />
      ) : (
        <div className="panel table-wrap" style={{ borderRadius: 20, overflow: "hidden" }}>
          <table>
            <thead>
              <tr>
                <th>{nc.colType}</th>
                <th>{t.common.status}</th>
                <th>{nc.colProgress}</th>
                <th>{nc.colAudience}</th>
                <th>{nc.colSent}</th>
                <th>{nc.colCreated}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {filteredJobs.map((job) => {
                const art = job.artifact as Record<string, unknown> | null;
                const stats = job.delivery_stats as Record<string, unknown>;
                return (
                  <tr
                    key={job.id}
                    style={{ cursor: "pointer" }}
                    onClick={() => setActiveJob(job)}
                  >
                    <td>
                      <span className="inline-actions">
                        <span
                          style={{
                            width: 28,
                            height: 28,
                            borderRadius: 9999,
                            background: "rgba(255, 77, 0, 0.1)",
                            color: "var(--accent, #FF4D00)",
                            display: "inline-flex",
                            alignItems: "center",
                            justifyContent: "center",
                            flexShrink: 0,
                          }}
                        >
                          {JOB_TYPE_ICONS[job.job_type]}
                        </span>
                        <span className="table-title">{nc.jobType[job.job_type]}</span>
                      </span>
                    </td>
                    <td>
                      <StatusPill tone={STATUS_TONE[job.status]} label={nc.jobStatus[job.status]} />
                    </td>
                    <td>
                      <span
                        className="table-meta"
                        style={{
                          background: "var(--panel-soft-2, #f1f5f9)",
                          color: "var(--accent, #FF4D00)",
                          borderRadius: 9999,
                          padding: "3px 10px",
                          fontWeight: 600,
                          display: "inline-block",
                        }}
                      >
                        {job.progress.percent}%
                      </span>
                    </td>
                    <td>
                      <span className="table-meta">
                        {art ? fillText(nc.userCount, { n: String(art.audience_size ?? "?") }) : "—"}
                      </span>
                    </td>
                    <td>
                      {Object.keys(stats).length > 0 ? (
                        <span
                          className="table-title"
                          style={{
                            color: "var(--accent-2, #FF7A00)",
                            background: "rgba(255, 122, 0, 0.12)",
                            borderRadius: 9999,
                            padding: "3px 10px",
                            display: "inline-block",
                            fontSize: 12,
                          }}
                        >
                          {fillText(nc.sentCount, { n: String(stats.sent ?? 0) })}
                        </span>
                      ) : (
                        <span className="table-meta">—</span>
                      )}
                    </td>
                    <td className="table-meta">{formatDate(job.created_at, locale)}</td>
                    <td>
                      <div className="table-actions">
                      <RowAction
                        label={nc.view}
                        icon={Eye}
                        onClick={(e) => {
                          e.stopPropagation();
                          setActiveJob(job);
                        }}
                      />
                    </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {showModal && (
        <NotificationCampaignModal
          onClose={() => setShowModal(false)}
          onJobCreated={handleJobCreated}
        />
      )}

      {activeJob && (
        <NotificationCampaignDrawer
          key={activeJob.id}
          job={activeJob}
          onClose={() => setActiveJob(null)}
          onJobUpdated={handleJobUpdated}
        />
      )}
    </div>
  );
}
