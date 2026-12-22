import { fillText } from "../lib/deletion";
import { useI18n } from "../lib/i18n";
import React, { useCallback, useEffect, useState } from "react";
import { Award, Eye, Plus, Trophy, Zap } from "lucide-react";

import { RankingAgentDrawer } from "../components/ranking-agent/RankingAgentDrawer";
import { RankingAgentModal } from "../components/ranking-agent/RankingAgentModal";
import { SectionHeader } from "../components/SectionHeader";
import { StatusPill } from "../components/StatusPill";
import {
  isRankingAgentJobActive,
  JOB_TYPE_LABELS,
  listRankingAgentJobs,
  STATUS_LABELS,
  type RankingAgentJob,
  type RankingAgentJobStatus,
} from "../lib/rankingAgentApi";
import { RowAction } from "../components/RowAction";

const JOB_TYPE_ICONS: Record<string, React.ReactNode> = {
  weekly_settlement: <Trophy className="w-4 h-4" />,
  xp_event: <Zap className="w-4 h-4" />,
  achievement_batch: <Award className="w-4 h-4" />,
};

const STATUS_TONE: Record<RankingAgentJobStatus, "success" | "warning" | "danger" | "info" | "neutral"> = {
  queued: "neutral",
  calculating: "info",
  validating: "info",
  applying: "warning",
  preview_ready: "warning",
  completed: "success",
  failed: "danger",
  cancelled: "neutral",
};

function formatDate(iso: string): string {
  return new Date(iso).toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function RankingAgentPage() {
  const { t } = useI18n();
  const [jobs, setJobs] = useState<RankingAgentJob[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [showModal, setShowModal] = useState(false);
  const [activeJob, setActiveJob] = useState<RankingAgentJob | null>(null);

  const loadJobs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listRankingAgentJobs(50, 0);
      setJobs(data);
      // Auto-open drawer if there's an in-progress job
      const inProgress = data.find(
        (j) => isRankingAgentJobActive(j.status) || j.status === "preview_ready"
      );
      if (inProgress) {
        setActiveJob(current => current ?? inProgress);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t.rankingJobs.loadFailed);
    } finally {
      setLoading(false);
    }
  }, [t.rankingJobs.loadFailed]);

  useEffect(() => {
    void loadJobs();
  }, [loadJobs]);

  const handleJobCreated = useCallback((job: RankingAgentJob) => {
    setJobs((prev) => [job, ...prev]);
    setShowModal(false);
    setActiveJob(job);
  }, []);

  const handleJobUpdated = useCallback((updated: RankingAgentJob) => {
    setJobs((prev) => prev.map((j) => (j.id === updated.id ? updated : j)));
    setActiveJob((current) => current?.id === updated.id ? updated : current);
  }, []);

  return (
    <div>
      <SectionHeader
        title={t.rankingJobs.title}
        description={t.rankingJobs.description}
        action={
          <button
            className="primary-button rounded-full"
            style={{ borderRadius: 9999 }}
            onClick={() => setShowModal(true)}
          >
            <Plus className="w-4 h-4 mr-1" />
            {t.rankingJobs.newJob}
          </button>
        }
      />

      {error && (
        <div className="form-error mb-4">{error}</div>
      )}

      {loading && jobs.length === 0 ? (
        <div className="empty-state rounded-3xl">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-orange-600 mx-auto" />
          <p className="mt-2 text-sm text-muted">{t.rankingJobs.loading}</p>
        </div>
      ) : jobs.length === 0 ? (
        <div className="empty-state rounded-3xl">
          <Trophy className="w-10 h-10 text-orange-600 mb-2 mx-auto" />
          <p className="font-medium">{t.rankingJobs.empty}</p>
          <p className="text-sm text-muted">{t.rankingJobs.firstJob}</p>
        </div>
      ) : (
        <div className="panel table-wrap rounded-3xl overflow-hidden" style={{ borderRadius: 20 }}>
          <table>
            <thead>
              <tr>
                <th>{t.rankingJobs.type}</th>
                <th>{t.rankingJobs.status}</th>
                <th>{t.rankingJobs.progress}</th>
                <th>{t.rankingJobs.warning}</th>
                <th>{t.rankingJobs.created}</th>
                <th>{t.rankingJobs.completed}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr
                  key={job.id}
                  className="cursor-pointer hover:bg-orange-50/40 transition-colors"
                  onClick={() => setActiveJob(job)}
                >
                  <td>
                    <span className="flex items-center gap-2">
                      <span
                        className="w-7 h-7 rounded-full inline-flex items-center justify-center shrink-0"
                        style={{ background: "rgba(255, 77, 0, 0.1)", color: "var(--accent, #FF4D00)" }}
                      >
                        {JOB_TYPE_ICONS[job.job_type]}
                      </span>
                      <span className="font-medium">{JOB_TYPE_LABELS[job.job_type] ?? job.job_type}</span>
                    </span>
                  </td>
                  <td>
                    <StatusPill tone={STATUS_TONE[job.status]} label={STATUS_LABELS[job.status]} />
                  </td>
                  <td>
                    <span
                      className="text-xs font-semibold px-2.5 py-0.5 rounded-full inline-block"
                      style={{ background: "var(--panel-soft-2, #f1f5f9)", color: "var(--accent, #FF4D00)" }}
                    >
                      {job.progress.percent}%
                    </span>
                  </td>
                  <td>
                    {job.warnings.length > 0 ? (
                      <span className="text-xs font-medium px-2.5 py-0.5 rounded-full bg-amber-50 text-amber-700 inline-block">
                        {fillText(t.rankingJobs.warnings, { n: job.warnings.length })}
                      </span>
                    ) : job.blocking_errors.length > 0 ? (
                      <span className="text-xs font-medium px-2.5 py-0.5 rounded-full bg-red-50 text-red-600 inline-block">
                        {fillText(t.rankingJobs.errors, { n: job.blocking_errors.length })}
                      </span>
                    ) : (
                      <span className="text-sm text-muted">—</span>
                    )}
                  </td>
                  <td className="text-sm text-muted">{formatDate(job.created_at)}</td>
                  <td className="text-sm text-muted">
                    {job.completed_at ? formatDate(job.completed_at) : "—"}
                  </td>
                  <td>
                    <div className="table-actions">
                    <RowAction
                      label={t.rankingJobs.view}
                      icon={Eye}
                      onClick={(e) => {
                        e.stopPropagation();
                        setActiveJob(job);
                      }}
                    />
                  </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {showModal && (
        <RankingAgentModal
          onClose={() => setShowModal(false)}
          onJobCreated={handleJobCreated}
        />
      )}

      {activeJob && (
        <RankingAgentDrawer
          key={activeJob.id}
          job={activeJob}
          onClose={() => setActiveJob(null)}
          onJobUpdated={handleJobUpdated}
        />
      )}
    </div>
  );
}
