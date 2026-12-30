import { fillText } from "../lib/deletion";
import { useConfirm } from "../components/ConfirmDialog";
import { useI18n } from "../lib/i18n";
import { useLoadedRecord } from "../lib/useLoadedRecord";
import { usePermissions } from "../lib/usePermissions";
import { Dialog } from "../components/Dialog";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle, Pencil, RefreshCw, RotateCcw, Sparkles, XCircle } from "lucide-react";
import { EmptyState } from "../components/EmptyState";
import { SectionHeader } from "../components/SectionHeader";
import { StatCard } from "../components/StatCard";
import { StatusPill } from "../components/StatusPill";
import { GenerationEvidence } from "../components/GenerationEvidence";
import {
  describeManifestSource,
  uniqueLines,
} from "../components/content-agent/ContentAgentDrawer";
import { ContentAgentModal } from "../components/content-agent/ContentAgentModal";
import {
  applyContentAgentJob,
  cancelContentAgentJob,
  getContentAgentPreview,
  listContentQaQueue,
  retryContentAgentJob,
  updateContentAgentRecord,
  type ContentAgentExercise,
  type ContentAgentJob,
  type ContentAgentLessonPreview,
  type ContentAgentPreview,
  type ContentQaQueue,
} from "../lib/contentAgentApi";

const statusTone = (status: string): "success" | "warning" | "info" | "danger" | "neutral" => {
  if (status === "preview_ready") return "warning";
  if (status === "completed") return "success";
  if (status === "failed") return "danger";
  return "info";
};

const summarizePreview = (preview: ContentAgentPreview | null) => {
  if (!preview) {
    return { courses: 0, units: 0, lessons: 0, vocabulary: 0, exercises: 0 };
  }

  return preview.courses.reduce(
    (acc, course) => {
      acc.courses += 1;
      acc.units += course.units.length;
      course.units.forEach((unit) => {
        acc.lessons += unit.lessons.length;
        unit.lessons.forEach((lesson) => {
          acc.vocabulary += lesson.vocabulary.length;
          acc.exercises += lesson.exercises.length;
        });
      });
      return acc;
    },
    { courses: 0, units: 0, lessons: 0, vocabulary: 0, exercises: 0 },
  );
};

