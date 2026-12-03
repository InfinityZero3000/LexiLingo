import { BulkBar, useRowSelection } from "../components/BulkActions";
import { describeDeletionError, fillText } from "../lib/deletion";
import { useConfirm } from "../components/ConfirmDialog";
import { Dialog } from "../components/Dialog";
import React, { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { useParams, useNavigate } from "react-router-dom";
import { DataTable } from "../components/DataTable";
import { SectionHeader } from "../components/SectionHeader";
import { EmptyState } from "../components/EmptyState";
import {
  listUnitsAdmin,
  listCoursesAdmin,
  createUnit,
  updateUnit,
  deleteUnit,
  type UnitItem,
  type CourseItem,
  courseImageUploader,
} from "../lib/adminApi";
import { ImageUrlField } from "../components/ImageUrlField";
import { ColorField } from "../components/ColorField";
import { formatAdminDate, matchesDateRange } from "../lib/dateFilter";
import { useI18n } from "../lib/i18n";

const UNIT_COLOR_PRESETS = [
  "#1E3A8A", "#0F766E", "#16A34A", "#137FEC", "#FF4D00",
  "#F59E0B", "#7C3AED", "#00897B", "#E91E63", "#EF4444",
];

const uploadUnitIcon = courseImageUploader("unit");

export const UnitsPage = () => {
  const { courseId: paramCourseId } = useParams<{ courseId: string }>();
  const navigate = useNavigate();
  const { t, locale } = useI18n();
  const confirm = useConfirm();
  const [units, setUnits] = useState<UnitItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  // Course filter (standalone mode)
  const [courses, setCourses] = useState<CourseItem[]>([]);
  const [selectedCourseId, setSelectedCourseId] = useState<string>("");
  const isStandalone = !paramCourseId;
  const activeCourseId = paramCourseId || selectedCourseId || undefined;

  // Form
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [formCourseId, setFormCourseId] = useState("");
  const [form, setForm] = useState({
    title: "",
    description: "",
    order_index: 0,
    background_color: "",
    icon_url: "",
  });

  const resetForm = () => {
    setForm({ title: "", description: "", order_index: units.length, background_color: "", icon_url: "" });
    setEditingId(null);
  };

  // Load courses list for filter dropdown
  const loadCourses = async () => {
    try {
      const res = await listCoursesAdmin({ page_size: 100 });
      setCourses(res.data?.courses || []);
    } catch {}
  };

  const loadUnits = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listUnitsAdmin(activeCourseId, search || undefined);
      setUnits(res.data || []);
    } catch (err: any) {
      setError(err?.message || t.units.loadFailed);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    // Courses are needed in both modes: the filter in standalone, the header name when drilled in.
    loadCourses();
  }, []);

  useEffect(() => { void loadUnits(); }, [paramCourseId, selectedCourseId]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    void loadUnits();
  };

  // Build course name lookup
  const courseMap = new Map(courses.map(c => [c.id, c.title]));

  const handleEdit = (unit: UnitItem) => {
    setEditingId(unit.id);
    setForm({
      title: unit.title,
      description: unit.description || "",
      order_index: unit.order_index,
      background_color: unit.background_color || "",
      icon_url: unit.icon_url || "",
    });
    setShowForm(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const targetCourseId = activeCourseId || formCourseId;
    if (!editingId && !targetCourseId) return;
    setSaving(true);
    setError(null);
    try {
      if (editingId) {
        await updateUnit(editingId, form);
      } else {
        await createUnit({ ...form, course_id: targetCourseId, order_index: form.order_index || units.length });
      }
      resetForm();
      setShowForm(false);
      setFormCourseId("");
      await loadUnits();
    } catch (err: any) {
      setError(err?.message || t.common.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  const filteredUnits = units.filter((u) => matchesDateRange(u.created_at, dateFrom, dateTo));
  const hasFilters = Boolean(search || selectedCourseId || dateFrom || dateTo);

  const selection = useRowSelection(filteredUnits, (row) => row.id, (row) => row.title);

  const handleDelete = async (row: UnitItem) => {
    const message = `${fillText(t.deletion.one, { name: row.title })} ${t.deletion.withLessons}`;
    if (!(await confirm({ message, confirmLabel: t.common.delete, danger: true }))) return;
    try {
      await deleteUnit(row.id);
      await loadUnits();
    } catch (err) {
      setError(describeDeletionError(err, t));
    }
  };

  return (
    <div className="stack">
      <SectionHeader
        title={t.units.title}
        description={`${paramCourseId && courseMap.get(paramCourseId) ? `${courseMap.get(paramCourseId)} · ` : ""}${units.length} ${t.units.description}`}
        action={
          <button className="primary-button small" style={{ borderRadius: 999 }} onClick={() => { resetForm(); setShowForm(true); }}>
            {t.units.createUnit}
          </button>
        }
      />

      {error && <div className="form-error">{error}</div>}
      <BulkBar
        selection={selection}
        onDone={loadUnits}
        actions={[
          { label: t.common.delete, consequence: `${t.deletion.withLessons} ${t.deletion.permanent}`, danger: true, run: (row) => deleteUnit(row.id) },
        ]}
      />

      <div className="panel filter-panel">
        <div className="filter-bar">
          <form onSubmit={handleSearch} className="filter-search-form">
            <input
              className="search-input"
              placeholder={t.units.searchPlaceholder}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <button className="icon-button filter-search-button" type="submit" aria-label={t.common.search} title={t.common.search}>
              <Search size={16} aria-hidden="true" />
            </button>
          </form>
          {isStandalone && (
            <select
              className="filter-select"
              value={selectedCourseId}
              onChange={(e) => setSelectedCourseId(e.target.value)}
            >
              <option value="">{t.units.allCourses}</option>
              {courses.map(c => <option key={c.id} value={c.id}>{c.title}</option>)}
            </select>
          )}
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
                setSelectedCourseId("");
                setDateFrom("");
                setDateTo("");
              }}
            >
              {t.common.clearFilters}
            </button>
          )}
        </div>
      </div>

      <div className="panel">
        {loading ? (
          <div className="loading">{t.common.loading}</div>
        ) : filteredUnits.length === 0 ? (
          <EmptyState title={t.units.noUnits} description={t.units.noUnitsDesc} />
        ) : (
          <DataTable
            columns={[
              selection.column,
              {
                header: "#",
                sortValue: (row: UnitItem) => row.order_index,
                render: (row) => <span className="table-meta">{row.order_index}</span>,
                align: "center",
              },
              ...(isStandalone ? [{
                header: t.units.course,
                sortValue: (row: UnitItem) => courseMap.get(row.course_id) || row.course_id,
                render: (row: UnitItem) => (
                  <span className="table-meta" style={{ color: "var(--text)", fontWeight: 500 }}>
                    {courseMap.get(row.course_id) || row.course_id.slice(0, 8)}
                  </span>
                ),
              }] : []),
              {
                header: t.units.unit,
                sortValue: (row: UnitItem) => row.title,
                render: (row: UnitItem) => (
                  <div>
                    <div
                      className="table-title"
                      style={{ cursor: "pointer", color: "var(--accent)" }}
                      onClick={() => navigate(`/admin/courses/${row.course_id}/units/${row.id}/lessons`)}
                    >
                      {row.title}
                    </div>
                    <div className="table-sub">{row.description || "—"}</div>
                  </div>
                ),
              },
              {
                header: t.units.lessonsCount,
                sortValue: (row: UnitItem) => row.total_lessons,
                render: (row: UnitItem) => <span className="table-meta">{row.total_lessons}</span>,
                align: "center",
              },
              {
                header: t.units.colorCol,
                render: (row: UnitItem) =>
                  row.background_color ? (
                    <div
                      style={{
                        width: 24,
                        height: 24,
                        borderRadius: 8,
                        background: row.background_color,
                        border: "1px solid var(--line)",
                        margin: "0 auto",
                      }}
                    />
                  ) : (
                    <span className="table-meta">—</span>
                  ),
                align: "center",
              },
              {
                header: t.common.createdAt,
                sortValue: (row: UnitItem) => row.created_at ?? "",
                render: (row: UnitItem) => (
                  <span className="table-meta col-nowrap">
                    {formatAdminDate(row.created_at, locale)}
                  </span>
                ),
                align: "center",
              },
              {
                header: t.common.actions,
                render: (row: UnitItem) => (
                  <div className="table-actions">
                    <button
                      className="ghost-button small"
                      onClick={() => navigate(`/admin/courses/${row.course_id}/units/${row.id}/lessons`)}
                    >
                      {t.nav.lessons}
                    </button>
                    <button className="ghost-button small" onClick={() => handleEdit(row)}>{t.common.edit}</button>
                    <button className="ghost-button small danger" onClick={() => handleDelete(row)}>{t.common.delete}</button>
                  </div>
                ),
                align: "right",
              },
            ]}
            rows={filteredUnits}
          />
        )}
      </div>

      {/* Create/Edit Modal */}
      {showForm && (
        <Dialog onClose={() => setShowForm(false)} maxWidth={680}>
          <h3>{editingId ? t.units.editUnit : t.units.createNew}</h3>
          <form className="form" onSubmit={handleSave}>
            {isStandalone && !editingId && (
              <label>
                {t.units.courseRequired}
                <select
                  value={formCourseId}
                  onChange={(e) => setFormCourseId(e.target.value)}
                  required
                >
                  <option value="">{t.units.chooseCourseOption}</option>
                  {courses.map(c => <option key={c.id} value={c.id}>{c.title}</option>)}
                </select>
              </label>
            )}
            <label>
              {t.units.unitTitle}
              <input
                list="unit-title-suggestions"
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
                required
              />
              <datalist id="unit-title-suggestions">
                {Array.from(new Set(units.map((u) => u.title))).map((title) => (
                  <option key={title} value={title} />
                ))}
              </datalist>
            </label>
            <label>
              {t.common.description}
              <textarea rows={3} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            <div className="form-row">
              <label>
                {t.units.order}
                <input type="number" min={0} value={form.order_index} onChange={(e) => setForm({ ...form, order_index: Number(e.target.value) })} />
              </label>
            </div>
            <ImageUrlField
              label={t.units.iconUrl}
              value={form.icon_url}
              onChange={(url) => setForm((f) => ({ ...f, icon_url: url }))}
              upload={uploadUnitIcon}
            />
            <label>
              {t.units.bgColorLabel}
              <ColorField
                value={form.background_color}
                onChange={(hex) => setForm({ ...form, background_color: hex })}
                presets={UNIT_COLOR_PRESETS}
                fallback="#1E3A8A"
              />
            </label>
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
