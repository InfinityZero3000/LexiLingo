import { BulkBar, useRowSelection } from "../components/BulkActions";
import { useSubmitLock } from "../lib/useSubmitLock";
import { RangeField } from "../components/RangeField";
import { describeDeletionError, fillText } from "../lib/deletion";
import { useConfirm } from "../components/ConfirmDialog";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { SectionHeader } from "../components/SectionHeader";
import { DataTable } from "../components/DataTable";
import { CefrPill } from "../components/CefrPill";
import { StatusPill } from "../components/StatusPill";
import { TagInput } from "../components/TagInput";
import { ChoiceEditor } from "../components/ChoiceEditor";
import { QuestionPicker } from "../components/QuestionPicker";
import { QuestionReviewQueue } from "../components/QuestionReviewQueue";
import { formatAdminDate, matchesDateRange } from "../lib/dateFilter";
import { useI18n } from "../lib/i18n";
import { isChoiceType, loadChoiceState, loadPlainAnswer, validateChoices } from "../lib/questionForm";
import {
  type GrammarItem,
  type QuestionItem,
  type TestExam,
  bulkImportGrammar,
  bulkImportQuestions,
  bulkImportTestExams,
  createGrammar,
  createQuestion,
  createTestExam,
  deleteGrammar,
  deleteQuestion,
  deleteTestExam,
  listGrammar,
  listQuestions,
  listTestExams,
  updateGrammar,
  updateQuestion,
  updateTestExam
} from "../lib/adminApi";
import { Pencil, Trash2 } from "lucide-react";
import { RowAction } from "../components/RowAction";
import { Pagination } from "../components/Pagination";
import { usePagedList } from "../lib/usePagedList";

type BulkImportResult = { created: number; skipped: number; errors: string[] };

const tabs = [
  { key: "grammar", label: "Grammar" },
  { key: "questions", label: "Question Bank" },
  { key: "tests", label: "Test Exams" }
] as const;

type TabKey = (typeof tabs)[number]["key"];

const emptyGrammarForm = { title: "", level: "A1", topic: "", summary: "", summary_vi: "", content: "", examples: "", tags: [] as string[], is_published: false };
const emptyQuestionForm = {
  prompt: "",
  question_type: "mcq",
  difficulty_level: "A1",
  explanation: "",
  tags: [] as string[]
};
const emptyChoices = () => ["", ""];
const emptyTestForm = {
  title: "",
  description: "",
  level: "A1",
  duration_minutes: 20,
  passing_score: 70,
  question_ids: [] as string[],
  is_published: false
};
const BASE_QUESTION_TYPES = ["mcq", "fill_blank", "true_false"];

