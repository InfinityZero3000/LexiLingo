import { BulkBar, useRowSelection } from "../components/BulkActions";
import { describeDeletionError, fillText } from "../lib/deletion";
import { useConfirm } from "../components/ConfirmDialog";
import { Dialog } from "../components/Dialog";
import React, { useEffect, useState, useRef } from "react";
import { DataTable } from "../components/DataTable";
import { SectionHeader } from "../components/SectionHeader";
import { EmptyState } from "../components/EmptyState";
import { CefrPill } from "../components/CefrPill";
import { Pagination } from "../components/Pagination";
import {
  listVocabulary,
  createVocabulary,
  updateVocabulary,
  deleteVocabulary,
  bulkImportVocabulary,
  type VocabItem,
} from "../lib/adminApi";
import { useI18n } from "../lib/i18n";
import { downloadCSV } from "../lib/csvExport";
import { formatAdminDate } from "../lib/dateFilter";
import { Pencil, Trash2 } from "lucide-react";
import { RowAction } from "../components/RowAction";

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
const PAGE_SIZE = 50;
const SEARCH_DEBOUNCE_MS = 300;

const POS_OPTIONS = ["noun", "verb", "adjective", "adverb", "pronoun", "preposition", "conjunction", "interjection"];
const LEVEL_OPTIONS = ["A1", "A2", "B1", "B2", "C1", "C2"];
const LOCALES = ["vi", "es", "fr", "ja", "ko", "zh"];

