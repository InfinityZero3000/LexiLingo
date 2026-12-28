import { useConfirm } from "../ConfirmDialog";
import { useI18n } from "../../lib/i18n";
import { fillText } from "../../lib/deletion";
import React, { useState } from "react";
import { useJobActions } from "../../lib/useJobActions";
import {
  AlertTriangle,
  Bell,
  Check,
  CheckCircle,
  ChevronDown,
  ChevronUp,
  Clock,
  Radio,
  RotateCcw,
  Sparkles,
  Users,
  X,
  XCircle,
} from "lucide-react";

import {
  applyNotificationCampaignJob,
  cancelNotificationCampaignJob,
  canApplyNotificationCampaignJob,
  getNotificationCampaignJob,
  canCancelNotificationCampaignJob,
  isNotificationCampaignJobActive,
  isNotificationCampaignJobMoving,
  retryNotificationCampaignJob,
  type NotificationCampaignJob,
} from "../../lib/notificationCampaignApi";

type Props = {
  job: NotificationCampaignJob;
  onClose: () => void;
  onJobUpdated: (job: NotificationCampaignJob) => void;
};

export function NotificationCampaignDrawer({ job, onClose, onJobUpdated }: Props) {
  const confirm = useConfirm();
  const { t, locale } = useI18n();
  const nc = t.notificationCampaigns;
  const sendAction = job.job_type === "scheduled_push" ? nc.scheduleAction : nc.sendAction;
  const [previewExpanded, setPreviewExpanded] = useState(true);
  const { runAction, pending, actionError } = useJobActions(
    job.id,
    isNotificationCampaignJobMoving(job.status),
    getNotificationCampaignJob,
    onJobUpdated,
  );

  const sendTime = (at: string) => new Date(at).toLocaleString(locale === "vi" ? "vi-VN" : "en-GB");

  async function handleApply() {
    // `scheduled_at` is set by the confirm itself; before that the planned time is in the config.
    const planned = (job.artifact?.scheduled_for ?? job.config.send_at) as string | undefined;
    const later = job.job_type === "scheduled_push" && planned && new Date(planned) > new Date();
    const text = later ? nc.schedulePushConfirm : job.job_type === "in_app_broadcast" ? nc.sendInAppConfirm : nc.sendPushConfirm;
    const message = fillText(text, {
      time: later ? sendTime(planned) : "",
      audience: String(job.artifact?.audience_size ?? "?"),
      fcm: String(job.artifact?.fcm_eligible ?? "?"),
    });
    if (!(await confirm({ message, confirmLabel: sendAction }))) return;
    await runAction(() => applyNotificationCampaignJob(job.id), nc.applyFailed);
  }
  const handleRetry = () => runAction(() => retryNotificationCampaignJob(job.id), nc.retryFailed);

  async function handleCancel() {
    const ok = await confirm({ message: job.status === "sending" ? nc.cancelSending : t.deletion.cancelJob, confirmLabel: t.deletion.cancelJobAction, danger: true });
    if (ok) await runAction(() => cancelNotificationCampaignJob(job.id), nc.cancelFailed);
  }

  const statusTone: Record<string, string> = {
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

  const content = (job.config as Record<string, Record<string, unknown>>)?.content ?? {};

  return (
    <aside className="notification-drawer" aria-label={nc.detailsLabel} style={{ borderTopLeftRadius: 24, borderBottomLeftRadius: 24 }}>
      <div className="notification-drawer-header">
        <div className="notification-drawer-heading">
          <div
            style={{
              width: 36,
              height: 36,
              borderRadius: 12,
              background: "rgba(255, 77, 0, 0.1)",
              color: "var(--accent, #FF4D00)",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              flexShrink: 0,
            }}
          >
            <Radio size={20} aria-hidden="true" />
          </div>
          <div>
            <div className="notification-drawer-title">
              <span>
                {nc.jobType[job.job_type]}
              </span>
              <Bell size={16} aria-hidden="true" />
            </div>
            <span className="notification-drawer-id">{job.id.slice(0, 8)}…</span>
          </div>
        </div>
        <div className="notification-drawer-header-actions">
          <span
            className={`status-pill ${statusTone[job.status] ?? "neutral"}`}
          >
            {nc.jobStatus[job.status] ?? job.status}
          </span>
          <button
            type="button"
            onClick={onClose}
            className="icon-button"
            aria-label={nc.closeDetails}
            style={{ borderRadius: 9999 }}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>
      </div>

      {isNotificationCampaignJobActive(job.status) && (
        <div className="notification-progress-block">
          <div className="notification-progress-meta">
            <span>{job.progress.stage}</span>
            <span>{job.progress.percent ?? 0}%</span>
          </div>
          <div
            className="notification-progress-track"
            role="progressbar"
            aria-valuenow={job.progress.percent ?? 0}
            aria-valuemin={0}
            aria-valuemax={100}
            style={{ borderRadius: 9999, overflow: "hidden" }}
          >
            <div
              className="notification-progress-fill"
              style={{
                width: `${job.progress.percent ?? 0}%`,
                background: "linear-gradient(90deg, var(--accent, #FF4D00), var(--accent-2, #FF7A00))",
                borderRadius: 9999,
              }}
            />
          </div>
        </div>
      )}

      <div className="notification-drawer-body">
        {(job.status === "segmenting" || job.status === "generating" || job.status === "validating") && (
          <div className="notification-job-loading">
            <Clock size={32} className="is-spinning" aria-hidden="true" />
            <p>{nc.jobStatus[job.status]}…</p>
          </div>
        )}

        {job.job_type === "scheduled_push" && job.status === "preview_ready" && (
          <div className="notification-callout" role="note">
            <p>{nc.scheduleNote}</p>
          </div>
        )}

        {job.status === "scheduled" && (
          <div className="notification-job-loading">
            <Clock size={32} aria-hidden="true" />
            <p>
              {job.scheduled_at && new Date(job.scheduled_at) > new Date()
                ? fillText(nc.scheduledAt, { time: sendTime(job.scheduled_at) })
                : nc.sending}
            </p>
          </div>
        )}

        {job.status === "sending" && <DeliveryStats stats={job.delivery_stats} />}

        {job.blocking_errors.length > 0 && (
          <div className="notification-callout danger">
            <p className="notification-callout-title">
              <XCircle size={15} aria-hidden="true" /> {nc.blockingErrors}
            </p>
            {job.blocking_errors.map((e, i) => (
              <p key={i}>{e}</p>
            ))}
          </div>
        )}

        {job.warnings.length > 0 && (
          <div className="notification-callout warning">
            <p className="notification-callout-title">
              <AlertTriangle size={15} aria-hidden="true" /> {nc.warningsTitle}
            </p>
            {job.warnings.map((w, i) => (
              <p key={i}>{w}</p>
            ))}
          </div>
        )}

        {job.artifact && job.status === "preview_ready" && (
          <div className="notification-preview-section">
            <button
              type="button"
              onClick={() => setPreviewExpanded((v) => !v)}
              className="notification-preview-toggle"
              aria-expanded={previewExpanded}
            >
              <span>{nc.preview}</span>
              {previewExpanded ? (
                <ChevronUp size={16} aria-hidden="true" />
              ) : (
                <ChevronDown size={16} aria-hidden="true" />
              )}
            </button>
            {previewExpanded && (
              <div className="notification-preview-body">
                <PreviewSummary job={job} />
              </div>
            )}
          </div>
        )}

        {job.status === "completed" && (
          <div className="notification-job-complete">
            <CheckCircle size={40} aria-hidden="true" />
            <p>{nc.sentSuccess}</p>
            <DeliveryStats stats={job.delivery_stats} />
          </div>
        )}

        {job.status === "failed" && (
          <div className="notification-callout danger">
            <p className="notification-callout-title">{nc.jobFailed}</p>
            {job.error_message && (
              <p>{job.error_message}</p>
            )}
            <DeliveryStats stats={job.delivery_stats} />
          </div>
        )}

        {actionError && (
          <p className="form-error">{actionError}</p>
        )}
      </div>

      <div className="notification-drawer-footer">
        <div className="notification-drawer-actions">
          {canCancelNotificationCampaignJob(job.status) && (
            <button
              type="button"
              onClick={handleCancel}
              disabled={pending}
              className="ghost-button small danger"
              style={{ borderRadius: 9999 }}
            >
              {nc.cancel}
            </button>
          )}
          {job.status === "failed" && (
            <button
              type="button"
              onClick={handleRetry}
              disabled={pending}
              className="ghost-button small notification-action-button"
              style={{ borderRadius: 9999 }}
            >
              <RotateCcw size={15} aria-hidden="true" /> {nc.retry}
            </button>
          )}
        </div>
        {canApplyNotificationCampaignJob(job) && (
          <button
            type="button"
            onClick={handleApply}
            disabled={pending}
            className="primary-button"
            style={{ borderRadius: 9999 }}
          >
            {pending ? nc.sending : sendAction}
          </button>
        )}
      </div>
    </aside>
  );
}

function PreviewSummary({ job }: { job: NotificationCampaignJob }) {
  const { t, locale } = useI18n();
  const nc = t.notificationCampaigns;
  const art = job.artifact!;
  const contentPreview = art.content_preview as Record<string, unknown> | undefined;
  const aiCopy = art.ai_copy as Record<string, unknown> | undefined;
  const sampleUsers = (art.sample_users as Array<Record<string, unknown>>) ?? [];

  return (
    <div className="notification-preview-summary">
      <div className="notification-stat-grid two-columns">
        <Stat label={nc.audienceSize} value={String(art.audience_size ?? 0)} />
        <Stat
          label={nc.fcmEligible}
          value={String(art.fcm_eligible ?? 0)}
          tone={Number(art.fcm_eligible ?? 0) > 0 ? "success" : "danger"}
        />
      </div>

      {contentPreview && (
        <div className="notification-content-preview">
          {!!aiCopy && (
            <p className="notification-content-label">
              <Sparkles size={15} aria-hidden="true" /> {nc.aiGenerated}
            </p>
          )}
          <p className="notification-content-title">
            {String(contentPreview.title ?? "")}
          </p>
          <p className="notification-content-body">{String(contentPreview.body ?? "")}</p>
        </div>
      )}

      {sampleUsers.length > 0 && (
        <div className="notification-sample-users">
          <p className="notification-sample-heading">
            <Users size={15} aria-hidden="true" /> {fillText(nc.sampleUsers, { n: sampleUsers.length })}
          </p>
          <div className="notification-sample-list">
            {sampleUsers.map((u, i) => (
              <div key={i} className="notification-sample-row">
                <span className="mono">{String(u.username ?? "")}</span>
                <span className="notification-sample-meta">
                  {String(u.cefr_level ?? "")} · {u.has_fcm ? <><Check size={13} aria-hidden="true" /> FCM</> : nc.noFcm}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {!!art.scheduled_for && (
        <p className="notification-scheduled">
          {fillText(nc.scheduledAt, { time: new Date(String(art.scheduled_for)).toLocaleString(locale === "vi" ? "vi-VN" : "en-GB") })}
        </p>
      )}
    </div>
  );
}

function Stat({
  label,
  value,
  tone = "default",
}: {
  label: string;
  value: string;
  tone?: "default" | "success" | "danger" | "muted";
}) {
  return (
    <div className="notification-stat">
      <p>{label}</p>
      <strong className={`notification-stat-value ${tone}`}>{value}</strong>
    </div>
  );
}

function DeliveryStats({ stats }: { stats: Record<string, unknown> }) {
  const nc = useI18n().t.notificationCampaigns;
  if (!Object.keys(stats).length) return null;
  const unknown = Number(stats.unknown ?? 0);
  return (
    <>
    <div className="notification-stat-grid three-columns">
      <Stat label={nc.sent} value={String(stats.sent ?? 0)} tone="success" />
      <Stat label={nc.failed} value={String(stats.failed ?? 0)} tone="danger" />
      <Stat label={nc.skipped} value={String(stats.skipped ?? 0)} tone="muted" />
    </div>
    {unknown > 0 && <p role="note">{fillText(nc.unknownOutcome, { n: unknown })}</p>}
    </>
  );
}