export const ContentLabPage = () => {
  const confirm = useConfirm();
  const { t, locale } = useI18n();
  const cl = t.contentLabPage;
  const [tab, setTab] = useState<TabKey>("grammar");
  const [error, setError] = useState<string | null>(null);
  const lock = useSubmitLock();

  const [search, setSearch] = useState("");
  const [levelFilter, setLevelFilter] = useState("");
  const [questionTypeFilter, setQuestionTypeFilter] = useState("");
  const [testStatusFilter, setTestStatusFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const [editingGrammarId, setEditingGrammarId] = useState<string | null>(null);
  const [editingQuestionId, setEditingQuestionId] = useState<string | null>(null);
  const [editingTestId, setEditingTestId] = useState<string | null>(null);

  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<BulkImportResult | null>(null);
  const grammarFileRef = useRef<HTMLInputElement>(null);
  const questionFileRef = useRef<HTMLInputElement>(null);
  const testFileRef = useRef<HTMLInputElement>(null);

  const [grammarForm, setGrammarForm] = useState(emptyGrammarForm);
  const [questionForm, setQuestionForm] = useState(emptyQuestionForm);
  const [choices, setChoices] = useState<string[]>(emptyChoices);
  const [correct, setCorrect] = useState<number | null>(null);
  const [answerText, setAnswerText] = useState("");
  const [answerUnmatched, setAnswerUnmatched] = useState(false);
  const [triedSave, setTriedSave] = useState(false);
  const [testForm, setTestForm] = useState(emptyTestForm);

  const needle = search.trim().toLowerCase();
  const [query, setQuery] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search.trim()), 300);
    return () => clearTimeout(timer);
  }, [search]);

  const onLoadError = (err: unknown) => setError((err as Error)?.message || cl.loadFailed);
  const grammarList = usePagedList<GrammarItem>(listGrammar, "grammar", onLoadError);
  const questionList = usePagedList<QuestionItem>(
    (page) =>
      listQuestions({
        ...page,
        q: query || undefined,
        level: levelFilter || undefined,
        question_type: questionTypeFilter || undefined,
      }),
    JSON.stringify([query, levelFilter, questionTypeFilter]),
    onLoadError,
  );
  const testList = usePagedList<TestExam>(listTestExams, "tests", onLoadError);
  const { rows: grammar } = grammarList;
  const { rows: questions } = questionList;
  const { rows: tests } = testList;
  const loading = grammarList.loading || questionList.loading || testList.loading;
  const activeList = { grammar: grammarList, questions: questionList, tests: testList }[tab];
  // The question list filters level, type and search on the server; everything else is filtered here.
  const pageOnlyFilters =
    tab === "questions" ? Boolean(dateFrom || dateTo) : Boolean(search || levelFilter || dateFrom || dateTo || (tab === "tests" && testStatusFilter));
  const paged = activeList.page > 1 || activeList.hasNext;

  const filteredGrammar = useMemo(
    () =>
      grammar.filter((item) => {
        if (levelFilter && item.level !== levelFilter) return false;
        if (!matchesDateRange(item.created_at, dateFrom, dateTo)) return false;
        if (!needle) return true;
        return (
          item.title.toLowerCase().includes(needle) ||
          (item.topic || "").toLowerCase().includes(needle) ||
          (item.summary || "").toLowerCase().includes(needle)
        );
      }),
    [grammar, levelFilter, dateFrom, dateTo, needle],
  );

  const filteredQuestions = useMemo(
    () =>
      questions.filter((item) => {
        if (levelFilter && item.difficulty_level !== levelFilter) return false;
        if (questionTypeFilter && item.question_type !== questionTypeFilter) return false;
        if (!matchesDateRange(item.created_at, dateFrom, dateTo)) return false;
        if (!needle) return true;
        return (
          (item.prompt || "").toLowerCase().includes(needle) ||
          (item.question_type || "").toLowerCase().includes(needle)
        );
      }),
    [questions, levelFilter, questionTypeFilter, dateFrom, dateTo, needle],
  );

  const filteredTests = useMemo(
    () =>
      tests.filter((item) => {
        if (levelFilter && item.level !== levelFilter) return false;
        if (testStatusFilter === "published" && !item.is_published) return false;
        if (testStatusFilter === "draft" && item.is_published) return false;
        if (!matchesDateRange(item.created_at, dateFrom, dateTo)) return false;
        if (!needle) return true;
        return (
          item.title.toLowerCase().includes(needle) ||
          (item.description || "").toLowerCase().includes(needle)
        );
      }),
    [tests, levelFilter, testStatusFilter, dateFrom, dateTo, needle],
  );

  const hasFilters = Boolean(search || levelFilter || questionTypeFilter || testStatusFilter || dateFrom || dateTo);

  const grammarSelection = useRowSelection(filteredGrammar, (row) => row.id, (row) => row.title);
  const questionSelection = useRowSelection(filteredQuestions, (row) => row.id, (row) => row.prompt);
  const testSelection = useRowSelection(filteredTests, (row) => row.id, (row) => row.title);

  const loadAll = () => {
    setError(null);
    grammarList.reload();
    questionList.reload();
    testList.reload();
  };

  const handleBulkImport = async (
    file: File | undefined,
    importFn: (file: File) => Promise<{ data?: BulkImportResult | null }>,
    fileRef: React.RefObject<HTMLInputElement | null>
  ) => {
    if (!file) return;
    setImporting(true);
    setError(null);
    setImportResult(null);
    try {
      const res = await importFn(file);
      setImportResult(res.data || null);
      loadAll();
    } catch (err: any) {
      setError(err?.message || cl.importFailed);
    } finally {
      setImporting(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const handleEditGrammar = (row: GrammarItem) => {
    setEditingGrammarId(row.id);
    setGrammarForm({
      title: row.title,
      level: row.level,
      topic: row.topic || "",
      summary: row.summary || "",
      summary_vi: row.summary_vi || "",
      content: row.content,
      examples: (row.examples || []).map(String).join("\n"),
      tags: row.tags || [],
      is_published: row.is_published
    });
  };

  const handleCancelGrammar = () => {
    setEditingGrammarId(null);
    setGrammarForm(emptyGrammarForm);
  };

  const handleCreateGrammar = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!lock.begin()) return;
    try {
      const payload = {
        title: grammarForm.title,
        level: grammarForm.level,
        topic: grammarForm.topic || null,
        summary: grammarForm.summary || null,
        summary_vi: grammarForm.summary_vi.trim() || null,
        content: grammarForm.content,
        examples: grammarForm.examples.split("\n").map((line) => line.trim()).filter(Boolean),
        tags: grammarForm.tags,
        is_published: grammarForm.is_published
      };
      if (editingGrammarId) {
        await updateGrammar(editingGrammarId, payload);
      } else {
        await createGrammar(payload);
      }
      handleCancelGrammar();
      loadAll();
    } catch (err: any) {
      setError(err?.message || (editingGrammarId ? cl.grammarUpdateFailed : cl.grammarCreateFailed));
    } finally {
      lock.end();
    }
  };

  const handleEditQuestion = (row: QuestionItem) => {
    setEditingQuestionId(row.id);
    setQuestionForm({
      prompt: row.prompt,
      question_type: row.question_type,
      difficulty_level: row.difficulty_level,
      explanation: row.explanation || "",
      tags: row.tags || []
    });
    setTriedSave(false);
    if (isChoiceType(row.question_type)) {
      const state = loadChoiceState(row.options, row.answer);
      setChoices(state.options.length >= 2 ? state.options : [...state.options, ...emptyChoices()].slice(0, 2));
      setCorrect(state.correct);
      setAnswerUnmatched(state.unmatched);
      setAnswerText("");
    } else {
      setChoices(loadChoiceState(row.options, null).options);
      setCorrect(null);
      setAnswerUnmatched(false);
      setAnswerText(loadPlainAnswer(row.answer));
    }
  };

  const handleCancelQuestion = () => {
    setEditingQuestionId(null);
    setQuestionForm(emptyQuestionForm);
    setChoices(emptyChoices());
    setCorrect(null);
    setAnswerText("");
    setAnswerUnmatched(false);
    setTriedSave(false);
  };

  const choiceType = isChoiceType(questionForm.question_type);
  const choiceProblems = choiceType ? validateChoices(choices, correct) : [];

  const handleCreateQuestion = async (event: React.FormEvent) => {
    event.preventDefault();
    if (choiceProblems.length > 0) {
      setTriedSave(true);
      return;
    }
    if (!lock.begin()) return;
    try {
      const options = choices.map((o) => o.trim()).filter(Boolean);
      const payload = {
        prompt: questionForm.prompt,
        question_type: questionForm.question_type,
        difficulty_level: questionForm.difficulty_level,
        options: choiceType ? options : options.length > 0 ? options : null,
        answer: choiceType ? choices[correct as number].trim() : answerText.trim() || null,
        explanation: questionForm.explanation || null,
        tags: questionForm.tags
      };
      if (editingQuestionId) {
        await updateQuestion(editingQuestionId, payload);
      } else {
        await createQuestion(payload);
      }
      handleCancelQuestion();
      loadAll();
    } catch (err: any) {
      setError(err?.message || (editingQuestionId ? cl.questionUpdateFailed : cl.questionCreateFailed));
    } finally {
      lock.end();
    }
  };

  const handleEditTest = (row: TestExam) => {
    setEditingTestId(row.id);
    setTestForm({
      title: row.title,
      description: row.description || "",
      level: row.level,
      duration_minutes: row.duration_minutes,
      passing_score: row.passing_score,
      question_ids: row.question_ids || [],
      is_published: row.is_published
    });
  };

  const handleCancelTest = () => {
    setEditingTestId(null);
    setTestForm(emptyTestForm);
  };

  const handleCreateTest = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!lock.begin()) return;
    try {
      const payload = {
        title: testForm.title,
        description: testForm.description || null,
        level: testForm.level,
        duration_minutes: Number(testForm.duration_minutes),
        passing_score: Number(testForm.passing_score),
        question_ids: testForm.question_ids,
        is_published: testForm.is_published
      };
      if (editingTestId) {
        await updateTestExam(editingTestId, payload);
      } else {
        await createTestExam(payload);
      }
      handleCancelTest();
      loadAll();
    } catch (err: any) {
      setError(err?.message || (editingTestId ? cl.testUpdateFailed : cl.testCreateFailed));
    } finally {
      lock.end();
    }
  };

  return (
    <div className="panel">
      <SectionHeader title="Content Lab" description="Grammar / Questions / Test-Exam" />
      <div
        className="tab-row"
        role="tablist"
        style={{
          display: "inline-flex",
          gap: 4,
          padding: 4,
          borderRadius: 999,
          background: "var(--panel-soft-2, #F8FAFC)",
          border: "1px solid var(--line)",
          marginBottom: 16,
        }}
      >
        {tabs.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            className={tab === t.key ? "tab active" : "tab"}
            style={{ borderRadius: 999 }}
            onClick={() => setTab(t.key)}
          >
            {t.key === "grammar" ? cl.tabGrammar : t.label}
          </button>
        ))}
      </div>
      <div className="panel filter-panel" style={{ marginBottom: 14 }}>
        <div className="filter-bar">
          <input
            className="search-input"
            style={{ maxWidth: 260 }}
            placeholder={`${t.common.search}...`}
            aria-label={t.common.search}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className="filter-select"
            aria-label={t.courses.level}
            value={levelFilter}
            onChange={(e) => setLevelFilter(e.target.value)}
          >
            <option value="">{t.courses.allLevels}</option>
            {"A1 A2 B1 B2 C1 C2".split(" ").map((lvl) => (
              <option key={lvl} value={lvl}>{lvl}</option>
            ))}
          </select>
          {tab === "questions" && (
            <select
              className="filter-select"
              aria-label="Filter question type"
              value={questionTypeFilter}
              onChange={(e) => setQuestionTypeFilter(e.target.value)}
            >
              <option value="">{t.shop.allTypes}</option>
              <option value="mcq">MCQ</option>
              <option value="fill_blank">Fill Blank</option>
              <option value="true_false">True/False</option>
            </select>
          )}
          {tab === "tests" && (
            <select
              className="filter-select"
              aria-label={t.common.status}
              value={testStatusFilter}
              onChange={(e) => setTestStatusFilter(e.target.value)}
            >
              <option value="">{t.courses.allStatus}</option>
              <option value="published">{t.common.published}</option>
              <option value="draft">{t.common.draft}</option>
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
                setLevelFilter("");
                setQuestionTypeFilter("");
                setTestStatusFilter("");
                setDateFrom("");
                setDateTo("");
              }}
            >
              {t.common.clearFilters}
            </button>
          )}
        </div>
      </div>
      {paged && pageOnlyFilters && <div className="form-hint" role="note">{t.common.filtersThisPage}</div>}
      {error && <div className="form-error">{error}</div>}
      {loading && <div className="loading">{cl.loadingData}</div>}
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
          <strong>{cl.importDone}</strong> {cl.importCounts.replace("{created}", String(importResult.created)).replace("{skipped}", String(importResult.skipped))}
          {importResult.errors.length > 0 && (
            <ul style={{ margin: "4px 0 0", paddingLeft: 20, color: "var(--danger, #DC2626)" }}>
              {importResult.errors.slice(0, 5).map((e, i) => <li key={i}>{e}</li>)}
            </ul>
          )}
        </div>
      )}

      {tab === "grammar" && (
        <div className="grid-2">
          <div className="panel-inner">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <SectionHeader title="Grammar list" />
              <input
                type="file"
                accept=".csv,.pdf"
                ref={grammarFileRef}
                onChange={(e) => handleBulkImport(e.target.files?.[0], bulkImportGrammar, grammarFileRef)}
                hidden
              />
              <button className="ghost-button small" style={{ borderRadius: 999 }} onClick={() => grammarFileRef.current?.click()} disabled={importing}>
                {importing ? cl.importing : cl.importCsvPdf}
              </button>
            </div>
            <BulkBar
              selection={grammarSelection}
              onDone={loadAll}
              actions={[
                { label: t.common.delete, consequence: t.deletion.permanent, danger: true, run: (row) => deleteGrammar(row.id) },
              ]}
            />
            <DataTable
              columns={[
                grammarSelection.column,
                {
                  header: cl.fieldTitle,
                  sortValue: (row) => row.title,
                  render: (row) => (
                    <div>
                      <div className="table-title">{row.title}</div>
                      <div className="table-sub">{row.topic || ""}</div>
                    </div>
                  )
                },
                {
                  header: "Level",
                  sortValue: (row) => row.level,
                  render: (row) => <CefrPill level={row.level} />,
                  align: "center"
                },
                {
                  header: cl.grammarStatus,
                  sortValue: (row) => (row.is_published ? 1 : 0),
                  render: (row) => (
                    <span className={`badge ${row.is_published ? "badge--ok" : "badge--muted"}`}>
                      {row.is_published ? cl.grammarPublic : cl.grammarDraft}
                    </span>
                  ),
                  align: "center"
                },
                {
                  header: t.common.createdAt,
                  sortValue: (row) => row.created_at ?? "",
                  render: (row) => (
                    <span className="table-meta col-nowrap">
                      {formatAdminDate(row.created_at, locale)}
                    </span>
                  ),
                  align: "center"
                },
                {
                  header: "Action",
                  render: (row) => (
                    <div className="table-actions">
                      <RowAction label={t.common.edit} icon={Pencil} onClick={() => handleEditGrammar(row)} />
                      <RowAction label={t.common.delete} icon={Trash2} danger onClick={async () => {
                        const message = fillText(t.deletion.one, { name: row.title });
                        if (!(await confirm({ message, confirmLabel: t.common.delete, danger: true }))) return;
                        deleteGrammar(row.id).then(loadAll).catch((e) => setError(describeDeletionError(e, t)));
                      }} />
                    </div>
                  ),
                  align: "right"
                }
              ]}
              rows={filteredGrammar}
            />
            <Pagination page={grammarList.page} hasNext={grammarList.hasNext} onChange={grammarList.setPage} />
          </div>
          <div className="panel-inner">
            <SectionHeader title={editingGrammarId ? cl.editGrammar : cl.createGrammar} />
            <form className="form" onSubmit={handleCreateGrammar}>
              <label>
                {cl.fieldTitle}
                <input value={grammarForm.title} onChange={(e) => setGrammarForm({ ...grammarForm, title: e.target.value })} />
              </label>
              <label>
                Level
                <select value={grammarForm.level} onChange={(e) => setGrammarForm({ ...grammarForm, level: e.target.value })}>
                  {"A1 A2 B1 B2 C1 C2".split(" ").map((lvl) => (
                    <option key={lvl} value={lvl}>
                      {lvl}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Topic
                <input value={grammarForm.topic} onChange={(e) => setGrammarForm({ ...grammarForm, topic: e.target.value })} />
              </label>
              <label>
                Summary
                <input value={grammarForm.summary} onChange={(e) => setGrammarForm({ ...grammarForm, summary: e.target.value })} />
              </label>
              <label>
                {cl.grammarSummaryVi}
                <textarea rows={8} value={grammarForm.summary_vi} onChange={(e) => setGrammarForm({ ...grammarForm, summary_vi: e.target.value })} />
              </label>
              <label>
                Content
                <textarea rows={10} value={grammarForm.content} onChange={(e) => setGrammarForm({ ...grammarForm, content: e.target.value })} />
              </label>
              <TagInput
                label={t.contentLab.tags}
                placeholder={t.contentLab.tagPlaceholder}
                value={grammarForm.tags}
                onChange={(tags) => setGrammarForm({ ...grammarForm, tags })}
              />
              <label>
                {cl.grammarExamples}
                <textarea rows={5} value={grammarForm.examples} onChange={(e) => setGrammarForm({ ...grammarForm, examples: e.target.value })} />
              </label>
              <label className="checkbox">
                <input type="checkbox" checked={grammarForm.is_published} onChange={(e) => setGrammarForm({ ...grammarForm, is_published: e.target.checked })} />
                <span>{cl.grammarPublished}</span>
              </label>
              <div className="table-sub">{cl.grammarPublishHint}</div>
              <div className="form-row">
                <button className="primary-button" type="submit" disabled={lock.busy}>{lock.busy ? cl.saving : editingGrammarId ? t.common.update : t.common.create}</button>
                {editingGrammarId && (
                  <button className="ghost-button" type="button" onClick={handleCancelGrammar}>{t.common.cancel}</button>
                )}
              </div>
            </form>
          </div>
        </div>
      )}

      {tab === "questions" && <QuestionReviewQueue onChanged={loadAll} />}

      {tab === "questions" && (
        <div className="grid-2">
          <div className="panel-inner">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <SectionHeader title="Question bank" />
              <input
                type="file"
                accept=".csv,.pdf"
                ref={questionFileRef}
                onChange={(e) => handleBulkImport(e.target.files?.[0], bulkImportQuestions, questionFileRef)}
                hidden
              />
              <button className="ghost-button small" style={{ borderRadius: 999 }} onClick={() => questionFileRef.current?.click()} disabled={importing}>
                {importing ? cl.importing : cl.importCsvPdf}
              </button>
            </div>
            <BulkBar
              selection={questionSelection}
              onDone={loadAll}
              actions={[
                { label: t.common.delete, consequence: t.deletion.permanent, danger: true, run: (row) => deleteQuestion(row.id) },
              ]}
            />
            <DataTable
              columns={[
                questionSelection.column,
                {
                  header: "Prompt",
                  sortValue: (row) => row.prompt,
                  render: (row) => (
                    <div>
                      <div className="table-title">{(row.prompt || "").length > 60 ? `${row.prompt.slice(0, 60)}…` : (row.prompt || "—")}</div>
                      <div className="table-sub">
                        {row.question_type}
                        {row.review_state ? ` · ${cl.questionReview.state[row.review_state]}` : ""}
                      </div>
                    </div>
                  )
                },
                {
                  header: "Level",
                  sortValue: (row) => row.difficulty_level,
                  render: (row) => <CefrPill level={row.difficulty_level} />,
                  align: "center"
                },
                {
                  header: t.common.createdAt,
                  sortValue: (row) => row.created_at ?? "",
                  render: (row) => (
                    <span className="table-meta col-nowrap">
                      {formatAdminDate(row.created_at, locale)}
                    </span>
                  ),
                  align: "center"
                },
                {
                  header: "Action",
                  render: (row) => (
                    <div className="table-actions">
                      <RowAction label={t.common.edit} icon={Pencil} onClick={() => handleEditQuestion(row)} />
                      <RowAction label={t.common.delete} icon={Trash2} danger onClick={async () => {
                        const message = fillText(t.deletion.one, { name: row.prompt });
                        if (!(await confirm({ message, confirmLabel: t.common.delete, danger: true }))) return;
                        deleteQuestion(row.id).then(loadAll).catch((e) => setError(describeDeletionError(e, t)));
                      }} />
                    </div>
                  ),
                  align: "right"
                }
              ]}
              rows={filteredQuestions}
            />
            <Pagination page={questionList.page} hasNext={questionList.hasNext} onChange={questionList.setPage} />
          </div>
          <div className="panel-inner">
            <SectionHeader title={editingQuestionId ? cl.editQuestion : cl.createQuestion} />
            <form className="form" onSubmit={handleCreateQuestion}>
              <label>
                Prompt
                <textarea rows={3} value={questionForm.prompt} onChange={(e) => setQuestionForm({ ...questionForm, prompt: e.target.value })} />
              </label>
              <label>
                Type
                <select value={questionForm.question_type} onChange={(e) => setQuestionForm({ ...questionForm, question_type: e.target.value })}>
                  <option value="mcq">MCQ</option>
                  <option value="fill_blank">Fill Blank</option>
                  <option value="true_false">True/False</option>
                  {!BASE_QUESTION_TYPES.includes(questionForm.question_type) && (
                    <option value={questionForm.question_type}>{questionForm.question_type}</option>
                  )}
                </select>
              </label>
              <label>
                Difficulty
                <select value={questionForm.difficulty_level} onChange={(e) => setQuestionForm({ ...questionForm, difficulty_level: e.target.value })}>
                  {"A1 A2 B1 B2 C1 C2".split(" ").map((lvl) => (
                    <option key={lvl} value={lvl}>
                      {lvl}
                    </option>
                  ))}
                </select>
              </label>
              {choiceType ? (
                <ChoiceEditor
                  label={t.contentLab.options}
                  options={choices}
                  onOptionsChange={setChoices}
                  correct={correct}
                  onCorrectChange={(index) => {
                    setCorrect(index);
                    setAnswerUnmatched(false);
                  }}
                  problems={triedSave ? choiceProblems : []}
                  warning={answerUnmatched ? t.contentLab.errAnswerMismatch : null}
                />
              ) : (
                <>
                  <label>
                    {t.contentLab.answer}
                    <input value={answerText} onChange={(e) => setAnswerText(e.target.value)} />
                  </label>
                  <ChoiceEditor
                    label={t.contentLab.optionsOptional}
                    options={choices}
                    onOptionsChange={setChoices}
                    correct={undefined}
                  />
                </>
              )}
              <label>
                Explanation
                <textarea rows={2} value={questionForm.explanation} onChange={(e) => setQuestionForm({ ...questionForm, explanation: e.target.value })} />
              </label>
              <TagInput
                label={t.contentLab.tags}
                placeholder={t.contentLab.tagPlaceholder}
                value={questionForm.tags}
                onChange={(tags) => setQuestionForm({ ...questionForm, tags })}
              />
              <div className="form-row">
                <button className="primary-button" type="submit" disabled={lock.busy}>{lock.busy ? cl.saving : editingQuestionId ? t.common.update : t.common.create}</button>
                {editingQuestionId && (
                  <button className="ghost-button" type="button" onClick={handleCancelQuestion}>{t.common.cancel}</button>
                )}
              </div>
            </form>
          </div>
        </div>
      )}

      {tab === "tests" && (
        <div className="grid-2">
          <div className="panel-inner">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <SectionHeader title="Test exams" />
              <input
                type="file"
                accept=".csv,.pdf"
                ref={testFileRef}
                onChange={(e) => handleBulkImport(e.target.files?.[0], bulkImportTestExams, testFileRef)}
                hidden
              />
              <button className="ghost-button small" style={{ borderRadius: 999 }} onClick={() => testFileRef.current?.click()} disabled={importing}>
                {importing ? cl.importing : cl.importCsvPdf}
              </button>
            </div>
            <BulkBar
              selection={testSelection}
              onDone={loadAll}
              actions={[
                { label: t.common.delete, consequence: t.deletion.permanent, danger: true, run: (row) => deleteTestExam(row.id) },
              ]}
            />
            <DataTable
              columns={[
                testSelection.column,
                {
                  header: cl.testColumn,
                  sortValue: (row) => row.title,
                  render: (row) => (
                    <div>
                      <div className="table-title">{row.title}</div>
                      <div className="table-sub">{row.level} • {row.duration_minutes}m</div>
                    </div>
                  )
                },
                {
                  header: "Publish",
                  sortValue: (row) => (row.is_published ? 1 : 0),
                  render: (row) => <StatusPill tone={row.is_published ? "success" : "neutral"} label={row.is_published ? "Yes" : "No"} />,
                  align: "center"
                },
                {
                  header: t.common.createdAt,
                  sortValue: (row) => row.created_at ?? "",
                  render: (row) => (
                    <span className="table-meta col-nowrap">
                      {formatAdminDate(row.created_at, locale)}
                    </span>
                  ),
                  align: "center"
                },
                {
                  header: "Action",
                  render: (row) => (
                    <div className="table-actions">
                      <RowAction label={t.common.edit} icon={Pencil} onClick={() => handleEditTest(row)} />
                      <RowAction label={t.common.delete} icon={Trash2} danger onClick={async () => {
                        const message = fillText(t.deletion.one, { name: row.title });
                        if (!(await confirm({ message, confirmLabel: t.common.delete, danger: true }))) return;
                        deleteTestExam(row.id).then(loadAll).catch((e) => setError(describeDeletionError(e, t)));
                      }} />
                    </div>
                  ),
                  align: "right"
                }
              ]}
              rows={filteredTests}
            />
            <Pagination page={testList.page} hasNext={testList.hasNext} onChange={testList.setPage} />
          </div>
          <div className="panel-inner">
            <SectionHeader title={editingTestId ? cl.editTest : cl.createTest} />
            <form className="form" onSubmit={handleCreateTest}>
              <label>
                Title
                <input value={testForm.title} onChange={(e) => setTestForm({ ...testForm, title: e.target.value })} />
              </label>
              <label>
                Description
                <textarea rows={2} value={testForm.description} onChange={(e) => setTestForm({ ...testForm, description: e.target.value })} />
              </label>
              <label>
                Level
                <select value={testForm.level} onChange={(e) => setTestForm({ ...testForm, level: e.target.value })}>
                  {"A1 A2 B1 B2 C1 C2".split(" ").map((lvl) => (
                    <option key={lvl} value={lvl}>
                      {lvl}
                    </option>
                  ))}
                </select>
              </label>
              <div className="form-row">
                <RangeField label="Duration (min)" value={testForm.duration_minutes} min={5} max={180} step={5} hardMax={600} onChange={(n) => setTestForm({ ...testForm, duration_minutes: n })} />
                <RangeField label="Passing score" value={testForm.passing_score} min={0} max={100} unit="%" onChange={(n) => setTestForm({ ...testForm, passing_score: n })} />
              </div>
              <QuestionPicker
                key={editingTestId ?? "new"}
                examLevel={testForm.level}
                selected={testForm.question_ids}
                onChange={(question_ids) => setTestForm({ ...testForm, question_ids })}
                known={questions}
              />
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={testForm.is_published}
                  onChange={(e) => setTestForm({ ...testForm, is_published: e.target.checked })}
                />
                Publish
              </label>
              <div className="form-row">
                <button className="primary-button" type="submit" disabled={lock.busy}>{lock.busy ? cl.saving : editingTestId ? t.common.update : t.common.create}</button>
                {editingTestId && (
                  <button className="ghost-button" type="button" onClick={handleCancelTest}>{t.common.cancel}</button>
                )}
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