const JobList = ({
  title,
  jobs,
  selectedId,
  onSelect,
}: {
  title: string;
  jobs: ContentAgentJob[];
  selectedId?: string;
  onSelect: (job: ContentAgentJob) => void;
}) => {
  const { t } = useI18n();
  return (
    <div className="panel-inner">
      <h3>{title}</h3>
      {!jobs.length ? (
        <EmptyState title={t.contentQa.noJobs} description={t.contentQa.emptyBucket} />
      ) : (
        <div className="stack" style={{ gap: 10 }}>
          {jobs.map((job) => {
            const isSelected = selectedId === job.id;
            return (
              <button
                key={job.id}
                className={isSelected ? "ghost-button active" : "ghost-button"}
                onClick={() => onSelect(job)}
                style={{
                  justifyContent: "space-between",
                  textAlign: "left",
                  width: "100%",
                  borderRadius: 14,
                  padding: "10px 14px",
                  background: isSelected ? "var(--accent-soft, #FFF3EC)" : "var(--panel-soft-2, #F8FAFC)",
                  borderColor: isSelected ? "var(--accent, #FF4D00)" : "var(--line)",
                }}
              >
                <span>
                  <strong>{job.config.title_focus || job.config.levels?.join(", ") || t.contentQa.contentJob}</strong>
                  <span className="table-sub" style={{ display: "block" }}>
                    {job.id.slice(0, 8)} · {new Date(job.updated_at).toLocaleString()}
                  </span>
                </span>
                <StatusPill tone={statusTone(job.status)} label={job.status} />
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};

type EditForm = {
  jobId: string;
  recordId: string;
  question: string;
  correctAnswer: string;
  explanation: string;
  optionsJson: string;
  lessonTitle: string;
  lessonOutcome: string;
};

export const ContentQaQueuePage = () => {
  const confirm = useConfirm();
  const { t } = useI18n();
  const { can } = usePermissions();
  const canCreateJob = can("content_agent:create");
  const [queue, setQueue] = useState<ContentQaQueue | null>(null);
  const [selected, setSelected] = useState<ContentAgentJob | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editForm, setEditForm] = useState<EditForm | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const [savingEdit, setSavingEdit] = useState(false);
  const [showContentAgent, setShowContentAgent] = useState(false);

  const loadedPreview = useLoadedRecord<ContentAgentPreview>(getContentAgentPreview);
  const { open: openPreview, close: closePreview } = loadedPreview;
  // Only the selected job's own preview is shown, and only a shown preview can be applied.
  const preview = selected && loadedPreview.id === selected.id ? loadedPreview.record : null;

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const nextQueue = await listContentQaQueue();
      setQueue(nextQueue);
      setSelected((current) => {
        const jobs = [
          ...nextQueue.reviewable,
          ...nextQueue.failed,
          ...nextQueue.applied,
        ];
        return (
          (current ? jobs.find((job) => job.id === current.id) : null) ??
          nextQueue.reviewable[0] ??
          nextQueue.failed[0] ??
          nextQueue.applied[0] ??
          null
        );
      });
    } catch (err: any) {
      setError(err?.message || t.contentQa.loadFailed);
    } finally {
      setLoading(false);
    }
  }, [t.contentQa.loadFailed]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  useEffect(() => {
    if (selected) void openPreview(selected.id);
    return closePreview;
  }, [selected, openPreview, closePreview]);

  const summary = useMemo(() => summarizePreview(preview), [preview]);
  const validationErrors = uniqueLines(
    selected?.blocking_errors || [],
    preview?.quality.blocking_errors || [],
  );
  const validationWarnings = uniqueLines(
    selected?.warnings || [],
    preview?.quality.warnings || [],
  );
  const createdCourseIds =
    selected?.created_entity_ids.course_ids ??
    selected?.created_entity_ids.courses ??
    [];

  const runAction = async (action: "apply" | "cancel" | "retry") => {
    if (!selected || (action === "apply" && !preview)) return;
    if (action === "cancel") {
      const ok = await confirm({ message: t.deletion.cancelJob, confirmLabel: t.deletion.cancelJobAction, danger: true });
      if (!ok) return;
    }
    setError(null);
    try {
      if (action === "apply") await applyContentAgentJob(selected.id);
      if (action === "cancel") await cancelContentAgentJob(selected.id);
      if (action === "retry") await retryContentAgentJob(selected.id);
      await loadQueue();
    } catch (err: any) {
      setError(err?.message || t.contentQa.actionFailed);
    }
  };

  const openEdit = (exercise: ContentAgentExercise, lesson: ContentAgentLessonPreview) => {
    if (!selected) return;
    setEditError(null);
    setEditForm({
      jobId: selected.id,
      recordId: exercise.id,
      question: exercise.question,
      correctAnswer: exercise.correct_answer,
      explanation: exercise.explanation || "",
      optionsJson: exercise.options ? JSON.stringify(exercise.options, null, 2) : "",
      lessonTitle: lesson.title,
      lessonOutcome: lesson.outcome || "",
    });
  };

  const saveEdit = async () => {
    if (!editForm) return;
    setEditError(null);
    let options: unknown;
    if (editForm.optionsJson.trim()) {
      try {
        options = JSON.parse(editForm.optionsJson);
      } catch {
        setEditError(t.contentQa.invalidOptions);
        return;
      }
    }
    setSavingEdit(true);
    try {
      const updated = await updateContentAgentRecord(editForm.jobId, editForm.recordId, {
        question: editForm.question,
        correct_answer: editForm.correctAnswer,
        explanation: editForm.explanation || undefined,
        options,
        lesson_outcome: editForm.lessonOutcome || undefined,
      });
      loadedPreview.update(editForm.jobId, () => updated);
      setEditForm(null);
      await loadQueue();
    } catch (err: any) {
      setEditError(err?.message || t.contentQa.editFailed);
    } finally {
      setSavingEdit(false);
    }
  };

  return (
    <div className="stack">
      <SectionHeader
        title={t.contentQa.title}
        description={t.contentQa.description}
        action={
          <>
            {canCreateJob && (
              <button
                className="ghost-button small content-agent-launch-button"
                style={{ borderRadius: 999 }}
                onClick={() => setShowContentAgent(true)}
              >
                <Sparkles size={14} aria-hidden="true" /> {t.contentAgent.generateWithAgent}
              </button>
            )}
            <button className="ghost-button small" style={{ borderRadius: 999 }} onClick={loadQueue} disabled={loading}>
              <RefreshCw size={14} /> {t.contentQa.refresh}
            </button>
          </>
        }
      />

      {error && <div className="form-error">{error}</div>}

      <div className="card-grid">
        <StatCard label={t.contentQa.ready} value={String(queue?.reviewable.length || 0)} variant="blue" />
        <StatCard label={t.contentQa.failedValidation} value={String(queue?.failed.length || 0)} accent="berry" />
        <StatCard label={t.contentQa.published} value={String(queue?.applied.length || 0)} accent="teal" />
        <StatCard label={t.contentQa.tracked} value={String(queue?.total || 0)} variant="dark" />
      </div>

      <div className="grid-2">
        <div className="stack">
          <JobList title={t.contentQa.needsApproval} jobs={queue?.reviewable || []} selectedId={selected?.id} onSelect={setSelected} />
          <JobList title={t.contentQa.needsRepair} jobs={queue?.failed || []} selectedId={selected?.id} onSelect={setSelected} />
          <JobList title={t.contentQa.history} jobs={queue?.applied || []} selectedId={selected?.id} onSelect={setSelected} />
        </div>

        <div className="panel">
          {!selected ? (
            <EmptyState
              title={t.contentQa.noSelection}
              description={t.contentQa.noSelectionDescription}
              action={
                canCreateJob ? (
                  <button className="primary-button" onClick={() => setShowContentAgent(true)}>
                    <Sparkles size={15} aria-hidden="true" /> {t.contentAgent.generateWithAgent}
                  </button>
                ) : undefined
              }
            />
          ) : (
            <div className="stack">
              <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center" }}>
                <div>
                  <h3 style={{ margin: 0 }}>{selected.config.title_focus || t.contentQa.preview}</h3>
                  <div className="table-sub">{selected.id}</div>
                </div>
                <StatusPill tone={statusTone(selected.status)} label={selected.status} />
              </div>

              <div className="card-grid">
                <StatCard label={t.contentQa.courses} value={String(summary.courses)} variant="blue" />
                <StatCard label={t.contentQa.lessons} value={String(summary.lessons)} accent="teal" />
                <StatCard label={t.contentQa.vocabulary} value={String(summary.vocabulary)} accent="ink" />
                <StatCard label={t.contentQa.exercises} value={String(summary.exercises)} variant="dark" />
              </div>

              <div className="panel-inner">
                <h3>{t.contentQa.validation}</h3>
                {loadedPreview.status === "loading" && <div className="loading">{t.contentQa.loadingPreview}</div>}
                {loadedPreview.status === "failed" && (
                  <div className="form-error" role="alert">
                    {t.contentQa.previewFailed}{" "}
                    <button type="button" className="ghost-button small" onClick={() => void openPreview(selected.id)}>
                      {t.common.retry}
                    </button>
                  </div>
                )}
                {!preview && !validationErrors.length ? null : !validationErrors.length && !validationWarnings.length ? (
                  <StatusPill tone="success" label={t.contentQa.noIssues} />
                ) : (
                  <div className="stack" style={{ gap: 8 }}>
                    {validationErrors.map((message, index) => (
                      <div key={`error-${index}`} className="form-error">{message}</div>
                    ))}
                    {validationWarnings.map((message, index) => (
                      <div key={`warning-${index}`} className="callout warning">{message}</div>
                    ))}
                  </div>
                )}
              </div>

              <div className="panel-inner">
                <h3>{t.contentQa.lessonsAndExercises}</h3>
                {!preview?.courses?.length ? (
                  <div className="table-sub">{t.contentQa.noLessons}</div>
                ) : (
                  <div className="stack" style={{ gap: 16 }}>
                    {preview.courses.flatMap((course) =>
                      course.units.flatMap((unit) =>
                        unit.lessons.map((lesson) => (
                          <div key={`${course.title}-${unit.title}-${lesson.title}`} className="panel-inner">
                            <strong>{lesson.title}</strong>
                            <div className="table-sub" style={{ marginBottom: 8 }}>
                              {lesson.outcome ? fillText(t.contentQa.outcome, { 1: lesson.outcome }) : t.contentQa.noOutcome}
                            </div>
                            <GenerationEvidence lesson={lesson} />
                            <div className="stack" style={{ gap: 6 }}>
                              {lesson.exercises.map((exercise) => (
                                <div
                                  key={exercise.id}
                                  style={{
                                    display: "flex",
                                    justifyContent: "space-between",
                                    alignItems: "flex-start",
                                    gap: 8,
                                    borderTop: "1px solid var(--border-soft)",
                                    paddingTop: 6,
                                  }}
                                >
                                  <div>
                                    <div className="table-sub">
                                      {exercise.ui_type}
                                      {exercise.phase ? ` · ${exercise.phase}` : ""}
                                    </div>
                                    <div>{exercise.question}</div>
                                  </div>
                                  <button
                                    className="ghost-button small"
                                    disabled={selected.status !== "preview_ready"}
                                    onClick={() => openEdit(exercise, lesson)}
                                  >
                                    <Pencil size={14} /> {t.contentQa.edit}
                                  </button>
                                </div>
                              ))}
                            </div>
                          </div>
                        )),
                      ),
                    )}
                  </div>
                )}
              </div>

              <div className="panel-inner">
                <h3>{t.contentQa.policy}</h3>
                {!preview?.source_manifest?.length ? (
                  <div className="table-sub">{t.contentQa.noManifest}</div>
                ) : (
                  <div className="stack" style={{ gap: 8 }}>
                    {preview.source_manifest.map((source, index) => (
                      <div key={`${source.source_name}-${index}`} className="table-sub">
                        <strong>{source.source_name}</strong> · {describeManifestSource(source, t.contentAgent.snapshotVersion) || t.common.unknown} · {fillText(t.contentQa.records, { n: source.record_count || 0 })}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="panel-inner">
                <h3>{t.contentQa.history}</h3>
                <div className="table-sub">{t.contentQa.createdCourses} {createdCourseIds.length ? createdCourseIds.join(", ") : t.contentQa.noneYet}</div>
                <div className="table-sub">{t.contentQa.completed} {selected.completed_at ? new Date(selected.completed_at).toLocaleString() : t.contentQa.notCompleted}</div>
              </div>

              <div
                style={{
                  display: "flex",
                  gap: 10,
                  flexWrap: "wrap",
                  padding: 12,
                  borderRadius: 16,
                  background: "var(--panel-soft-2, #F8FAFC)",
                  border: "1px solid var(--line)",
                }}
              >
                <button
                  className="primary-button"
                  style={{ borderRadius: 999, background: "var(--accent-2)", borderColor: "var(--accent-2)" }}
                  disabled={selected.status !== "preview_ready" || !preview}
                  onClick={() => runAction("apply")}
                >
                  <CheckCircle size={16} /> {t.contentEvidence.applyAsDraft}
                </button>
                <button
                  className="ghost-button danger"
                  style={{ borderRadius: 999 }}
                  disabled={!["preview_ready", "failed"].includes(selected.status)}
                  onClick={() => runAction("cancel")}
                >
                  <XCircle size={16} /> {t.contentQa.reject}
                </button>
                <button
                  className="ghost-button"
                  style={{ borderRadius: 999 }}
                  disabled={selected.status !== "failed"}
                  onClick={() => runAction("retry")}
                >
                  <RotateCcw size={16} /> {t.contentQa.retry}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {editForm && (
        <Dialog onClose={() => setEditForm(null)} maxWidth={720}>
          <h3>{t.contentQa.editExercise}</h3>
          <div className="table-sub" style={{ marginBottom: 12 }}>{t.contentQa.lesson} {editForm.lessonTitle}</div>
          {editError && <div className="form-error">{editError}</div>}
          <div className="form">
            <label>
              {t.contentQa.question}
              <textarea
                rows={3}
                value={editForm.question}
                onChange={(e) => setEditForm({ ...editForm, question: e.target.value })}
              />
            </label>
            <label>
              {t.contentQa.options}
              <textarea
                rows={4}
                className="mono"
                placeholder='["option a", "option b"]'
                value={editForm.optionsJson}
                onChange={(e) => setEditForm({ ...editForm, optionsJson: e.target.value })}
              />
            </label>
            <label>
              {t.contentQa.correctAnswer}
              <input
                value={editForm.correctAnswer}
                onChange={(e) => setEditForm({ ...editForm, correctAnswer: e.target.value })}
              />
            </label>
            <label>
              {t.contentQa.explanation}
              <textarea
                rows={2}
                value={editForm.explanation}
                onChange={(e) => setEditForm({ ...editForm, explanation: e.target.value })}
              />
            </label>
            <label>
              {t.contentQa.lessonOutcome}
              <textarea
                rows={2}
                value={editForm.lessonOutcome}
                onChange={(e) => setEditForm({ ...editForm, lessonOutcome: e.target.value })}
              />
            </label>
            <div className="table-actions">
              <button className="ghost-button" onClick={() => setEditForm(null)} disabled={savingEdit}>
                {t.common.cancel}
              </button>
              <button className="primary-button" onClick={saveEdit} disabled={savingEdit}>
                {savingEdit ? t.common.saving : t.contentQa.save}
              </button>
            </div>
          </div>
        </Dialog>
      )}

      {showContentAgent && (
        <ContentAgentModal
          onClose={() => setShowContentAgent(false)}
          onJobCreated={(job) => {
            setShowContentAgent(false);
            setSelected(job);
            void loadQueue();
          }}
        />
      )}
    </div>
  );
};
