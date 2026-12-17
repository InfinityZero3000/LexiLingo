import { BulkBar, useRowSelection } from "../components/BulkActions";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SectionHeader } from "../components/SectionHeader";
import { DataTable, Column } from "../components/DataTable";
import { Dialog } from "../components/Dialog";
import { EmptyState } from "../components/EmptyState";
import { StatusPill } from "../components/StatusPill";
import { TableSkeleton } from "../components/Skeleton";
import { useConfirm } from "../components/ConfirmDialog";
import {
  CategoryInput, CourseCategory, createCategory, hideCategory, listCategories, updateCategory,
} from "../lib/categoriesApi";
import { ColorField } from "../components/ColorField";
import { formatAdminDate, matchesDateRange } from "../lib/dateFilter";
import { useI18n } from "../lib/i18n";
import { RowAction } from "../components/RowAction";
import { Eye, EyeOff, Pencil } from "lucide-react";

const slugify = (text: string) =>
  text
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/đ/gi, "d")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");

const EMPTY: CategoryInput = {
  name: "", slug: "", description: "", icon: "", color: "#FF4D00", order_index: 0, is_active: true,
};

const CATEGORY_COLOR_PRESETS = [
  "#16A34A", "#137FEC", "#FF4D00", "#F59E0B", "#7C3AED",
  "#00897B", "#E91E63", "#EF4444", "#38B2FF", "#1E3A8A",
];

const CATEGORY_ICON_PRESETS: Array<{ value: string; label: string }> = [
  { value: "📚", label: "📚 Book" },
  { value: "🧠", label: "🧠 Vocab" },
  { value: "💬", label: "💬 Chat" },
  { value: "💼", label: "💼 Business" },
  { value: "✈️", label: "✈️ Travel" },
  { value: "🎙️", label: "🎙️ Speaking" },
  { value: "🎧", label: "🎧 Listening" },
  { value: "✍️", label: "✍️ Writing" },
  { value: "⭐", label: "⭐ Exam" },
  { value: "🎓", label: "🎓 Academic" },
];

const STANDARD_CATEGORY_SUGGESTIONS: Array<{
  name: string;
  slug: string;
  icon: string;
  color: string;
  description: string;
}> = [
  { name: "Grammar", slug: "grammar", icon: "📚", color: "#16A34A", description: "Master English grammar rules and structures" },
  { name: "Vocabulary", slug: "vocabulary", icon: "🧠", color: "#137FEC", description: "Build practical English vocabulary for daily use" },
  { name: "Conversation", slug: "conversation", icon: "💬", color: "#F59E0B", description: "Practice practical English for real-world conversations" },
  { name: "Business English", slug: "business-english", icon: "💼", color: "#00897B", description: "Professional English for the workplace" },
  { name: "Travel English", slug: "travel-english", icon: "✈️", color: "#38B2FF", description: "Essential English for travelers" },
  { name: "Pronunciation", slug: "pronunciation", icon: "🎙️", color: "#E91E63", description: "Improve your English pronunciation" },
  { name: "Listening", slug: "listening", icon: "🎧", color: "#7C3AED", description: "Develop active English listening skills" },
  { name: "Writing", slug: "writing", icon: "✍️", color: "#FF4D00", description: "Clear and effective English writing skills" },
  { name: "Test Preparation", slug: "test-preparation", icon: "⭐", color: "#7C3AED", description: "Prepare for IELTS, TOEIC, and TOEFL exams" },
];

const messageOf = (err: unknown, fallback: string) => (err instanceof Error && err.message ? err.message : fallback);

