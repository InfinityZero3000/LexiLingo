import { BulkBar, useRowSelection } from "../components/BulkActions";
import { describeDeletionError, fillText } from "../lib/deletion";
import { useConfirm } from "../components/ConfirmDialog";
import { Dialog } from "../components/Dialog";
import React, { useEffect, useRef, useState } from "react";
import { BookOpen, Sparkles } from "lucide-react";
import { useParams, useNavigate } from "react-router-dom";
import { DataTable } from "../components/DataTable";
import { SectionHeader } from "../components/SectionHeader";
import { EmptyState } from "../components/EmptyState";
import { StatusPill } from "../components/StatusPill";
import { TableSkeleton } from "../components/Skeleton";
import {
  listLessonsAdmin,
  listCoursesAdmin,
  listUnitsAdmin,
  createLesson,
  updateLesson,
  deleteLesson,
  generateLessonExercises,
  updateLessonContent,
  getLessonDetail,
  type LessonItem,
  type CourseItem,
  type UnitItem,
} from "../lib/adminApi";
import { useI18n } from "../lib/i18n";
import { formatAdminDate, matchesDateRange } from "../lib/dateFilter";
import { runSequential, type SequentialFailure } from "../lib/runSequential";

const LESSON_TYPES = ["lesson", "practice", "review", "test", "vocabulary", "grammar"];

// Which CEFR skill a finished lesson credits. Empty = inherit the course's
// label; only override when this lesson exercises something else (a listening
// lesson inside a grammar course).
const SKILLS = ["vocabulary", "grammar", "reading", "listening", "speaking", "writing"];

const typeColors: Record<string, "info" | "success" | "warning" | "danger"> = {
  lesson: "info",
  practice: "success",
  review: "warning",
  test: "danger",
  vocabulary: "info",
  grammar: "warning",
};

