import React, { useEffect, useState } from "react";
import { Dialog } from "./Dialog";
import { StatusPill } from "./StatusPill";
import { useI18n } from "../lib/i18n";
import { fillText } from "../lib/deletion";
import { getPublishReadiness, publishCourse, reviewCourseLessons, type BulkReviewResult } from "../lib/adminApi";
import {
  OVERRIDE_REASON_MIN_CHARS,
  canPublish,
  checksNeedingReason,
  overridesFor,
  type PublishReadiness,
} from "../lib/contentEvidence";

const pct = (value?: number | null) => (value == null ? "-" : `${(value * 100).toFixed(1)}%`);

export const CoursePublishDialog = ({
  courseId,
  title,
  onClose,
  onPublished,
}: {
  courseId: string;
  title: string;
  onClose: () => void;
  onPublished: () => void;
}) => {
  const { t } = useI18n();
  const c = t.contentEvidence;
  const [readiness, setReadiness] = useState<PublishReadiness | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulk, setBulk] = useState<BulkReviewResult | null>(null);

  const load = (isDisposed: () => boolean = () => false) =>
    getPublishReadiness(courseId)
      .then((res) => {
        if (!isDisposed()) setReadiness(res.data ?? null);
      })
      .catch(() => {
        if (!isDisposed()) setLoadError(true);
      });

  useEffect(() => {
    let disposed = false;
    load(() => disposed);
    return () => {
      disposed = true;
    };
  }, [courseId]);

  const approveClean = async () => {
    if (bulkBusy) return;
    setBulkBusy(true);
    setError(null);
    try {
      const res = await reviewCourseLessons(courseId);
      setBulk(res.data ?? null);
      await load();
    } catch (err: any) {
      setError(err?.message || c.bulkFailed);
    } finally {
      setBulkBusy(false);
    }
  };

  const needed = readiness ? checksNeedingReason(readiness) : [];
  const names = c.checkNames as Record<string, string>;

  const publish = async () => {
    if (!readiness || publishing) return;
    setPublishing(true);
    setError(null);
    try {
      await publishCourse(courseId, overridesFor(needed, reasons));
      onPublished();
      onClose();
    } catch (err: any) {
      setError(err?.message || c.publishFailed);
    } finally {
      setPublishing(false);
    }
  };

  const fit = readiness?.level_fit;

  return (
    <Dialog onClose={onClose} maxWidth={720}>
      <div className="stack">
        <h2>{c.publishTitle}: {title}</h2>
        <p className="form-hint">{c.publishIntro}</p>

        {loadError && <p className="form-error" role="alert">{c.loadFailed}</p>}
        {!readiness && !loadError && <p>{c.loading}</p>}

        {readiness && (
          <>
            <ul className="stack" style={{ listStyle: "none", padding: 0, margin: 0, gap: 6 }}>
              {readiness.checks.map((check) => (
                <li key={check.id} style={{ display: "flex", gap: 8, alignItems: "center", justifyContent: "space-between" }}>
                  <span>{names[check.id] ?? check.label}</span>
                  <StatusPill
                    tone={check.passed ? "success" : check.overridable ? "warning" : "danger"}
                    label={
                      check.passed
                        ? c.passed
                        : `${check.overridable ? c.overridable : c.failed} (${check.issue_count})`
                    }
                  />
                </li>
              ))}
            </ul>

            {readiness.checks.some((check) => check.id === "review" && !check.passed) && (
              <section className="stack">
                <h3>{c.bulkTitle}</h3>
                <p className="form-hint">{c.bulkHint}</p>
                <div className="table-actions">
                  <button className="ghost-button" type="button" disabled={bulkBusy} onClick={approveClean}>
                    {bulkBusy ? c.bulkRunning : c.bulkApprove}
                  </button>
                </div>
                {bulk && (
                  <>
                    <p className="form-hint" role="status">
                      {fillText(c.bulkDone, { approved: bulk.approved.length, skipped: bulk.skipped.length })}
                    </p>
                    {bulk.skipped.length > 0 && (
                      <ul>
                        {bulk.skipped.map((item) => (
                          <li key={item.lesson_id}>
                            {item.title}: {(c.bulkReasons as Record<string, string>)[item.reason] ?? c.bulkReasons.refused}
                          </li>
                        ))}
                      </ul>
                    )}
                  </>
                )}
              </section>
            )}

            <section>
              <h3>{c.blockers}</h3>
              {readiness.blockers.length === 0 ? (
                <p className="form-hint">{c.noBlockers}</p>
              ) : (
                <ul>
                  {readiness.blockers.map((item, index) => (
                    <li key={`${item.check}-${index}`}>{item.message}</li>
                  ))}
                </ul>
              )}
            </section>

            {fit && (
              <section>
                <h3>{c.levelFit}</h3>
                <p className="form-hint">
                  {fillText(c.levelFitNumbers, {
                    declared: fit.declared ?? "-",
                    verdict: fit.verdict ?? "-",
                    listed: fit.listed ?? 0,
                    unlisted: fit.unlisted ?? 0,
                    above: pct(fit.above_share),
                    near: pct(fit.near_or_above_share),
                  })}
                </p>
              </section>
            )}

            {needed.length > 0 && (
              <section className="stack">
                <h3>{c.waivable}</h3>
                {readiness.overridable.map((item, index) => (
                  <p key={`${item.check}-${index}`} className="form-hint">{item.message}</p>
                ))}
                {needed.map((check) => {
                  const value = reasons[check] ?? "";
                  return (
                    <label key={check}>
                      {fillText(c.reasonLabel, { check: names[check] ?? check })}
                      <textarea
                        value={value}
                        rows={2}
                        onChange={(e) => setReasons({ ...reasons, [check]: e.target.value })}
                      />
                      <span className="form-hint">
                        {fillText(c.reasonHint, { count: OVERRIDE_REASON_MIN_CHARS })} ({value.trim().length}/{OVERRIDE_REASON_MIN_CHARS})
                      </span>
                    </label>
                  );
                })}
              </section>
            )}

            <section>
              <h3>{c.history}</h3>
              {readiness.publish_history.length === 0 ? (
                <p className="form-hint">{c.historyEmpty}</p>
              ) : (
                <ul>
                  {readiness.publish_history.map((record) => (
                    <li key={record.id}>
                      {new Date(record.published_at).toLocaleString()}
                      {record.overrides.length > 0 &&
                        ` - ${fillText(c.historyOverrides, { checks: record.overrides.map((o) => names[o.check] ?? o.check).join(", ") })}`}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </>
        )}

        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="table-actions">
          <button className="ghost-button" type="button" onClick={onClose}>{c.close}</button>
          <button
            className="primary-button"
            type="button"
            disabled={publishing || !canPublish(readiness, reasons)}
            onClick={publish}
          >
            {publishing ? c.publishing : c.publish}
          </button>
        </div>
      </div>
    </Dialog>
  );
};
