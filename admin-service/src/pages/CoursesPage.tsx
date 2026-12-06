import { BulkBar, useRowSelection } from "../components/BulkActions";
import { describeDeletionError, fillText } from "../lib/deletion";
import { useConfirm } from "../components/ConfirmDialog";
import { Dialog } from "../components/Dialog";
import React, { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BookOpen, Search, Sparkles } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { DataTable } from "../components/DataTable";
import { SectionHeader } from "../components/SectionHeader";
import { EmptyState } from "../components/EmptyState";
import { StatusPill } from "../components/StatusPill";
import { TableSkeleton } from "../components/Skeleton";
import { CoursePublishDialog } from "../components/CoursePublishDialog";
import { ContentAgentModal } from "../components/content-agent/ContentAgentModal";
import {
  ContentAgentDrawer,
  isContentAgentJobActive,
} from "../components/content-agent/ContentAgentDrawer";
import {
  listCoursesAdmin,
  courseImageUploader,
  createCourse,
  updateCourse,
  deleteCourse,
  type CourseItem,
} from "../lib/adminApi";
import { CourseImportModal } from "../components/CourseImportModal";
import { ImageUrlField } from "../components/ImageUrlField";
import { useI18n } from "../lib/i18n";
import { downloadCSV } from "../lib/csvExport";
import { formatAdminDate } from "../lib/dateFilter";
import { usePermissions } from "../lib/usePermissions";
import { listCategories } from "../lib/categoriesApi";
import {
  listContentAgentJobs,
  type ContentAgentJob,
} from "../lib/contentAgentApi";

const LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"];

const levelTone = (level: string): "info" | "success" | "warning" | "danger" => {
  if (level === "B1" || level === "B2") return "success";
  if (level === "C1") return "warning";
  if (level === "C2") return "danger";
  return "info";
};

// Which CEFR skill this course credits on completion. Leaving it unset falls
// back to guessing from tags, which is how listening and speaking content
// ended up scored as vocabulary.
const SKILLS = ["vocabulary", "grammar", "reading", "listening", "speaking", "writing"];
const LANGUAGES = [
  { code: "en", label: "EN · English" },
  { code: "vi", label: "VI · Tiếng Việt" },
  { code: "es", label: "ES · Español" },
  { code: "fr", label: "FR · Français" },
  { code: "ja", label: "JA · 日本語" },
  { code: "ko", label: "KO · 한국어" },
  { code: "zh", label: "ZH · 中文" },
];
const DEFAULT_COURSE_TAGS = [
  "grammar", "vocabulary", "conversation", "speaking",
  "listening", "reading", "writing", "business", "travel", "ielts",
];

const uploadThumbnail = courseImageUploader("thumbnail");