export const VocabularyPage = () => {
  const { t, locale } = useI18n();
  const vp = t.vocabularyPage;
  const confirm = useConfirm();
  const [items, setItems] = useState<VocabItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [levelFilter, setLevelFilter] = useState<string>("");
  const [posFilter, setPosFilter] = useState<string>("");
  const [dateFrom, setDateFrom] = useState<string>("");
  const [dateTo, setDateTo] = useState<string>("");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const requestRef = useRef(0);

  // Form
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    word: "",
    definition: "",
    translation: "",
    part_of_speech: "noun",
    pronunciation: "",
    difficulty_level: "A1",
  });

  // Bulk import
  const [importResult, setImportResult] = useState<{ created: number; skipped: number; errors: string[] } | null>(null);
  const [importing, setImporting] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const resetForm = () => {
    setForm({ word: "", definition: "", translation: "", part_of_speech: "noun", pronunciation: "", difficulty_level: "A1" });
    setEditingId(null);
  };

  const loadItems = async () => {
    const request = ++requestRef.current;
    setLoading(true);
    setError(null);
    try {
      const res = await listVocabulary({
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
        search: debouncedSearch,
        level: levelFilter,
        ...(posFilter ? { part_of_speech: posFilter } : {}),
        ...(dateFrom ? { date_from: dateFrom } : {}),
        ...(dateTo ? { date_to: dateTo } : {}),
      });
      if (request !== requestRef.current) return;
      setItems(res.data || []);
      setTotal(res.total ?? res.data?.length ?? 0);
      if (page > 1 && !res.data?.length) setPage(page - 1);
    } catch (err: any) {
      if (request !== requestRef.current) return;
      setError(err?.message || t.vocabulary.loadFailed);
    } finally {
      if (request === requestRef.current) setLoading(false);
    }
  };

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(search);
      setPage(1);
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => { void loadItems(); }, [page, debouncedSearch, levelFilter, posFilter, dateFrom, dateTo]);

  const handleEdit = (item: VocabItem) => {
    setEditingId(item.id);
    setForm({
      word: item.word,
      definition: item.definition || "",
      translation: typeof item.translation === "object" ? (item.translation?.vi || "") : String(item.translation || ""),
      part_of_speech: item.part_of_speech || "noun",
      pronunciation: item.pronunciation || "",
      difficulty_level: item.difficulty_level || "A1",
    });
    setShowForm(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      if (editingId) {
        await updateVocabulary(editingId, form);
      } else {
        await createVocabulary(form);
      }
      resetForm();
      setShowForm(false);
      await loadItems();
    } catch (err: any) {
      setError(err?.message || t.common.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (row: VocabItem) => {
    const message = fillText(t.deletion.one, { name: row.word });
    if (!(await confirm({ message, confirmLabel: t.common.delete, danger: true }))) return;
    try {
      await deleteVocabulary(row.id);
      await loadItems();
    } catch (err) {
      setError(describeDeletionError(err, t));
    }
  };

  const handleBulkImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > MAX_UPLOAD_BYTES) {
      setError(vp.fileTooLarge);
      if (fileRef.current) fileRef.current.value = "";
      return;
    }
    setImporting(true);
    setError(null);
    setImportResult(null);
    try {
      const res = await bulkImportVocabulary(file);
      setImportResult(res.data || null);
      await loadItems();
    } catch (err: any) {
      setError(err?.message || vp.importFailed);
    } finally {
      setImporting(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const handleExport = () => {
    // Column names are the ones bulk import reads, so an export can be imported again.
    downloadCSV(
      "vocabulary.csv",
      ["word", "part_of_speech", "difficulty_level", "pronunciation", "definition", "example",
        "translation", ...LOCALES.slice(1), ...LOCALES.map((l) => `definition_${l}`), "created_at"],
      items.map((v) => {
        const tr = typeof v.translation === "object" ? v.translation ?? {} : { vi: v.translation };
        return [
          v.word,
          v.part_of_speech,
          v.difficulty_level,
          v.pronunciation || "",
          v.definition || "",
          tr.examples?.[0] || "",
          ...LOCALES.map((l) => tr[l] || ""),
          ...LOCALES.map((l) => tr.definitions?.[l] || ""),
          v.created_at || "",
        ];
      })
    );
  };

  const hasFilters = Boolean(search || debouncedSearch || levelFilter || posFilter || dateFrom || dateTo);

  const selection = useRowSelection(items, (row) => row.id, (row) => row.word);

  return (
    <div className="stack">
      <SectionHeader
        title={t.vocabulary.title}
        description={`${total} ${t.vocabulary.description}`}
        action={
          <>
            <input type="file" accept=".csv,.pdf" ref={fileRef} onChange={handleBulkImport} hidden />
            <button className="ghost-button small" style={{ borderRadius: 999 }} onClick={() => fileRef.current?.click()} disabled={importing}>
              {importing ? vp.importing : vp.importCsvPdf}
            </button>
            <button className="ghost-button small" style={{ borderRadius: 999 }} onClick={handleExport} disabled={items.length === 0}>
              Export CSV
            </button>
            <button className="primary-button small" style={{ borderRadius: 999 }} onClick={() => { resetForm(); setShowForm(true); }}>
              {t.vocabulary.createWord}
            </button>
          </>
        }
      />

      {error && <div className="form-error">{error}</div>}
      <BulkBar
        selection={selection}
        onDone={loadItems}
        actions={[
          { label: t.common.delete, consequence: t.deletion.permanent, danger: true, run: (row) => deleteVocabulary(row.id) },
        ]}
      />

      {importResult && (
        <div
          className="panel"
          style={{
            padding: "12px 16px",
            background: "rgba(255, 77, 0, 0.08)",
            border: "1px solid rgba(255, 77, 0, 0.25)",
            borderRadius: 14,
          }}
        >
          <strong>{vp.importDone}</strong> {vp.importCounts.replace("{created}", String(importResult.created)).replace("{skipped}", String(importResult.skipped))}
          {importResult.errors.length > 0 && (
            <ul style={{ margin: "4px 0 0", paddingLeft: 20, color: "var(--danger, #DC2626)" }}>
              {importResult.errors.slice(0, 5).map((e, i) => <li key={i}>{e}</li>)}
            </ul>
          )}
        </div>
      )}

      <div className="panel filter-panel">
        <div className="filter-bar">
          <input
            className="search-input"
            style={{ maxWidth: 280 }}
            placeholder={t.vocabulary.searchPlaceholder}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <div
            className="tab-row"
            role="group"
            aria-label="Filter by CEFR level"
            style={{
              display: "inline-flex",
              gap: 4,
              padding: 4,
              borderRadius: 999,
              background: "var(--panel-soft-2, #F8FAFC)",
              border: "1px solid var(--line)",
            }}
          >
            {["", ...LEVEL_OPTIONS].map((lvl) => (
              <button
                key={lvl || "all"}
                type="button"
                className={`tab${levelFilter === lvl ? " active" : ""}`}
                style={{ borderRadius: 999 }}
                aria-pressed={levelFilter === lvl}
                onClick={() => { setLevelFilter(lvl); setPage(1); }}
              >
                {lvl || "All"}
              </button>
            ))}
          </div>
          <select
            className="filter-select"
            aria-label={t.vocabulary.partOfSpeech}
            value={posFilter}
            onChange={(e) => { setPosFilter(e.target.value); setPage(1); }}
          >
            <option value="">{t.vocabulary.allPartOfSpeech}</option>
            {POS_OPTIONS.map((p) => (
              <option key={p} value={p}>{p}</option>
            ))}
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
          {hasFilters && (
            <button
              type="button"
              className="ghost-button small"
              style={{ borderRadius: 999 }}
              onClick={() => {
                setSearch("");
                setDebouncedSearch("");
                setLevelFilter("");
                setPosFilter("");
                setDateFrom("");
                setDateTo("");
                setPage(1);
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
        ) : items.length === 0 ? (
          <EmptyState title={t.vocabulary.noWords} description={t.vocabulary.noWordsDesc} />
        ) : (
          <DataTable
            columns={[
              selection.column,
              {
                header: t.vocabulary.word,
                sortValue: (row) => row.word,
                render: (row) => (
                  <div>
                    <div className="table-title">{row.word}</div>
                    <div className="table-sub">{row.pronunciation || "—"}</div>
                  </div>
                ),
              },
              {
                header: vp.definition,
                sortValue: (row) => row.definition,
                render: (row) => <span>{row.definition || "—"}</span>,
              },
              {
                header: vp.translation,
                render: (row) => {
                  if (!row.translation) return "—";
                  if (typeof row.translation === "string") return row.translation;
                  return row.translation.vi || "—";
                },
              },
              {
                header: t.vocabulary.partOfSpeech,
                sortValue: (row) => row.part_of_speech,
                render: (row) => <span className="table-meta">{row.part_of_speech || "—"}</span>,
                align: "center",
              },
              {
                header: "Level",
                sortValue: (row) => row.difficulty_level,
                render: (row) => (
                  <CefrPill level={row.difficulty_level || "A1"} />
                ),
                align: "center",
              },
              {
                header: t.common.addedAt,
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
                    <RowAction label={t.common.edit} icon={Pencil} onClick={() => handleEdit(row)} />
                    <RowAction label={t.common.delete} icon={Trash2} danger onClick={() => handleDelete(row)} />
                  </div>
                ),
                align: "right",
              },
            ]}
            rows={items}
          />
        )}
      </div>
      <Pagination page={page} pages={Math.max(1, Math.ceil(total / PAGE_SIZE))} total={total} onChange={setPage} />

      {/* Create/Edit Modal */}
      {showForm && (
        <Dialog onClose={() => setShowForm(false)} maxWidth={680}>
          <h3>{editingId ? t.vocabulary.editWord : t.vocabulary.createNew}</h3>
          <form className="form" onSubmit={handleSave}>
            <label>
              {t.vocabulary.word} *
              <input value={form.word} onChange={(e) => setForm({ ...form, word: e.target.value })} required />
            </label>
            <label>
              {vp.definition} *
              <textarea rows={3} value={form.definition} onChange={(e) => setForm({ ...form, definition: e.target.value })} required />
            </label>
            <div className="form-row">
              <label>
                {vp.translationVi}
                <input value={form.translation} onChange={(e) => setForm({ ...form, translation: e.target.value })} />
              </label>
              <label>
                {t.vocabulary.pronunciation}
                <input value={form.pronunciation} onChange={(e) => setForm({ ...form, pronunciation: e.target.value })} placeholder="/prəˌnʌnsiˈeɪʃn/" />
              </label>
            </div>
            <div className="form-row">
              <label>
                {t.vocabulary.partOfSpeech}
                <select value={form.part_of_speech} onChange={(e) => setForm({ ...form, part_of_speech: e.target.value })}>
                  {POS_OPTIONS.map((p) => <option key={p} value={p}>{p}</option>)}
                </select>
              </label>
              <label>
                {t.vocabulary.level}
                <select value={form.difficulty_level} onChange={(e) => setForm({ ...form, difficulty_level: e.target.value })}>
                  {LEVEL_OPTIONS.map((l) => <option key={l} value={l}>{l}</option>)}
                </select>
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
