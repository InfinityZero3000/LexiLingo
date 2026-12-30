import { describeDeletionError, fillText } from "../lib/deletion";
import { ApiError } from "../lib/api";
import { formatAdminDate, matchesDateRange } from "../lib/dateFilter";
import { useI18n } from "../lib/i18n";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Copy, FileAudio, Plus, RefreshCw, Trash2 } from "lucide-react";

import { IeltsProvenancePanel } from "../components/IeltsProvenancePanel";
import { useConfirm } from "../components/ConfirmDialog";
import { EmptyState } from "../components/EmptyState";
import { SectionHeader } from "../components/SectionHeader";
import { StatusPill } from "../components/StatusPill";
import { TableSkeleton } from "../components/Skeleton";
import {
  createIeltsTest,
  deleteIeltsTest,
  getIeltsTest,
  listIeltsAttempts,
  listIeltsTests,
  updateIeltsTest,
  uploadIeltsAudio,
  validateIeltsTest,
  type IeltsAttemptRow,
  type IeltsSkillScope,
  type IeltsTest,
  type IeltsTestType,
  type IeltsValidation,
} from "../lib/adminApi";
import { RowAction } from "../components/RowAction";
import { Pagination } from "../components/Pagination";
import { usePagedList } from "../lib/usePagedList";
import { useLoadedRecord } from "../lib/useLoadedRecord";

const TEST_TYPES: IeltsTestType[] = ["academic", "general_training"];
const SKILL_SCOPES: IeltsSkillScope[] = ["full", "listening", "reading", "writing", "speaking"];

/**
 * A skeleton paper. Authors start from this rather than an empty box because
 * the shape is unforgiving: a Listening question needs `key` and
 * `accepted_answers`, and a paper missing either cannot be published.
 */
const STARTER_CONTENT = {
  sections: [
    {
      skill: "listening",
      duration_minutes: 30,
      parts: [
        {
          order: 1,
          title: "Part 1",
          audio_url: "",
          transcript: "Paste the recording script here — learners never see it.",
          instructions: "Complete the notes below. Write ONE WORD ONLY for each answer.",
          question_groups: [
            {
              question_type: "note_completion",
              instructions: "Write ONE WORD ONLY.",
              questions: [
                { key: "L1", number: 1, prompt: "The meeting is on ___.", accepted_answers: ["Tuesday"] },
              ],
            },
          ],
        },
      ],
    },
    {
      skill: "reading",
      duration_minutes: 60,
      parts: [
        {
          order: 1,
          passage_title: "Passage 1",
          passage_text: "Paste the reading passage here.",
          question_groups: [
            {
              question_type: "true_false_notgiven",
              instructions: "Write TRUE, FALSE or NOT GIVEN.",
              questions: [
                { key: "R1", number: 1, prompt: "Statement to judge.", accepted_answers: ["TRUE"] },
              ],
            },
          ],
        },
      ],
    },
    {
      skill: "writing",
      duration_minutes: 60,
      parts: [
        {
          order: 1,
          part_key: "writing_task_1",
          prompt: "Describe the chart below.",
          image_url: "",
          min_words: 150,
          suggested_minutes: 20,
        },
        {
          order: 2,
          part_key: "writing_task_2",
          prompt: "Discuss both views and give your own opinion.",
          min_words: 250,
          suggested_minutes: 40,
        },
      ],
    },
    {
      skill: "speaking",
      duration_minutes: 14,
      parts: [
        {
          order: 1,
          part_key: "speaking_part_1",
          prompt: "Where do you live? Do you work or study?",
        },
        {
          order: 2,
          part_key: "speaking_part_2",
          cue_card: "Describe a book you enjoyed reading.",
          prep_seconds: 60,
          speak_seconds: 120,
        },
        {
          order: 3,
          part_key: "speaking_part_3",
          prompt: "Do people read less than they used to? Why?",
        },
      ],
    },
  ],
};

/** A paper with what the editor shows beside it. */
type OpenPaper = { test: IeltsTest; attempts: IeltsAttemptRow[] };

type Draft = {
  title: string;
  description: string;
  test_type: IeltsTestType;
  skill_scope: IeltsSkillScope;
  target_band: string;
  contentText: string;
};

const emptyDraft = (): Draft => ({
  title: "",
  description: "",
  test_type: "academic",
  skill_scope: "full",
  target_band: "",
  contentText: JSON.stringify(STARTER_CONTENT, null, 2),
});