export const LessonsPage = () => {
  const { courseId: paramCourseId, unitId: paramUnitId } = useParams<{ courseId: string; unitId: string }>();
  const navigate = useNavigate();
  const { t, locale } = useI18n();
  const confirm = useConfirm();
  const [lessons, setLessons] = useState<LessonItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  // Course & Unit filter (standalone mode)
  const [courses, setCourses] = useState<CourseItem[]>([]);
  const [units, setUnits] = useState<UnitItem[]>([]);
  const [selectedCourseId, setSelectedCourseId] = useState<string>("");
  const [selectedUnitId, setSelectedUnitId] = useState<string>("");
  const isStandalone = !paramUnitId;
  const activeUnitId = paramUnitId || selectedUnitId || undefined;
  const activeCourseId = paramCourseId || selectedCourseId || undefined;

  // Bulk AI generation
  const [bulk, setBulk] = useState<{ current: number; total: number; title: string } | null>(null);
  const [bulkResult, setBulkResult] = useState<{
    succeeded: number;
    failed: SequentialFailure<LessonItem>[];
    stopped: boolean;
    skipped: number;
  } | null>(null);
  const stopRef = useRef(false);
  const bulkRunningRef = useRef(false);
  useEffect(() => () => { stopRef.current = true; }, []);
  const [stopping, setStopping] = useState(false);
  const emptyLessons = lessons.filter((l) => l.exercise_count === 0);

  // Form
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [formUnitId, setFormUnitId] = useState("");
  const [form, setForm] = useState({
    title: "",
    description: "",
    outcome: "",
    order_index: 0,
    lesson_type: "lesson",
    skill: "",
    xp_reward: 10,
    pass_threshold: 80,
    estimated_minutes: 10,
  });

  const resetForm = () => {
    setForm({
      title: "",
      description: "",
      outcome: "",
      order_index: lessons.length,
      lesson_type: "lesson",
      skill: "",
      xp_reward: 10,
      pass_threshold: 80,
      estimated_minutes: 10,
    });
    setEditingId(null);
  };

  // Load courses for filter
  const loadCourses = async () => {
    try {
      const res = await listCoursesAdmin({ page_size: 100 });
      setCourses(res.data?.courses || []);
    } catch {}
  };

  // Load units for selected course
  const loadUnits = async (cId?: string) => {
    try {
      const res = await listUnitsAdmin(cId);
      setUnits(res.data || []);
    } catch {}
  };

  const loadLessons = async () => {
    setLoading(true);
    setError(null);
    try {
      const params: { unit_id?: string; course_id?: string } = {};
      if (activeUnitId) params.unit_id = activeUnitId;
      else if (activeCourseId) params.course_id = activeCourseId;
      const res = await listLessonsAdmin(params);
      setLessons(res.data || []);
    } catch (err: any) {
      setError(err?.message || t.lessons.loadFailed);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (isStandalone) {
      loadCourses();
      loadUnits();
    } else {
      // Drilled in: load names so the header says which course and unit this is.
      loadCourses();
      loadUnits(paramCourseId);
    }
  }, []);

  // When course filter changes, reload units
  useEffect(() => {
    if (isStandalone && selectedCourseId) {
      loadUnits(selectedCourseId);
      setSelectedUnitId("");
    } else if (isStandalone && !selectedCourseId) {
      loadUnits();
      setSelectedUnitId("");
    }
  }, [selectedCourseId]);

  useEffect(() => { void loadLessons(); }, [paramUnitId, selectedUnitId, selectedCourseId]);

  // Build lookup maps
  const unitMap = new Map(units.map(u => [u.id, u.title]));
  const courseMap = new Map(courses.map(c => [c.id, c.title]));

  // Map unitId → courseId for standalone navigation
  const unitCourseMap = new Map(units.map(u => [u.id, u.course_id]));

  const handleEdit = (lesson: LessonItem) => {
    setEditingId(lesson.id);
    setForm({
      title: lesson.title,
      description: lesson.description || "",
      outcome: lesson.outcome || "",
      order_index: lesson.order_index,
      lesson_type: lesson.lesson_type,
      skill: lesson.skill || "",
      xp_reward: lesson.xp_reward,
      pass_threshold: lesson.pass_threshold,
      estimated_minutes: lesson.estimated_minutes ?? 10,
    });
    setShowForm(true);
  };

  const handleEditExercises = (lesson: LessonItem) => {
    const cId = paramCourseId || unitCourseMap.get(lesson.unit_id) || "";
    const uId = paramUnitId || lesson.unit_id;
    // Use "_" as placeholder courseId when not available; LessonExercisesPage handles it
    navigate(`/admin/courses/${cId || "_"}/units/${uId}/lessons/${lesson.id}/exercises`);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const targetUnitId = activeUnitId || formUnitId;
    if (!editingId && !targetUnitId) return;
    setSaving(true);
    setError(null);
    try {
      // "" is the form's "inherit from the course" choice; the API only
      // accepts a real skill name or null.
      const payload = { ...form, skill: form.skill || null };
      if (editingId) {
        await updateLesson(editingId, payload);
      } else {
        await createLesson({
          ...payload,
          unit_id: targetUnitId,
          order_index: form.order_index || lessons.length,
        });
      }
      resetForm();
      setShowForm(false);
      setFormUnitId("");
      await loadLessons();
    } catch (err: any) {
      setError(err?.message || t.common.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  const needle = search.trim().toLowerCase();
  const filteredLessons = lessons.filter((l) => {
    if (typeFilter && l.lesson_type !== typeFilter) return false;
    if (!matchesDateRange(l.created_at, dateFrom, dateTo)) return false;
    if (!needle) return true;
    return (
      l.title.toLowerCase().includes(needle) ||
      (l.description || "").toLowerCase().includes(needle)
    );
  });
  const hasFilters = Boolean(search || typeFilter || selectedCourseId || selectedUnitId || dateFrom || dateTo);

  const selection = useRowSelection(filteredLessons, (row) => row.id, (row) => row.title);

  const handleDelete = async (row: LessonItem) => {
    const message = fillText(t.deletion.one, { name: row.title });
    if (!(await confirm({ message, confirmLabel: t.common.delete, danger: true }))) return;
    try {
      await deleteLesson(row.id);
      await loadLessons();
    } catch (err) {
      setError(describeDeletionError(err, t));
    }
  };

  const handleBulkGenerate = async () => {
    // Set synchronously: `bulk` state only appears after the confirm resolves.
    if (bulkRunningRef.current || emptyLessons.length === 0) return;
    bulkRunningRef.current = true;
    try {
      await runBulk(emptyLessons);
    } finally {
      bulkRunningRef.current = false;
    }
  };

  const runBulk = async (targets: LessonItem[]) => {
    const ok = await confirm({
      title: t.aiGenerate.bulkConfirmTitle,
      message: t.aiGenerate.bulkConfirm.replace("{count}", String(targets.length)),
      confirmLabel: t.aiGenerate.bulkConfirmLabel,
    });
    if (!ok) return;
    stopRef.current = false;
    setStopping(false);
    setBulkResult(null);
    setBulk({ current: 0, total: targets.length, title: "" });
    let skipped = 0;
    const res = await runSequential(
      targets,
      async (lesson) => {
        // The target list is a page-load snapshot; someone may have filled the lesson since.
        const current = await getLessonDetail(lesson.id);
        if ((current.data?.content?.exercises?.length ?? 0) > 0) {
          skipped += 1;
          return;
        }
        const gen = await generateLessonExercises(lesson.id);
        const exercises = gen.data?.exercises ?? [];
        // An empty draft would "succeed" while leaving the lesson unplayable.
        if (exercises.length === 0) throw new Error(t.aiGenerate.couldNotProduce);
        await updateLessonContent(lesson.id, exercises, lesson.estimated_minutes ?? 10);
      },
      {
        shouldStop: () => stopRef.current,
        onProgress: (i, lesson) => setBulk({ current: i + 1, total: targets.length, title: lesson.title }),
      },
    );
    setBulk(null);
    setBulkResult({
      succeeded: res.succeeded.length - skipped,
      failed: res.failed,
      stopped: res.stopped,
      skipped,
    });
    await loadLessons();
  };

  return (
    <div className="stack">
      <SectionHeader
        title={t.lessons.title}
        description={`${[paramCourseId && courseMap.get(paramCourseId), paramUnitId && unitMap.get(paramUnitId)].filter(Boolean).join(" › ")}${paramUnitId && (courseMap.get(paramCourseId ?? "") || unitMap.get(paramUnitId)) ? " · " : ""}${lessons.length} ${t.lessons.description}`}
        action={
          <>
            {emptyLessons.length > 0 && (
              <button className="ghost-button small content-agent-launch-button" style={{ borderRadius: 999 }} onClick={handleBulkGenerate} disabled={bulk !== null}>
                <Sparkles size={15} aria-hidden="true" />
                {t.aiGenerate.bulkButton.replace("{count}", String(emptyLessons.length))}
              </button>
            )}
            <button className="primary-button small" style={{ borderRadius: 999 }} onClick={() => { resetForm(); setShowForm(true); }}>
              {t.lessons.createLesson}
            </button>
          </>
        }
      />

      {error && <div className="form-error">{error}</div>}
      <BulkBar
        selection={selection}
        onDone={loadLessons}
        actions={[
          { label: t.common.delete, consequence: t.deletion.permanent, danger: true, run: (row) => deleteLesson(row.id) },
        ]}
      />

      <div className="panel filter-panel">
        <div className="filter-bar">
          <input
            className="search-input"
            style={{ maxWidth: 260 }}
            placeholder={t.lessons.searchPlaceholder}
            aria-label={t.lessons.searchPlaceholder}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          {isStandalone && (
            <>
              <select
                className="filter-select"
                value={selectedCourseId}
                onChange={(e) => setSelectedCourseId(e.target.value)}
              >
                <option value="">{t.units.allCourses}</option>
                {courses.map(c => <option key={c.id} value={c.id}>{c.title}</option>)}
              </select>
              <select
                className="filter-select"
                value={selectedUnitId}
                onChange={(e) => setSelectedUnitId(e.target.value)}
              >
                <option value="">{t.lessons.allUnits}</option>
                {units.map(u => <option key={u.id} value={u.id}>{u.title}</option>)}
              </select>
            </>
          )}
          <select
            className="filter-select"
            aria-label={t.lessons.type}
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
          >
            <option value="">{t.shop.allTypes}</option>
            {LESSON_TYPES.map((lt) => (
              <option key={lt} value={lt}>{lt}</option>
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
                setSearch("");
                setTypeFilter("");
                setSelectedCourseId("");
                setSelectedUnitId("");
                setDateFrom("");
                setDateTo("");
              }}
            >
              {t.common.clearFilters}
            </button>
          )}
        </div>
        <div role="status" aria-live="polite">
          {bulk && (
            <div className="form-hint">
              {t.aiGenerate.bulkProgress
                .replace("{current}", String(bulk.current))
                .replace("{total}", String(bulk.total))
                .replace("{title}", bulk.title)}
              {" "}
              <button
                type="button"
                className="ghost-button small"
                disabled={stopping}
                onClick={() => { stopRef.current = true; setStopping(true); }}
              >
                {t.aiGenerate.stop}
              </button>
              {stopping && <div>{t.aiGenerate.stopping}</div>}
            </div>
          )}
          {bulkResult && (
            <div className={bulkResult.failed.length ? "form-hint" : "form-success"}>
              {(bulkResult.stopped ? t.aiGenerate.bulkStopped : t.aiGenerate.bulkDone).replace(
                "{count}",
                String(bulkResult.succeeded),
              )}
              {bulkResult.skipped > 0 && (
                <div>{t.aiGenerate.bulkSkipped.replace("{count}", String(bulkResult.skipped))}</div>
              )}
              {bulkResult.failed.length > 0 && (
                <div className="form-error">
                  {t.aiGenerate.bulkFailedTitle.replace("{count}", String(bulkResult.failed.length))}
                  <ul>
                    {bulkResult.failed.map((f) => (
                      <li key={f.item.id}>
                        {f.item.title}: {f.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="panel">
        {loading ? (
          <TableSkeleton rows={5} cols={isStandalone ? 8 : 7} />
        ) : filteredLessons.length === 0 ? (
          <EmptyState
            title={t.lessons.noLessons}
            description={t.lessons.noLessonsDesc}
            icon={<BookOpen size={40} aria-hidden="true" />}
            action={
              <button className="primary-button" onClick={() => { resetForm(); setShowForm(true); }}>
                {t.lessons.createLesson}
              </button>
            }
          />
        ) : (
          <DataTable
            columns={[
              selection.column,
              {
                header: "#",
                sortValue: (row: LessonItem) => row.order_index,
                render: (row: LessonItem) => <span className="table-meta">{row.order_index}</span>,
                align: "center",
              },
              ...(isStandalone ? [{
                header: t.lessons.unit,
                sortValue: (row: LessonItem) => unitMap.get(row.unit_id) || row.unit_id,
                render: (row: LessonItem) => (
                  <span className="table-meta" style={{ color: "var(--text)", fontWeight: 500 }}>
                    {unitMap.get(row.unit_id) || row.unit_id.slice(0, 8)}
                  </span>
                ),
              }] : []),
              {
                header: t.lessons.lesson,
                sortValue: (row: LessonItem) => row.title,
                render: (row: LessonItem) => (
                  <div>
                    <div className="table-title">{row.title}</div>
                    <div className="table-sub">{row.description || "—"}</div>
                  </div>
                ),
              },
              {
                header: t.lessons.type,
                sortValue: (row: LessonItem) => row.lesson_type,
                render: (row: LessonItem) => (
                  <StatusPill tone={typeColors[row.lesson_type] || "info"} label={row.lesson_type} />
                ),
                align: "center",
              },
              {
                header: "XP",
                sortValue: (row: LessonItem) => row.xp_reward,
                render: (row: LessonItem) => <span className="table-meta">{row.xp_reward}</span>,
                align: "center",
              },
              {
                header: t.lessons.passThresholdCol,
                sortValue: (row: LessonItem) => row.pass_threshold,
                render: (row: LessonItem) => <span className="table-meta">{row.pass_threshold}%</span>,
                align: "center",
              },
              {
                header: t.lessons.exercisesCol,
                sortValue: (row: LessonItem) => row.exercise_count,
                render: (row: LessonItem) =>
                  row.exercise_count > 0 ? (
                    <span className="table-meta">{row.exercise_count}</span>
                  ) : (
                    <span title={t.lessons.noExercisesHint}>
                      <StatusPill tone="warning" label={t.lessons.noExercisesBadge} />
                    </span>
                  ),
                align: "center",
              },
              {
                header: t.common.createdAt,
                sortValue: (row: LessonItem) => row.created_at ?? "",
                render: (row: LessonItem) => (
                  <span className="table-meta col-nowrap">
                    {formatAdminDate(row.created_at, locale)}
                  </span>
                ),
                align: "center",
              },
              {
                header: t.common.actions,
                render: (row: LessonItem) => (
                  <div className="table-actions">
                    <button
                      className="ghost-button small"
                      style={{
                        color: "var(--accent-2)",
                        borderColor: "var(--accent-2)",
                        background: "rgba(255, 77, 0, 0.08)",
                        borderRadius: 999,
                      }}
                      onClick={() => handleEditExercises(row)}
                      title={t.lessons.manageExercisesTitle}
                    >
                      {t.lessons.exercisesCol} ({row.exercise_count})
                    </button>
                    <button className="ghost-button small" onClick={() => handleEdit(row)}>{t.common.edit}</button>
                    <button className="ghost-button small danger" onClick={() => handleDelete(row)}>{t.common.delete}</button>
                  </div>
                ),
                align: "right",
              },
            ]}
            rows={filteredLessons}
          />
        )}
      </div>

      {/* Create/Edit Modal */}
      {showForm && (
        <Dialog onClose={() => setShowForm(false)} maxWidth={740}>
          <h3>{editingId ? t.lessons.editLesson : t.lessons.createNew}</h3>
          <form className="form" onSubmit={handleSave}>
            {isStandalone && !editingId && (
              <label>
                {t.lessons.unitRequired}
                <select
                  value={formUnitId}
                  onChange={(e) => setFormUnitId(e.target.value)}
                  required
                >
                  <option value="">{t.lessons.chooseUnitOption}</option>
                  {units.map(u => <option key={u.id} value={u.id}>{u.title}</option>)}
                </select>
              </label>
            )}
            <label>
              {t.lessons.lessonTitle}
              <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required />
            </label>
            <label>
              {t.common.description}
              <textarea rows={3} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            <label>
              {t.lessons.outcomeLabel}
              <textarea
                rows={3}
                placeholder={t.lessons.outcomePlaceholder}
                value={form.outcome}
                onChange={(e) => setForm({ ...form, outcome: e.target.value })}
              />
            </label>
            <div className="form-row">
              <label>
                {t.lessons.lessonTypeRequired}
                <select value={form.lesson_type} onChange={(e) => setForm({ ...form, lesson_type: e.target.value })}>
                  {LESSON_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                </select>
              </label>
              <label>
                {t.lessons.scoringSkillLabel}
                <select value={form.skill} onChange={(e) => setForm({ ...form, skill: e.target.value })}>
                  <option value="">{t.lessons.inheritFromCourseOption}</option>
                  {SKILLS.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
            </div>
            <div className="form-row form-row--4">
              <label>
                {t.lessons.order}
                <input type="number" min={0} value={form.order_index} onChange={(e) => setForm({ ...form, order_index: Number(e.target.value) })} />
              </label>
              <label>
                {t.lessons.xpReward}
                <input type="number" min={0} value={form.xp_reward} onChange={(e) => setForm({ ...form, xp_reward: Number(e.target.value) })} />
              </label>
              <label>
                {t.lessons.passThresholdLabel}
                <input type="number" min={0} max={100} value={form.pass_threshold} onChange={(e) => setForm({ ...form, pass_threshold: Number(e.target.value) })} />
              </label>
              <label>
                {t.lessons.durationMinutesLabel}
                <input type="number" min={1} max={120} value={form.estimated_minutes} onChange={(e) => setForm({ ...form, estimated_minutes: Number(e.target.value) })} />
              </label>
            </div>
            <div className="table-actions">
              <button className="ghost-button" type="button" onClick={() => setShowForm(false)}>{t.common.cancel}</button>
              <button className="primary-button" type="submit" disabled={saving}>
                {saving ? t.common.saving : editingId ? t.common.update : t.common.create}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </div>
  );
};