export const CoursesPage = () => {
  const navigate = useNavigate();
  const { t, locale } = useI18n();
  const confirm = useConfirm();
  const { can } = usePermissions();
  const [courses, setCourses] = useState<CourseItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [showContentAgent, setShowContentAgent] = useState(false);
  const [showContentAgentDrawer, setShowContentAgentDrawer] = useState(false);
  const [contentAgentJob, setContentAgentJob] =
    useState<ContentAgentJob | null>(null);
  const [search, setSearch] = useState("");
  const [submittedSearch, setSubmittedSearch] = useState("");
  const [filterLevel, setFilterLevel] = useState("");
  const [filterPublished, setFilterPublished] = useState<string>("");
  const [filterCategory, setFilterCategory] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const categories = useQuery({ queryKey: ["admin-categories"], queryFn: listCategories });

  // Create/Edit form state
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [publishing, setPublishing] = useState<{ id: string; title: string } | null>(null);
  const [form, setForm] = useState({
    title: "",
    description: "",
    language: "en",
    level: "A1",
    skill: "",
    tags: "",
    thumbnail_url: "",
    category_id: "",
    is_published: false,
  });

  const resetForm = () => {
    setForm({ title: "", description: "", language: "en", level: "A1", skill: "", tags: "", thumbnail_url: "", category_id: "", is_published: false });
    setEditingId(null);
  };

  const loadCourses = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listCoursesAdmin({
        page,
        page_size: 20,
        search: submittedSearch || undefined,
        level: filterLevel || undefined,
        is_published: filterPublished === "" ? undefined : filterPublished === "true",
        category_id: filterCategory || undefined,
        ...(dateFrom ? { date_from: dateFrom } : {}),
        ...(dateTo ? { date_to: dateTo } : {}),
      });
      const data = res.data;
      if (data) {
        setCourses(data.courses || []);
        setTotal(data.total || 0);
      }
    } catch (err: any) {
      setError(err?.message || t.courses.loadFailed);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void loadCourses(); }, [page, submittedSearch, filterLevel, filterPublished, filterCategory, dateFrom, dateTo]);

  useEffect(() => {
    let disposed = false;
    void listContentAgentJobs()
      .then(({ jobs }) => {
        if (disposed) return;
        const resumableJob = jobs.find(
          (job) =>
            isContentAgentJobActive(job.status) ||
            job.status === "preview_ready",
        );
        if (resumableJob) {
          setContentAgentJob(resumableJob);
          setShowContentAgentDrawer(true);
        }
      })
      .catch(() => {
        // Course management remains available when the optional agent API is disabled.
      });
    return () => {
      disposed = true;
    };
  }, []);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    setSubmittedSearch(search.trim());
    setPage(1);
  };

  const handleEdit = (course: CourseItem) => {
    setEditingId(course.id);
    setForm({
      title: course.title,
      description: course.description || "",
      language: course.language,
      level: course.level,
      skill: course.skill || "",
      tags: (course.tags || []).join(", "),
      thumbnail_url: course.thumbnail_url || "",
      category_id: course.category_id || "",
      is_published: course.is_published,
    });
    setShowForm(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const payload = {
        ...form,
        // "" is the form's "no label yet" choice; the API accepts a real
        // skill name or null, and null keeps the tag-based fallback.
        skill: form.skill || null,
        // "" is "uncategorised"; null (not undefined) tells the server to clear an existing link.
        category_id: form.category_id || null,
        tags: form.tags.split(",").map((t) => t.trim()).filter(Boolean),
      };
      if (editingId) {
        await updateCourse(editingId, payload);
      } else {
        await createCourse(payload);
      }
      resetForm();
      setShowForm(false);
      await loadCourses();
    } catch (err: any) {
      setError(err?.message || t.common.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  const selection = useRowSelection(courses, (row) => row.id, (row) => row.title);

  const handleUnpublish = async (row: CourseItem) => {
    const message = fillText(t.deletion.unpublishOne, { name: row.title });
    if (!(await confirm({ message, confirmLabel: t.deletion.unpublish }))) return;
    try {
      await updateCourse(row.id, { is_published: false });
      await loadCourses();
    } catch (err: any) {
      setError(err?.message || t.common.saveFailed);
    }
  };

  const handleDelete = async (row: CourseItem) => {
    const message = `${fillText(t.deletion.one, { name: row.title })} ${t.deletion.withUnits}`;
    if (!(await confirm({ message, confirmLabel: t.common.delete, danger: true }))) return;
    try {
      await deleteCourse(row.id);
      await loadCourses();
    } catch (err) {
      setError(describeDeletionError(err, t));
    }
  };

  const handleExport = () => {
    downloadCSV(
      "courses.csv",
      ["title", "description", "language", "level", "tags", "thumbnail_url", "total_lessons", "total_xp", "is_published"],
      courses.map((c) => [
        c.title,
        c.description || "",
        c.language,
        c.level,
        (c.tags || []).join(";"),
        c.thumbnail_url || "",
        c.total_lessons,
        c.total_xp,
        c.is_published,
      ])
    );
  };

  return (
    <div className="stack">
      <SectionHeader
        title={t.courses.title}
        description={`${total} ${t.courses.description}`}
        action={
          <>
            <button
              className="ghost-button small"
              style={{ borderRadius: 999 }}
              onClick={() => setShowImport(true)}
            >
              {t.courses.importData}
            </button>
            <button
              className="ghost-button small"
              style={{ borderRadius: 999 }}
              onClick={handleExport}
              disabled={courses.length === 0}
            >
              {t.courses.exportCsv}
            </button>
            {can("content_agent:read") &&
              contentAgentJob &&
              (isContentAgentJobActive(contentAgentJob.status) ||
                contentAgentJob.status === "preview_ready" ||
                contentAgentJob.status === "failed") && (
                <button
                  className="ghost-button small"
                  style={{ borderRadius: 999 }}
                  onClick={() => setShowContentAgentDrawer(true)}
                >
                  <Sparkles aria-hidden="true" size={15} />
                  {t.contentAgent.jobTitle} ({contentAgentJob.status.replace(/_/g, " ")})
                </button>
              )}
            {can("content_agent:create") && (
              <button
                className="ghost-button small content-agent-launch-button"
                style={{ borderRadius: 999 }}
                onClick={() => setShowContentAgent(true)}
              >
                <Sparkles aria-hidden="true" size={15} />
                {t.contentAgent.generateWithAgent}
              </button>
            )}
            <button
              className="primary-button small"
              style={{ borderRadius: 999 }}
              onClick={() => { resetForm(); setShowForm(true); }}
            >
              {t.courses.createCourse}
            </button>
          </>
        }
      />

      {error && <div className="form-error">{error}</div>}
      <BulkBar
        selection={selection}
        onDone={loadCourses}
        actions={[
          { label: t.deletion.unpublish, consequence: t.deletion.unpublishNote, run: (row) => updateCourse(row.id, { is_published: false }) },
          { label: t.common.delete, consequence: `${t.deletion.withUnits} ${t.deletion.permanent}`, danger: true, run: (row) => deleteCourse(row.id) },
        ]}
      />

      {/* Compact Single-Row Filter Toolbar */}
      <div className="panel filter-panel">
        <div className="filter-bar">
          <form onSubmit={handleSearch} className="filter-search-form">
            <input
              className="search-input"
              placeholder={t.courses.searchPlaceholder}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <button className="icon-button filter-search-button" type="submit" aria-label={t.common.search} title={t.common.search}>
              <Search size={16} aria-hidden="true" />
            </button>
          </form>
          <select className="filter-select" value={filterLevel} onChange={(e) => { setFilterLevel(e.target.value); setPage(1); }}>
            <option value="">{t.courses.allLevels}</option>
            {LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}
          </select>
          <select className="filter-select" value={filterPublished} onChange={(e) => { setFilterPublished(e.target.value); setPage(1); }}>
            <option value="">{t.courses.allStatus}</option>
            <option value="true">{t.common.published}</option>
            <option value="false">{t.common.draft}</option>
          </select>
          <select className="filter-select" aria-label={t.courses.category} value={filterCategory}
            onChange={(e) => { setFilterCategory(e.target.value); setPage(1); }}>
            <option value="">{t.courses.allCategories}</option>
            {(categories.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          <label className="filter-date">
            <span>{t.common.dateFrom}</span>
            <input
              type="date"
              aria-label={t.common.dateFrom}
              value={dateFrom}
              onChange={(e) => { setDateFrom(e.target.value); setPage(1); }}
            />
          </label>
          <label className="filter-date">
            <span>{t.common.dateTo}</span>
            <input
              type="date"
              aria-label={t.common.dateTo}
              value={dateTo}
              onChange={(e) => { setDateTo(e.target.value); setPage(1); }}
            />
          </label>
          {(search || submittedSearch || filterLevel || filterPublished !== "" || filterCategory || dateFrom || dateTo) && (
            <button
              type="button"
              className="ghost-button small"
              style={{ borderRadius: 999 }}
              onClick={() => {
                setSearch("");
                setSubmittedSearch("");
                setFilterLevel("");
                setFilterPublished("");
                setFilterCategory("");
                setDateFrom("");
                setDateTo("");
                setPage(1);
              }}
            >
              {t.logs.clearFilters}
            </button>
          )}
        </div>
      </div>

      {/* Course list */}
      <div className="panel">
        {loading ? (
          <TableSkeleton rows={5} cols={6} />
        ) : courses.length === 0 ? (
          <EmptyState
            title={t.courses.noCourses}
            description={t.courses.noCoursesDesc}
            icon={<BookOpen size={40} aria-hidden="true" />}
            action={
              <button className="primary-button" onClick={() => { resetForm(); setShowForm(true); }}>
                {t.courses.createCourse}
              </button>
            }
          />
        ) : (
          <>
            <DataTable
              columns={[
              selection.column,
                {
                  header: t.courses.course,
                  sortValue: (row) => row.title,
                  render: (row) => (
                    <div style={{ maxWidth: 480 }}>
                      <button type="button" className="link-button link-button--accent table-title"
                        onClick={() => navigate(`/admin/courses/${row.id}/units`)}>
                        {row.title}
                      </button>
                      <div className="table-sub table-sub--clamp" title={row.description || undefined}>
                        {row.description || "—"}
                      </div>
                    </div>
                  ),
                },
                {
                  header: t.courses.level,
                  sortValue: (row) => row.level,
                  render: (row) => <StatusPill tone={levelTone(row.level)} label={row.level} />,
                  align: "center",
                },
                {
                  header: t.courses.category,
                  sortValue: (row) => row.category_name ?? "",
                  render: (row) => (
                    <span className="table-meta col-nowrap">
                      {row.category_name || "—"}
                    </span>
                  ),
                },
                {
                  header: t.courses.lessons,
                  sortValue: (row) => row.total_lessons,
                  render: (row) => <span className="table-meta">{row.total_lessons}</span>,
                  align: "center",
                },
                {
                  header: t.courses.xp,
                  sortValue: (row) => row.total_xp,
                  render: (row) => <span className="table-meta">{row.total_xp}</span>,
                  align: "center",
                },
                {
                  header: t.common.status,
                  sortValue: (row) => (row.is_published ? 1 : 0),
                  render: (row) => (
                    <StatusPill
                      tone={row.is_published ? "success" : "warning"}
                      label={row.is_published ? t.common.published : t.common.draft}
                    />
                  ),
                  align: "center",
                },
                {
                  header: t.common.createdAt,
                  sortValue: (row) => row.created_at ?? "",
                  render: (row) => (
                    <span className="table-meta col-nowrap">
                      {formatAdminDate(row.created_at, locale)}
                    </span>
                  ),
                  align: "center",
                },
                {
                  header: t.common.actions,
                  render: (row) => (
                    <div className="table-actions">
                      <button className="ghost-button small" onClick={() => navigate(`/admin/courses/${row.id}/units`)}>
                        {t.courses.units}
                      </button>
                      <button className="ghost-button small" onClick={() => handleEdit(row)}>{t.common.edit}</button>
                      {row.is_published ? (
                        <button className="ghost-button small" onClick={() => handleUnpublish(row)}>{t.deletion.unpublish}</button>
                      ) : (
                        <button className="ghost-button small" onClick={() => setPublishing({ id: row.id, title: row.title })}>
                          {t.contentEvidence.reviewPublish}
                        </button>
                      )}
                      <button
                        className="ghost-button small danger"
                        disabled={row.is_published}
                        title={row.is_published ? t.deletion.published : undefined}
                        onClick={() => handleDelete(row)}
                      >
                        {t.common.delete}
                      </button>
                    </div>
                  ),
                  align: "right",
                },
              ]}
              rows={courses}
            />
            {/* Pagination */}
            <div className="pagination">
              <button className="ghost-button small" style={{ borderRadius: 999 }} disabled={page <= 1} onClick={() => setPage(page - 1)}>
                {t.courses.prev}
              </button>
              <span className="page-info">
                {t.common.page} {page} {t.common.of} {Math.ceil(total / 20) || 1}
              </span>
              <button className="ghost-button small" style={{ borderRadius: 999 }} disabled={page >= Math.ceil(total / 20)} onClick={() => setPage(page + 1)}>
                {t.courses.next}
              </button>
            </div>
          </>
        )}
      </div>

      {showForm && (
        <Dialog onClose={() => setShowForm(false)} maxWidth={760}>
          <h3>{editingId ? t.courses.editCourse : t.courses.createNew}</h3>
          {!editingId && can("content_agent:create") && (
            <div className="form-agent-callout">
              <div className="form-agent-callout__copy">
                <span className="form-agent-callout__icon" aria-hidden="true">
                  <Sparkles size={17} />
                </span>
                <div className="form-agent-callout__text">
                  <strong>{t.contentAgent.generateWithAgent}</strong>
                  <span>{t.contentAgent.configureDescription}</span>
                </div>
              </div>
              <button
                type="button"
                className="ghost-button small content-agent-launch-button"
                style={{ borderRadius: 999 }}
                onClick={() => {
                  setShowForm(false);
                  setShowContentAgent(true);
                }}
              >
                <Sparkles size={14} aria-hidden="true" />
                {t.contentAgent.generateWithAgent}
              </button>
            </div>
          )}
          <form className="form" onSubmit={handleSave}>
            <label>
              {t.courses.courseTitle}
              <input
                list="course-title-suggestions"
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
                required
              />
              <datalist id="course-title-suggestions">
                {Array.from(new Set(courses.map((c) => c.title))).map((title) => (
                  <option key={title} value={title} />
                ))}
              </datalist>
            </label>
            <label>
              {t.common.description}
              <textarea rows={4} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            <div className="form-row form-row--3">
              <label>
                {t.courses.language}
                <select value={form.language} onChange={(e) => setForm({ ...form, language: e.target.value })}>
                  {LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
                </select>
              </label>
              <label>
                {t.courses.level}
                <select value={form.level} onChange={(e) => setForm({ ...form, level: e.target.value })}>
                  {LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}
                </select>
              </label>
              <label>
                {t.courses.primarySkill}
                <select value={form.skill} onChange={(e) => setForm({ ...form, skill: e.target.value })}>
                  <option value="">{t.courses.unlabeledSkill}</option>
                  {SKILLS.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
            </div>
            <div className="form-row">
              <label>
                {t.courses.category}
                <select
                  value={form.category_id}
                  onChange={(e) => {
                    const categoryId = e.target.value;
                    const cat = (categories.data ?? []).find((c) => c.id === categoryId);
                    const currentTags = form.tags.split(",").map((x) => x.trim()).filter(Boolean);
                    const nextTags = cat && !currentTags.some((x) => x.toLowerCase() === cat.slug.toLowerCase())
                      ? [...currentTags, cat.slug].join(", ")
                      : form.tags;
                    setForm({ ...form, category_id: categoryId, tags: nextTags });
                  }}
                >
                  <option value="">{t.courses.noCategory}</option>
                  {(categories.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}{c.is_active ? "" : ` (${t.categoriesPage.hidden})`}</option>)}
                </select>
              </label>
            </div>
            <ImageUrlField
              label={t.courses.thumbnailUrl}
              value={form.thumbnail_url}
              onChange={(url) => setForm((f) => ({ ...f, thumbnail_url: url }))}
              upload={uploadThumbnail}
            />
            <label>
              {t.courses.tags}
              <input value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} placeholder="grammar, beginner..." />
            </label>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }} role="group" aria-label={t.courses.tagSuggestions}>
              {Array.from(
                new Set([
                  ...DEFAULT_COURSE_TAGS,
                  ...(categories.data ?? []).map((c) => c.slug),
                  ...courses.flatMap((c) => c.tags || []),
                ]),
              )
                .slice(0, 14)
                .map((tag) => {
                  const current = form.tags.split(",").map((x) => x.trim()).filter(Boolean);
                  const selected = current.some((x) => x.toLowerCase() === tag.toLowerCase());
                  return (
                    <button
                      key={tag}
                      type="button"
                      className="ghost-button small"
                      style={{
                        borderRadius: 999,
                        borderColor: selected ? "var(--accent, #FF4D00)" : undefined,
                        color: selected ? "var(--accent, #FF4D00)" : undefined,
                      }}
                      onClick={() => {
                        const next = selected
                          ? current.filter((x) => x.toLowerCase() !== tag.toLowerCase())
                          : [...current, tag];
                        setForm({ ...form, tags: next.join(", ") });
                      }}
                    >
                      {selected ? `✓ ${tag}` : `+ ${tag}`}
                    </button>
                  );
                })}
            </div>
            <div className="form-checkbox-card">
              <p className="form-hint">{t.contentEvidence.publishViaPanel}</p>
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

      {publishing && (
        <CoursePublishDialog
          courseId={publishing.id}
          title={publishing.title}
          onClose={() => setPublishing(null)}
          onPublished={() => { void loadCourses(); }}
        />
      )}

      {showImport && (
        <CourseImportModal
          onClose={() => setShowImport(false)}
          onImported={() => { void loadCourses(); }}
        />
      )}

      {showContentAgent && (
        <ContentAgentModal
          onClose={() => setShowContentAgent(false)}
          onJobCreated={(job) => {
            setContentAgentJob(job);
            setShowContentAgent(false);
            setShowContentAgentDrawer(true);
          }}
        />
      )}

      {showContentAgentDrawer && contentAgentJob && (
        <ContentAgentDrawer
          initialJob={contentAgentJob}
          jobId={contentAgentJob.id}
          onJobChange={setContentAgentJob}
          onApplied={(job) => {
            setContentAgentJob(job);
            void loadCourses();
          }}
          onClose={() => setShowContentAgentDrawer(false)}
          onNewJob={
            can("content_agent:create")
              ? () => {
                  setShowContentAgentDrawer(false);
                  setContentAgentJob(null);
                  setShowContentAgent(true);
                }
              : undefined
          }
        />
      )}
    </div>
  );
};