export const IeltsTestsPage = () => {
  const confirm = useConfirm();
  const { t, locale } = useI18n();
  const [draft, setDraft] = useState<Draft>(emptyDraft());
  const [validation, setValidation] = useState<IeltsValidation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [uploadingAudio, setUploadingAudio] = useState(false);
  const [uploadedAudioUrl, setUploadedAudioUrl] = useState<string | null>(null);
  const audioInputRef = useRef<HTMLInputElement | null>(null);
  const [filterScope, setFilterScope] = useState<"all" | IeltsSkillScope>("all");
  const [filterType, setFilterType] = useState<"all" | IeltsTestType>("all");
  const [filterStatus, setFilterStatus] = useState<"all" | "published" | "draft">("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const list = usePagedList<IeltsTest>(listIeltsTests, "ielts", (err) =>
    setError(err instanceof Error ? err.message : t.ieltsEditor.loadFailed),
  );
  const { rows: tests, loading, reload } = list;

  const visibleTests = useMemo(() => {
    const needle = searchQuery.trim().toLowerCase();
    return tests.filter((test) => {
      if (filterScope !== "all" && test.skill_scope !== filterScope) return false;
      if (filterType !== "all" && test.test_type !== filterType) return false;
      if (filterStatus === "published" && !test.is_published) return false;
      if (filterStatus === "draft" && test.is_published) return false;
      if (!matchesDateRange(test.created_at, dateFrom, dateTo)) return false;
      if (!needle) return true;
      return (
        test.title.toLowerCase().includes(needle) ||
        (test.description || "").toLowerCase().includes(needle) ||
        (test.target_band || "").toLowerCase().includes(needle)
      );
    });
  }, [tests, filterScope, filterType, filterStatus, searchQuery, dateFrom, dateTo]);

  const hasFilters = Boolean(
    filterScope !== "all" || filterType !== "all" || filterStatus !== "all" || searchQuery || dateFrom || dateTo,
  );

  const paper = useLoadedRecord<OpenPaper>(
    async (id) => {
      const [detail, attemptList] = await Promise.all([getIeltsTest(id), listIeltsAttempts(id)]);
      if (!detail.data) throw new Error(t.ieltsEditor.openFailed);
      return { test: detail.data, attempts: attemptList.data ?? [] };
    },
    ({ test }) =>
      setDraft({
        title: test.title,
        description: test.description ?? "",
        test_type: test.test_type,
        skill_scope: test.skill_scope,
        target_band: test.target_band ?? "",
        contentText: JSON.stringify(test.content ?? { sections: [] }, null, 2),
      }),
  );
  const selectedId = paper.id;
  const selected = paper.record?.test ?? null;
  const attempts = paper.record?.attempts ?? [];
  // The draft on screen is a new paper or the loaded one, never a paper still on its way.
  const editable = paper.status === "idle" || paper.status === "ready";

  const refresh = useCallback(() => {
    setError(null);
    reload();
  }, [reload]);

  const { parsedContent, contentError } = useMemo(() => {
    if (!draft.contentText.trim()) return { parsedContent: {}, contentError: null };
    try {
      return { parsedContent: JSON.parse(draft.contentText), contentError: null };
    } catch (err) {
      return {
        parsedContent: null,
        contentError: err instanceof Error ? err.message : t.ieltsEditor.invalidJson,
      };
    }
  }, [draft.contentText]);

  const openTest = async (id: string) => {
    setValidation(null);
    setNotice(null);
    setError(null);
    setUploadedAudioUrl(null);
    await paper.open(id);
  };

  const startNew = () => {
    paper.close();
    setDraft(emptyDraft());
    setValidation(null);
    setNotice(null);
    setUploadedAudioUrl(null);
  };

  const describeSaveError = (err: unknown, fallback: string) => {
    if (err instanceof ApiError && err.payload?.error?.details?.reason === "ielts_test_changed") {
      return t.ieltsEditor.changedElsewhere;
    }
    return err instanceof Error ? err.message : fallback;
  };

  const save = async () => {
    if (contentError || !editable) return;
    const stillOpen = paper.selection();
    setBusy(true);
    setNotice(null);
    try {
      const payload = {
        title: draft.title.trim(),
        description: draft.description.trim() || null,
        test_type: draft.test_type,
        skill_scope: draft.skill_scope,
        target_band: draft.target_band.trim() || null,
        content: JSON.parse(draft.contentText || "{}"),
      };
      if (selected) {
        const saved = await updateIeltsTest(selected.id, payload, selected.content_hash);
        paper.update(selected.id, (prev) => ({ ...prev, test: saved.data ?? { ...prev.test, ...payload } }));
        if (stillOpen()) {
          setValidation(null);
          setNotice("Saved");
        }
      } else {
        const created = await createIeltsTest(payload);
        if (stillOpen()) {
          if (created.data) paper.show(created.data.id, { test: created.data, attempts: [] });
          setValidation(null);
          setNotice(t.ieltsEditor.draftCreated);
        }
      }
      refresh();
    } catch (err) {
      setError(describeSaveError(err, t.ieltsEditor.saveFailed));
    } finally {
      setBusy(false);
    }
  };

  const fetchValidation = async (id: string, preserveError = false) => {
    const stillOpen = paper.selection();
    try {
      const response = await validateIeltsTest(id);
      if (!stillOpen()) return;
      setValidation(response.data ?? null);
      if (!preserveError) setError(null);
    } catch (err) {
      if (!preserveError) {
        setError(err instanceof Error ? err.message : t.ieltsEditor.validationFailed);
      }
    }
  };

  const runValidation = async () => {
    if (!selected) return;
    setBusy(true);
    try {
      await fetchValidation(selected.id, false);
    } finally {
      setBusy(false);
    }
  };

  const togglePublish = async () => {
    if (!selected) return;
    const stillOpen = paper.selection();
    if (!selected.is_published && (contentError || !draft.title.trim())) return;
    setBusy(true);
    try {
      const nextPublished = !selected.is_published;
      const payload = nextPublished
        ? {
            title: draft.title.trim(),
            description: draft.description.trim() || null,
            test_type: draft.test_type,
            skill_scope: draft.skill_scope,
            target_band: draft.target_band.trim() || null,
            content: JSON.parse(draft.contentText || "{}"),
            is_published: true,
          }
        : {
            is_published: false,
          };
      const saved = await updateIeltsTest(selected.id, payload, nextPublished ? selected.content_hash : null);
      paper.update(selected.id, (prev) => ({
        ...prev,
        // Unpublishing sends no content, so the copy being edited keeps its own hash.
        test: nextPublished && saved.data ? saved.data : { ...prev.test, ...payload },
      }));
      if (stillOpen()) setNotice(nextPublished ? t.ieltsEditor.published : "Unpublished");
      setError(null);
      refresh();
    } catch (err) {
      // The publish gate returns the blocking problems — surface them rather
      // than a bare 400, because the whole point is telling the author what to fix.
      setError(describeSaveError(err, t.ieltsEditor.publishFailed));
      if (stillOpen()) await fetchValidation(selected.id, true);
    } finally {
      setBusy(false);
    }
  };

  const removeTest = async ({ id, title }: IeltsTest) => {
    const ok = await confirm({
      message: fillText(t.deletion.one, { name: title }),
      confirmLabel: t.common.delete,
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await deleteIeltsTest(id);
      if (selectedId === id) startNew();
      refresh();
    } catch (err) {
      setError(describeDeletionError(err, t));
    } finally {
      setBusy(false);
    }
  };

  const handleAudioUpload = async (file: File) => {
    setUploadingAudio(true);
    setBusy(true);
    try {
      const response = await uploadIeltsAudio(file);
      const url = response.data?.url;
      if (url) {
        setUploadedAudioUrl(url);
        await navigator.clipboard?.writeText(url).catch(() => undefined);
        setNotice(fillText(t.ieltsEditor.audioUploaded, { 1: url }));
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : t.ieltsEditor.audioFailed);
    } finally {
      setUploadingAudio(false);
      setBusy(false);
    }
  };

  const insertAudioUrlIntoListening = (url: string) => {
    if (contentError || !parsedContent || typeof parsedContent !== "object") return;
    const sections = Array.isArray((parsedContent as { sections?: unknown[] }).sections)
      ? ([...(parsedContent as { sections: Record<string, unknown>[] }).sections])
      : [];
    const listeningSection = sections.find(
      (s) => typeof s?.skill === "string" && s.skill.toLowerCase() === "listening"
    );
    if (!listeningSection || !Array.isArray(listeningSection.parts) || listeningSection.parts.length === 0) {
      setError(t.ieltsEditor.noListeningPart);
      return;
    }
    const parts = listeningSection.parts as Record<string, unknown>[];
    const targetPart = parts.find((p) => !p.audio_url) ?? parts[0];
    targetPart.audio_url = url;
    setDraft((prev) => ({
      ...prev,
      contentText: JSON.stringify({ ...parsedContent, sections }, null, 2),
    }));
    setNotice(fillText(t.ieltsEditor.insertedAudio, { 1: String(targetPart.order ?? 1) }));
    setError(null);
  };

  return (
    <div className="stack">
      <SectionHeader
        title={t.ieltsEditor.title}
        description={t.ieltsEditor.description}
        action={
          <button className="primary-button" style={{ borderRadius: 999 }} onClick={startNew} type="button">
            <Plus size={16} /> {t.ieltsEditor.newTest}
          </button>
        }
      />

      {error && (
        <div className="panel form-error" role="alert">
          <AlertTriangle size={16} /> {error}
        </div>
      )}
      {notice && (
        <div
          className="panel"
          style={{
            padding: "12px 16px",
            background: "var(--accent-soft, #FFF3EC)",
            border: "1px solid var(--accent, #FF4D00)",
            color: "var(--accent, #FF4D00)",
            fontWeight: 500,
          }}
        >
          {notice}
        </div>
      )}

      {(list.page > 1 || list.hasNext) && hasFilters && <div className="form-hint" role="note">{t.common.filtersThisPage}</div>}
      <div className="panel filter-panel">
        <div className="filter-bar">
          <input
            className="search-input"
            style={{ maxWidth: 240 }}
            placeholder={`${t.common.search}...`}
            aria-label={t.common.search}
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          <div
            className="tab-row"
            role="group"
            aria-label={t.ieltsEditor.skillFilter}
            style={{
              display: "inline-flex",
              gap: 4,
              padding: 4,
              borderRadius: 999,
              background: "var(--panel-soft-2, #F8FAFC)",
              border: "1px solid var(--line)",
            }}
          >
            {(["all", ...SKILL_SCOPES] as const).map((scope) => (
              <button
                key={scope}
                type="button"
                className={filterScope === scope ? "tab active" : "tab"}
                style={{ borderRadius: 999 }}
                aria-pressed={filterScope === scope}
                onClick={() => setFilterScope(scope)}
              >
                {scope === "all" ? t.ieltsEditor.allSkills : scope === "full" ? t.ieltsEditor.full : t.ieltsEditor[scope]}
              </button>
            ))}
          </div>
          <select
            className="filter-select"
            style={{ borderRadius: 999 }}
            aria-label={t.ieltsEditor.typeFilter}
            value={filterType}
            onChange={(e) => setFilterType(e.target.value as "all" | IeltsTestType)}
          >
            <option value="all">{t.ieltsEditor.allTypes}</option>
            <option value="academic">{t.ieltsEditor.academic}</option>
            <option value="general_training">{t.ieltsEditor.generalTraining}</option>
          </select>
          <select
            className="filter-select"
            style={{ borderRadius: 999 }}
            aria-label={t.ieltsEditor.statusFilter}
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value as "all" | "published" | "draft")}
          >
            <option value="all">{t.courses.allStatus}</option>
            <option value="published">{t.common.published}</option>
            <option value="draft">{t.common.draft}</option>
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
                setFilterScope("all");
                setFilterType("all");
                setFilterStatus("all");
                setSearchQuery("");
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
          <TableSkeleton />
        ) : visibleTests.length === 0 ? (
          <EmptyState
            title={tests.length === 0 ? t.ieltsEditor.noTests : t.ieltsEditor.noMatches}
            description={tests.length === 0 ? t.ieltsEditor.firstTest : t.ieltsEditor.clearFilters}
          />
        ) : (
          <table>
            <thead>
              <tr>
                <th>{t.ieltsEditor.testTitle}</th>
                <th>{t.ieltsEditor.type}</th>
                <th>{t.ieltsEditor.scope}</th>
                <th>{t.ieltsEditor.questions}</th>
                <th>{t.ieltsEditor.attempts}</th>
                <th>{t.ieltsEditor.status}</th>
                <th>{t.common.createdAt}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {visibleTests.map((test) => (
                <tr
                  key={test.id}
                  onClick={() => void openTest(test.id)}
                  style={{
                    cursor: "pointer",
                    background: test.id === selectedId ? "var(--accent-soft, #FFF3EC)" : undefined,
                  }}
                  aria-selected={test.id === selectedId}
                >
                  <td>
                    <div className="table-title">{test.title}</div>
                    {test.target_band && (
                      <div className="table-sub">{t.ieltsEditor.target} {test.target_band}</div>
                    )}
                  </td>
                  <td>{test.test_type === "academic" ? t.ieltsEditor.academic : t.ieltsEditor.generalTraining}</td>
                  <td><StatusPill tone="info" label={t.ieltsEditor[test.skill_scope]} /></td>
                  <td>{test.question_count}</td>
                  <td>{test.attempt_count}</td>
                  <td>
                    <StatusPill
                      tone={test.is_published ? "success" : "warning"}
                      label={test.is_published ? t.ieltsEditor.published : t.ieltsEditor.draft}
                    />
                  </td>
                  <td className="table-meta">{formatAdminDate(test.created_at, locale)}</td>
                  <td>
                    <div className="table-actions">
                      <RowAction
                        label={fillText(t.ieltsEditor.deleteTest, { 1: test.title })}
                        icon={Trash2}
                        danger
                        onClick={(event) => {
                          event.stopPropagation();
                          void removeTest(test);
                        }}
                        disabled={test.attempt_count > 0}
                        title={
                          test.attempt_count > 0
                            ? fillText(t.deletion.inUse, { used: fillText(t.ieltsEditor.attemptCount, { 1: test.attempt_count }) })
                            : fillText(t.ieltsEditor.deleteTest, { 1: test.title })
                        }
                      />
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <Pagination page={list.page} hasNext={list.hasNext} onChange={list.setPage} />
      </div>

      <div className="panel stack ielts-editor">
        <SectionHeader
          title={selectedId ? t.ieltsEditor.editTest : t.ieltsEditor.newTest}
          description={
            selectedId
              ? t.ieltsEditor.validateBeforePublishing
              : t.ieltsEditor.skeleton
          }
        />

        {paper.status === "loading" && <div className="loading" role="status">{t.common.loading}</div>}
        {paper.status === "failed" && (
          <div className="form-error" role="alert">
            {paper.error instanceof Error ? paper.error.message : t.ieltsEditor.openFailed}{" "}
            <button type="button" className="ghost-button small" onClick={() => selectedId && void openTest(selectedId)}>
              {t.common.retry}
            </button>
          </div>
        )}
        {editable && (<>
        <div className="form-grid">
          <label>
            {t.ieltsEditor.testTitle}
            <input
              value={draft.title}
              onChange={(e) => setDraft({ ...draft, title: e.target.value })}
              placeholder="IELTS Academic Mock 1"
            />
          </label>
          <label>
            {t.ieltsEditor.targetBand}
            <input
              value={draft.target_band}
              onChange={(e) => setDraft({ ...draft, target_band: e.target.value })}
              placeholder="6.0-7.0"
            />
          </label>
          <label>
            {t.ieltsEditor.testType}
            <select
              value={draft.test_type}
              onChange={(e) =>
                setDraft({ ...draft, test_type: e.target.value as IeltsTestType })
              }
            >
              {TEST_TYPES.map((type) => (
                <option key={type} value={type}>
                  {type === "academic" ? t.ieltsEditor.academic : t.ieltsEditor.generalTraining}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t.ieltsEditor.skillScope}
            <select
              value={draft.skill_scope}
              onChange={(e) =>
                setDraft({ ...draft, skill_scope: e.target.value as IeltsSkillScope })
              }
            >
              {SKILL_SCOPES.map((scope) => (
                <option key={scope} value={scope}>
                  {scope === "full" ? t.ieltsEditor.fullTest : fillText(t.ieltsEditor.onlyScope, { 1: t.ieltsEditor[scope] })}
                </option>
              ))}
            </select>
          </label>
        </div>

        <label>
          {t.ieltsEditor.testDescription}
          <textarea
            rows={2}
            value={draft.description}
            onChange={(e) => setDraft({ ...draft, description: e.target.value })}
          />
        </label>

        <label>
          {t.ieltsEditor.paperContent}
          <textarea
            rows={20}
            spellCheck={false}
            style={{
              fontFamily: "ui-monospace, monospace",
              fontSize: 13,
              background: "var(--panel-soft-2, #F8FAFC)",
              borderRadius: 12,
              padding: 12,
            }}
            value={draft.contentText}
            onChange={(e) => setDraft({ ...draft, contentText: e.target.value })}
          />
        </label>
        {contentError && (
          <div className="form-error">
            <AlertTriangle size={14} /> {t.ieltsEditor.jsonError} {contentError}
          </div>
        )}

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <button
            className="primary-button"
            style={{ borderRadius: 999 }}
            type="button"
            onClick={() => void save()}
            disabled={busy || !draft.title.trim() || Boolean(contentError)}
          >
            {selectedId ? t.ieltsEditor.saveChanges : t.ieltsEditor.createDraft}
          </button>
          <button
            className="ghost-button"
            style={{ borderRadius: 999 }}
            type="button"
            onClick={() => void runValidation()}
            disabled={busy || !selected}
          >
            <RefreshCw size={14} /> {t.ieltsEditor.validate}
          </button>
          <button
            className="ghost-button"
            style={{ borderRadius: 999 }}
            type="button"
            onClick={() => void togglePublish()}
            disabled={busy || !selected}
          >
            {selected?.is_published ? t.ieltsEditor.unpublish : t.ieltsEditor.publish}
          </button>
          <button
            className="ghost-button"
            style={{ borderRadius: 999 }}
            type="button"
            onClick={() => audioInputRef.current?.click()}
            disabled={busy || uploadingAudio}
          >
            <FileAudio size={14} /> {uploadingAudio ? t.ieltsEditor.uploading : t.ieltsEditor.uploadAudio}
          </button>
          <input
            ref={audioInputRef}
            type="file"
            accept="audio/*,.mp3,.wav,.m4a,.aac,.ogg,.webm"
            style={{ display: "none" }}
            aria-label={t.ieltsEditor.listeningFile}
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void handleAudioUpload(file);
              e.target.value = "";
            }}
          />
        </div>

        {uploadedAudioUrl && (
          <div
            className="panel"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
              flexWrap: "wrap",
              padding: "10px 14px",
              background: "var(--panel-soft-2, #F8FAFC)",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", minWidth: 0 }}>
              <FileAudio size={15} />
              <span>{t.ieltsEditor.uploadedUrl}</span>
              <code style={{ wordBreak: "break-all" }}>{uploadedAudioUrl}</code>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="ghost-button small"
                onClick={() => {
                  void navigator.clipboard?.writeText(uploadedAudioUrl).catch(() => undefined);
                  setNotice(fillText(t.ieltsEditor.copied, { 1: uploadedAudioUrl }));
                }}
              >
                <Copy size={13} /> {t.ieltsEditor.copyUrl}
              </button>
              <button
                type="button"
                className="ghost-button small"
                disabled={Boolean(contentError)}
                onClick={() => insertAudioUrlIntoListening(uploadedAudioUrl)}
              >
                {t.ieltsEditor.insert}
              </button>
            </div>
          </div>
        )}

        {selected && !contentError && (
          <IeltsProvenancePanel content={parsedContent} provenance={selected.provenance ?? null} />
        )}

        {validation && (
          <div
            className="panel"
            style={{
              background: validation.publishable ? "rgba(255, 77, 0, 0.08)" : "var(--panel-soft-2, #F8FAFC)",
              borderColor: validation.publishable ? "rgba(255, 77, 0, 0.25)" : "var(--line)",
            }}
          >
            {validation.publishable ? (
              <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--accent-2, #FF7A00)", fontWeight: 500 }}>
                <CheckCircle2 size={16} /> {fillText(t.ieltsEditor.ready, {
                  listening: validation.counts.listening ?? 0,
                  reading: validation.counts.reading ?? 0,
                  productive: validation.counts.productive_parts ?? 0,
                })}
              </div>
            ) : (
              <div>
                <div className="form-error">
                  <AlertTriangle size={16} /> {fillText(t.ieltsEditor.blocking, { n: validation.problems.length })}
                </div>
                <ul>
                  {validation.problems.map((problem) => (
                    <li key={problem}>{problem}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {attempts.length > 0 && (
          <div className="panel">
            <SectionHeader title={t.ieltsEditor.recentAttempts} description={fillText(t.ieltsEditor.shown, { 1: attempts.length })} />
            <table>
              <thead>
                <tr>
                  <th>{t.ieltsEditor.attempt}</th>
                  <th>{t.ieltsEditor.status}</th>
                  <th>{t.ieltsEditor.overallBand}</th>
                  <th>{t.ieltsEditor.submitted}</th>
                </tr>
              </thead>
              <tbody>
                {attempts.map((attempt) => (
                  <tr key={attempt.attempt_id}>
                    <td className="table-meta">{attempt.attempt_id.slice(0, 8)}</td>
                    <td>{attempt.status}</td>
                    <td>{attempt.overall_band ?? "—"}</td>
                    <td className="table-meta">
                      {attempt.submitted_at
                        ? new Date(attempt.submitted_at).toLocaleString()
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        </>)}
      </div>
    </div>
  );
};
