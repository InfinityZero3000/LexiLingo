import { fillText } from "../../lib/deletion";
import React, { useEffect, useRef, useState } from "react";
import { RangeField } from "../RangeField";
import { Loader2, Plus, Sparkles, Trash2 } from "lucide-react";
import { useI18n } from "../../lib/i18n";
import { useConfirm } from "../ConfirmDialog";
import {
  createTopicStoryAdmin,
  draftTopicStoryAdmin,
  suggestTopicMetaAdmin,
  type TopicDifficulty,
  type TopicMeta,
} from "../../lib/adminApi";
import {
  CATEGORIES,
  DIFFICULTIES,
  applyDraft,
  checkForm,
  emptyGrammar,
  emptyVocabulary,
  hasAuthoredContent,
  payloadFromForm,
  topicIdFromTitle,
  type TopicFormState,
} from "../../lib/topicForm";
import { TOPIC_ICONS, iconFor, iconLabel } from "./topicIcons";

export type TopicFormMode = "create" | "edit" | "clone";

const META_DEBOUNCE_MS = 350;

/** A row of inputs that wraps on a narrow screen; the remove button keeps its own size. */
const ROW: React.CSSProperties = { display: "flex", flexWrap: "wrap", gap: 12, alignItems: "flex-start" };

export const TopicForm = ({
  mode,
  initial,
  onSaved,
  onCancel,
}: {
  mode: TopicFormMode;
  initial: TopicFormState;
  onSaved: () => void;
  onCancel: () => void;
}) => {
  const { t } = useI18n();
  const confirm = useConfirm();
  const [form, setForm] = useState(initial);
  // A new topic follows its title; a clone or an edit keeps what the admin already chose.
  const [categoryTouched, setCategoryTouched] = useState(mode !== "create");
  const [iconTouched, setIconTouched] = useState(mode !== "create");
  const [meta, setMeta] = useState<TopicMeta | null>(null);
  const [notes, setNotes] = useState("");
  const [drafting, setDrafting] = useState(false);
  const [fromDraft, setFromDraft] = useState(false);
  const [draftWarnings, setDraftWarnings] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const metaSeq = useRef(0);

  const patch = (changes: Partial<TopicFormState>) => setForm((f) => ({ ...f, ...changes }));

  useEffect(() => {
    if (mode !== "create" || (categoryTouched && iconTouched)) return;
    const title = form.title_en.trim();
    if (title.length < 3) {
      setMeta(null);
      return;
    }
    const seq = ++metaSeq.current;
    const timer = setTimeout(async () => {
      try {
        const res = await suggestTopicMetaAdmin(title);
        const suggestion = res.data;
        if (seq !== metaSeq.current || !suggestion) return;
        setMeta(suggestion);
        setForm((f) => ({
          ...f,
          ...(categoryTouched ? {} : { category: suggestion.category }),
          ...(iconTouched ? {} : { icon_key: suggestion.icon_key }),
        }));
      } catch {
        // The picker still works by hand; a failed hint is not worth an error banner.
      }
    }, META_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [form.title_en, mode, categoryTouched, iconTouched]);

  const onDraft = async () => {
    if (form.title_en.trim().length < 3) {
      setError(t.topicEditor.needEnglishTitle);
      return;
    }
    if (
      hasAuthoredContent(form) &&
      !(await confirm({
        message: t.topicEditor.replaceDraft,
        confirmLabel: "Replace",
      }))
    ) {
      return;
    }
    setDrafting(true);
    setError(null);
    metaSeq.current += 1;
    try {
      const res = await draftTopicStoryAdmin({
        title_en: form.title_en.trim(),
        difficulty_level: form.difficulty_level,
        category: categoryTouched ? form.category : "",
        notes: notes.trim(),
      });
      if (!res.data) throw new Error(t.topicEditor.emptyDraft);
      const { draft, warnings } = res.data;
      setForm((f) => applyDraft(f, draft));
      // The draft picked the category and icon; a later edit of the title must not undo that.
      setCategoryTouched(true);
      setIconTouched(true);
      setMeta(null);
      setDraftWarnings(warnings);
      setFromDraft(true);
    } catch (err: any) {
      setError(err?.message || t.topicEditor.draftFailed);
    } finally {
      setDrafting(false);
    }
  };

  const check = checkForm(form);

  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (check.errors.length) {
      setError(check.errors[0]);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await createTopicStoryAdmin(payloadFromForm(form));
      onSaved();
    } catch (err: any) {
      setError(err?.message || t.adminPages.topicSaveFailed);
    } finally {
      setSaving(false);
    }
  };

  const Icon = iconFor(form.icon_key, form.category);
  const idHint = mode === "edit" ? form.story_id : topicIdFromTitle(form.title_en);
  const title =
    mode === "edit" ? t.adminPages.topicsEditing.replace("{title}", initial.title_en)
    : mode === "clone" ? t.topicEditor.clone
    : t.adminPages.topicsNew;

  return (
    <form className="panel form" onSubmit={onSubmit} style={{ padding: 16 }}>
      <h4 style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>{title}</h4>
      {mode === "clone" && (
        <p className="form-hint">
          {t.topicEditor.cloneDescription}
        </p>
      )}
      {error && <div className="form-error" role="alert">{error}</div>}

      <div className="form-row">
        <label>
          {t.topicEditor.englishTitle}
          <input required value={form.title_en} onChange={(e) => patch({ title_en: e.target.value })} />
        </label>
        <label>
          {t.topicEditor.vietnameseTitle}
          <input value={form.title_vi} onChange={(e) => patch({ title_vi: e.target.value })} />
        </label>
        <label>
          {t.topicEditor.level}
          <select
            value={form.difficulty_level}
            onChange={(e) => patch({ difficulty_level: e.target.value as TopicDifficulty })}
          >
            {DIFFICULTIES.map((level) => <option key={level} value={level}>{level}</option>)}
          </select>
        </label>
        <RangeField label={t.topicEditor.minutes} value={form.estimated_minutes} min={5} max={60} step={5} onChange={(n) => patch({ estimated_minutes: n })} />
      </div>

      <div className="form-row">
        <label>
          {t.topicEditor.category}
          <select
            value={form.category}
            onChange={(e) => { metaSeq.current += 1; setCategoryTouched(true); patch({ category: e.target.value }); }}
          >
            {CATEGORIES.map((category) => <option key={category} value={category}>{category}</option>)}
          </select>
        </label>
        <label>
          {t.topicEditor.topicId}
          <input
            readOnly={mode === "edit"}
            placeholder={idHint}
            value={form.story_id}
            onChange={(e) => patch({ story_id: e.target.value })}
          />
        </label>
      </div>
      {mode !== "edit" && <p className="form-hint" style={{ overflowWrap: "anywhere" }}>{fillText(t.topicEditor.defaultId, { id: idHint })}</p>}

      <div
        className="panel-inner"
        style={{
          background: "var(--panel-soft-2, #F8FAFC)",
          borderRadius: 14,
          padding: 16,
          border: "1px solid var(--line)",
        }}
      >
        <div className="table-title">{t.topicEditor.draftWithAi}</div>
        <p className="form-hint" style={{ margin: 0 }}>
          {t.topicEditor.draftDescription}
        </p>
        <label>
          {t.topicEditor.aiNotes}
          <input
            placeholder={t.topicEditor.aiNotesHint}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </label>
        <div className="inline-actions">
          <button className="primary-button" style={{ borderRadius: 999 }} type="button" onClick={onDraft} disabled={drafting}>
            {drafting ? <Loader2 size={16} style={{ animation: "spin 1s linear infinite" }} aria-hidden="true" /> : <Sparkles size={16} aria-hidden="true" />}
            {" "}{drafting ? t.topicEditor.drafting : t.topicEditor.draftWithAi}
          </button>
        </div>
        {fromDraft && (
          <div className="form-hint" role="status">
            {t.topicEditor.draftReady}
            {draftWarnings.map((w) => <div key={w}>{w}</div>)}
          </div>
        )}
      </div>

      <div>
        <div className="table-title" style={{ marginBottom: 8 }}>
          {t.topicEditor.icon}{" "}
          {mode === "create" && !iconTouched && meta && (
            <span className="table-meta">
              {meta.confidence === "high"
                ? fillText(t.topicEditor.autoIcon, { 1: iconLabel(meta.icon_key) })
                : t.topicEditor.uncertainIcon}
            </span>
          )}
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }} role="group" aria-label={t.topicEditor.icon}>
          {TOPIC_ICONS.map((item) => {
            const ItemIcon = item.icon;
            const selected = form.icon_key === item.key;
            return (
              <button
                key={item.key}
                type="button"
                className={selected ? "primary-button" : "ghost-button"}
                aria-pressed={selected}
                onClick={() => { metaSeq.current += 1; setIconTouched(true); patch({ icon_key: item.key }); }}
                style={{ display: "inline-flex", alignItems: "center", gap: 6, borderRadius: 999 }}
              >
                <ItemIcon size={16} aria-hidden="true" />
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      <div
        className="panel-inner"
        style={{
          flexDirection: "row",
          alignItems: "center",
          background: "var(--accent-soft, #FFF3EC)",
          borderRadius: 14,
          padding: "12px 16px",
        }}
        aria-label={t.topicEditor.appPreview}
      >
        <span className="stat-icon" style={{ width: 40, height: 40 }}><Icon size={20} aria-hidden="true" /></span>
        <div>
          <div className="table-title">{form.title_en.trim() || t.topicEditor.topicTitle}</div>
          <div className="table-sub">{form.difficulty_level} · {fillText(t.topicEditor.previewDuration, { n: form.estimated_minutes })} · {form.category}</div>
        </div>
        <span className="table-meta" style={{ marginLeft: "auto" }}>{t.topicEditor.appAppearance}</span>
      </div>

      <details open>
        <summary className="table-title">{t.topicEditor.conversation}</summary>
        <div className="form" style={{ marginTop: 8 }}>
          <label>
            {t.topicEditor.openingLine}
            <textarea rows={2} value={form.opening_prompt} onChange={(e) => patch({ opening_prompt: e.target.value })} />
          </label>
          <label>
            {t.topicEditor.suggestedPrompts}
            <textarea
              rows={4}
              value={form.suggested_prompts.join("\n")}
              onChange={(e) => patch({ suggested_prompts: e.target.value.split("\n") })}
            />
          </label>
          <label>
            {t.topicEditor.tags}
            <input value={form.tags} onChange={(e) => patch({ tags: e.target.value })} />
          </label>
        </div>
      </details>

      <details open={Boolean(form.persona.name || form.scenario)}>
        <summary className="table-title">{t.topicEditor.characterScenario}</summary>
        <div className="form" style={{ marginTop: 8 }}>
          <div className="form-row">
            {(
              [
                ["name", t.topicEditor.name],
                ["role", t.topicEditor.role],
                ["personality", t.topicEditor.personality],
                ["speaking_style", t.topicEditor.speakingStyle],
              ] as const
            ).map(([key, label]) => (
              <label key={key}>
                {label}
                <input
                  value={form.persona[key]}
                  onChange={(e) => patch({ persona: { ...form.persona, [key]: e.target.value } })}
                />
              </label>
            ))}
          </div>
          <label>
            {t.topicEditor.background}
            <textarea
              rows={2}
              value={form.persona.background}
              onChange={(e) => patch({ persona: { ...form.persona, background: e.target.value } })}
            />
          </label>
          <label>
            {t.topicEditor.setting}
            <input value={form.setting} onChange={(e) => patch({ setting: e.target.value })} />
          </label>
          <label>
            {t.topicEditor.scenario}
            <textarea rows={3} value={form.scenario} onChange={(e) => patch({ scenario: e.target.value })} />
          </label>
          <label>
            {t.topicEditor.objectives}
            <textarea
              rows={3}
              value={form.objectives.join("\n")}
              onChange={(e) => patch({ objectives: e.target.value.split("\n") })}
            />
          </label>
        </div>
      </details>

      <details open={form.vocabulary.length > 0}>
        <summary className="table-title">{fillText(t.topicEditor.vocabulary, { n: form.vocabulary.filter((v) => v.term.trim()).length })}</summary>
        <div className="form" style={{ marginTop: 8 }}>
          {form.vocabulary.map((item, index) => (
            <div key={index} style={ROW}>
              <input
                style={{ flex: "1 1 130px" }}
                aria-label={fillText(t.topicEditor.term, { 1: index + 1 })}
                placeholder={t.topicEditor.termHint}
                value={item.term}
                onChange={(e) => patch({ vocabulary: form.vocabulary.map((v, i) => (i === index ? { ...v, term: e.target.value } : v)) })}
              />
              <textarea
                style={{ flex: "2 1 200px" }}
                rows={2}
                aria-label={fillText(t.topicEditor.definition, { 1: index + 1 })}
                placeholder={t.topicEditor.definitionHint}
                value={item.definition}
                onChange={(e) => patch({ vocabulary: form.vocabulary.map((v, i) => (i === index ? { ...v, definition: e.target.value } : v)) })}
              />
              <textarea
                style={{ flex: "2 1 200px" }}
                rows={2}
                aria-label={fillText(t.topicEditor.example, { 1: index + 1 })}
                placeholder={t.topicEditor.exampleHint}
                value={item.example_in_story}
                onChange={(e) => patch({ vocabulary: form.vocabulary.map((v, i) => (i === index ? { ...v, example_in_story: e.target.value } : v)) })}
              />
              <button
                className="ghost-button small"
                type="button"
                aria-label={fillText(t.topicEditor.removeTerm, { 1: index + 1 })}
                onClick={() => patch({ vocabulary: form.vocabulary.filter((_, i) => i !== index) })}
              >
                <Trash2 size={14} aria-hidden="true" />
              </button>
            </div>
          ))}
          <div>
            <button className="ghost-button small" type="button" onClick={() => patch({ vocabulary: [...form.vocabulary, emptyVocabulary()] })}>
              <Plus size={14} aria-hidden="true" /> {t.topicEditor.addTerm}
            </button>
          </div>
        </div>
      </details>

      <details open={form.grammar.length > 0}>
        <summary className="table-title">{fillText(t.topicEditor.grammar, { n: form.grammar.filter((g) => g.grammar_structure.trim()).length })}</summary>
        <div className="form" style={{ marginTop: 8 }}>
          {form.grammar.map((item, index) => (
            <div className="panel-inner" key={index}>
              <div style={ROW}>
                <input
                  style={{ flex: "1 1 180px" }}
                  aria-label={fillText(t.topicEditor.structure, { 1: index + 1 })}
                  placeholder={t.topicEditor.structureHint}
                  value={item.grammar_structure}
                  onChange={(e) => patch({ grammar: form.grammar.map((g, i) => (i === index ? { ...g, grammar_structure: e.target.value } : g)) })}
                />
                <textarea
                  style={{ flex: "2 1 240px" }}
                  rows={2}
                  aria-label={fillText(t.topicEditor.explanation, { 1: index + 1 })}
                  placeholder={t.topicEditor.explanationHint}
                  value={item.explanation}
                  onChange={(e) => patch({ grammar: form.grammar.map((g, i) => (i === index ? { ...g, explanation: e.target.value } : g)) })}
                />
                <button
                  className="ghost-button small"
                  type="button"
                  aria-label={fillText(t.topicEditor.removeGrammar, { 1: index + 1 })}
                  onClick={() => patch({ grammar: form.grammar.filter((_, i) => i !== index) })}
                >
                  <Trash2 size={14} aria-hidden="true" />
                </button>
              </div>
              <textarea
                aria-label={fillText(t.topicEditor.examples, { 1: index + 1 })}
                placeholder={t.topicEditor.examplesHint}
                rows={2}
                value={item.examples.join("\n")}
                onChange={(e) => patch({ grammar: form.grammar.map((g, i) => (i === index ? { ...g, examples: e.target.value.split("\n") } : g)) })}
              />
            </div>
          ))}
          <div>
            <button className="ghost-button small" type="button" onClick={() => patch({ grammar: [...form.grammar, emptyGrammar()] })}>
              <Plus size={14} aria-hidden="true" /> {t.topicEditor.addGrammar}
            </button>
          </div>
        </div>
      </details>

      {(check.errors.length > 0 || check.warnings.length > 0) && (
        <div className="panel-inner" aria-label={t.topicEditor.beforeSave}>
          {check.errors.map((message) => <div key={message} className="form-error">{message}</div>)}
          {check.warnings.map((message) => <div key={message} className="form-hint">{message}</div>)}
        </div>
      )}

      <div className="inline-actions" style={{ justifyContent: "flex-end" }}>
        <button className="ghost-button" type="button" onClick={onCancel}>{t.topicEditor.cancel}</button>
        <button className="primary-button" type="submit" disabled={saving || drafting}>
          {saving ? t.common.saving : mode === "edit" ? t.adminPages.topicsUpdate : t.adminPages.topicsSave}
        </button>
      </div>
    </form>
  );
};