export const CategoriesPage = () => {
  const { t, locale } = useI18n();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<CourseCategory | "new" | null>(null);
  const [form, setForm] = useState<CategoryInput>(EMPTY);
  const [slugTouched, setSlugTouched] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const categories = useQuery({ queryKey: ["admin-categories"], queryFn: listCategories });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["admin-categories"] });

  const save = useMutation({
    mutationFn: (input: CategoryInput) =>
      editing && editing !== "new" ? updateCategory(editing.id, input) : createCategory(input),
    onSuccess: () => {
      setEditing(null);
      setFormError(null);
      refresh();
    },
    onError: (err) => setFormError(messageOf(err, t.common.saveFailed)),
  });
  const hide = useMutation({
    mutationFn: (id: string) => hideCategory(id),
    onMutate: () => setError(null),
    onSuccess: refresh,
    onError: (err) => setError(messageOf(err, t.common.deleteFailed)),
  });
  const show = useMutation({
    mutationFn: (id: string) => updateCategory(id, { is_active: true }),
    onMutate: () => setError(null),
    onSuccess: refresh,
    onError: (err) => setError(messageOf(err, t.common.saveFailed)),
  });

  const open = (category: CourseCategory | "new") => {
    setFormError(null);
    setSlugTouched(category !== "new");
    setForm(
      category === "new"
        ? { ...EMPTY, order_index: (categories.data?.length ?? 0) + 1 }
        : {
            name: category.name, slug: category.slug, description: category.description ?? "",
            icon: category.icon ?? "", color: category.color ?? "#FF4D00",
            order_index: category.order_index, is_active: category.is_active,
          },
    );
    setEditing(category);
  };

  const askHide = async (category: CourseCategory) => {
    const ok = await confirm({
      title: t.categoriesPage.hideTitle,
      message: t.categoriesPage.hideMessage.replace("{name}", category.name),
      confirmLabel: t.categoriesPage.hide,
      danger: true,
    });
    if (ok) hide.mutate(category.id);
  };

  const allRows = [...(categories.data ?? [])].sort((a, b) => a.order_index - b.order_index);
  const needle = search.trim().toLowerCase();
  const rows = allRows.filter((c) => {
    if (statusFilter === "active" && !c.is_active) return false;
    if (statusFilter === "hidden" && c.is_active) return false;
    if (!matchesDateRange(c.created_at, dateFrom, dateTo)) return false;
    if (!needle) return true;
    return (
      c.name.toLowerCase().includes(needle) ||
      c.slug.toLowerCase().includes(needle) ||
      (c.description || "").toLowerCase().includes(needle)
    );
  });
  const hasFilters = Boolean(search || statusFilter || dateFrom || dateTo);

  const selection = useRowSelection(rows, (row) => row.id, (row) => row.name);

  const columns: Column<CourseCategory>[] = [
    selection.column,
    { header: t.categoriesPage.order, align: "center", sortValue: (c) => c.order_index, render: (c) => c.order_index },
    {
      header: t.categoriesPage.category,
      sortValue: (c) => c.name,
      render: (c) => (
        <div className="cluster">
          {c.color && <span aria-hidden="true" className="color-dot" style={{ background: c.color }} />}
          <div>
            <div className="table-title">{c.icon ? `${c.icon} ` : ""}{c.name}</div>
            <div className="table-sub mono">{c.slug}</div>
          </div>
        </div>
      ),
    },
    { header: t.categoriesPage.courses, align: "center", sortValue: (c) => c.course_count, render: (c) => c.course_count },
    {
      header: t.common.status,
      align: "center",
      sortValue: (c) => (c.is_active ? 1 : 0),
      render: (c) => <StatusPill tone={c.is_active ? "success" : "neutral"} label={c.is_active ? t.categoriesPage.visible : t.categoriesPage.hidden} />,
    },
    {
      header: t.common.createdAt,
      align: "center",
      sortValue: (c) => c.created_at ?? "",
      render: (c) => <span className="table-meta col-nowrap">{formatAdminDate(c.created_at, locale)}</span>,
    },
    {
      header: t.common.actions,
      align: "right",
      render: (c) => (
        <div className="table-actions">
          <RowAction label={t.common.edit} icon={Pencil} onClick={() => open(c)} />
          {c.is_active ? (
            <RowAction label={t.categoriesPage.hide} icon={EyeOff} danger onClick={() => askHide(c)} disabled={hide.isPending} />
          ) : (
            <RowAction label={t.categoriesPage.show} icon={Eye} onClick={() => show.mutate(c.id)} disabled={show.isPending} />
          )}
        </div>
      ),
    },
  ];

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    save.mutate({
      ...form,
      name: form.name.trim(),
      slug: form.slug.trim(),
      description: form.description?.trim() || null,
      icon: form.icon?.trim() || null,
    });
  };

  return (
    <div className="stack">
      <SectionHeader
        title={t.categoriesPage.title}
        description={t.categoriesPage.description}
        action={<button className="primary-button" onClick={() => open("new")}>{t.categoriesPage.create}</button>}
      />

      {(error || categories.error) && (
        <div className="form-error" role="alert">{error ?? messageOf(categories.error, t.categoriesPage.loadFailed)}</div>
      )}

      <div className="panel filter-panel">
        <div className="filter-bar">
          <input
            className="search-input"
            style={{ maxWidth: 280 }}
            placeholder={t.categoriesPage.searchPlaceholder}
            aria-label={t.categoriesPage.searchPlaceholder}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className="filter-select"
            aria-label={t.common.status}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">{t.categoriesPage.allStatus}</option>
            <option value="active">{t.categoriesPage.visible}</option>
            <option value="hidden">{t.categoriesPage.hidden}</option>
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

      <div className="panel">
        {categories.isLoading ? (
          <TableSkeleton rows={5} cols={5} />
        ) : rows.length === 0 ? (
          <EmptyState
            title={t.categoriesPage.emptyTitle}
            description={t.categoriesPage.emptyDescription}
            action={<button className="primary-button" onClick={() => open("new")}>{t.categoriesPage.create}</button>}
          />
        ) : (
          <>
            <BulkBar
              selection={selection}
              onDone={refresh}
              actions={[
                { label: t.categoriesPage.hide, consequence: t.deletion.hideNote, run: (row) => hideCategory(row.id) },
              ]}
            />
            <DataTable columns={columns} rows={rows} rowKey={(c) => c.id} />
          </>
        )}
      </div>

      {editing && (
        <Dialog onClose={() => setEditing(null)} maxWidth={680}>
          <h3>{editing === "new" ? t.categoriesPage.create : t.categoriesPage.edit}</h3>
          <form className="form" onSubmit={submit}>
            <label>
              {t.categoriesPage.name}
              <input
                list="category-name-suggestions"
                value={form.name}
                maxLength={100}
                required
                onChange={(e) => {
                  const name = e.target.value;
                  const tpl = STANDARD_CATEGORY_SUGGESTIONS.find(
                    (s) => s.name.toLowerCase() === name.trim().toLowerCase(),
                  );
                  setForm((f) => ({
                    ...f,
                    name,
                    slug: slugTouched ? f.slug : (tpl?.slug ?? slugify(name)),
                    icon: f.icon || tpl?.icon || "",
                    color: (f.color && f.color !== "#FF4D00") ? f.color : (tpl?.color ?? f.color ?? "#FF4D00"),
                    description: f.description || tpl?.description || "",
                  }));
                }}
              />
              <datalist id="category-name-suggestions">
                {Array.from(
                  new Set([
                    ...rows.map((r) => r.name),
                    ...STANDARD_CATEGORY_SUGGESTIONS.map((s) => s.name),
                  ]),
                ).map((item) => (
                  <option key={item} value={item} />
                ))}
              </datalist>
            </label>
            <label>
              {t.categoriesPage.slug}
              <div style={{ display: "flex", gap: 8 }}>
                <input
                  style={{ flex: 1 }}
                  value={form.slug}
                  maxLength={100}
                  required
                  pattern="[a-z0-9]+(-[a-z0-9]+)*"
                  onChange={(e) => { setSlugTouched(true); setForm({ ...form, slug: e.target.value }); }}
                />
                <button
                  type="button"
                  className="ghost-button small"
                  title={t.categoriesPage.autoSlugTitle}
                  onClick={() => {
                    setSlugTouched(false);
                    setForm((f) => ({ ...f, slug: slugify(f.name) }));
                  }}
                >
                  {t.categoriesPage.autoSlug}
                </button>
              </div>
              <span className="form-hint">{t.categoriesPage.slugHint}</span>
            </label>
            <label>
              {t.common.description}
              <textarea rows={2} value={form.description ?? ""} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            <div className="form-row">
              <label>
                {t.categoriesPage.icon}
                <input value={form.icon ?? ""} maxLength={50} onChange={(e) => setForm({ ...form, icon: e.target.value })} />
              </label>
              <label>
                {t.categoriesPage.color}
                <ColorField
                  value={form.color ?? ""}
                  onChange={(hex) => setForm({ ...form, color: hex })}
                  presets={CATEGORY_COLOR_PRESETS}
                  fallback="#FF4D00"
                />
              </label>
              <label>
                {t.categoriesPage.order}
                <input type="number" value={form.order_index} onChange={(e) => setForm({ ...form, order_index: Number(e.target.value) })} />
              </label>
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }} role="group" aria-label={t.categoriesPage.iconPresets}>
              {CATEGORY_ICON_PRESETS.map((preset) => (
                <button
                  key={preset.value}
                  type="button"
                  className="ghost-button small"
                  style={{
                    borderRadius: 999,
                    borderColor: form.icon === preset.value ? "var(--accent, #FF4D00)" : undefined,
                  }}
                  onClick={() => setForm({ ...form, icon: preset.value })}
                >
                  {preset.label}
                </button>
              ))}
            </div>
            <label className="checkbox">
              <input type="checkbox" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
              {t.categoriesPage.visibleToLearners}
            </label>
            {formError && <div className="form-error" role="alert">{formError}</div>}
            <div className="table-actions">
              <button type="button" className="ghost-button" onClick={() => setEditing(null)}>{t.common.cancel}</button>
              <button type="submit" className="primary-button" disabled={save.isPending}>
                {save.isPending ? t.common.saving : editing === "new" ? t.common.create : t.common.update}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </div>
  );
};
