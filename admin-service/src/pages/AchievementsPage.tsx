import { BulkBar, useRowSelection } from "../components/BulkActions";
import { describeDeletionError, fillText } from "../lib/deletion";
import { useConfirm } from "../components/ConfirmDialog";
import { Dialog } from "../components/Dialog";
import React, { useEffect, useState, useRef } from "react";
import { DataTable } from "../components/DataTable";
import { SectionHeader } from "../components/SectionHeader";
import { EmptyState } from "../components/EmptyState";
import { StatCard } from "../components/StatCard";
import { StatusPill } from "../components/StatusPill";
import {
  listAchievements,
  createAchievement,
  updateAchievement,
  deleteAchievement,
  uploadBadgeImage,
  type AchievementItem,
} from "../lib/adminApi";
import { ENV } from "../lib/env";
import { ColorField } from "../components/ColorField";
import { formatAdminDate, matchesDateRange } from "../lib/dateFilter";
import { useI18n } from "../lib/i18n";

import {
  BADGE_CATEGORIES, TRACKED_BADGE_CONDITIONS, badgeFileError, suggestBadgeFromFilename,
  type BadgeSuggestion,
} from "../lib/badgeSuggestions";

const CATEGORIES = BADGE_CATEGORIES;
const RARITIES = ["common", "rare", "epic", "legendary"];
const TRACKED_CONDITION_TYPES = TRACKED_BADGE_CONDITIONS;

// _get_user_stats() hardcodes these to 0 (no route records the underlying
// event yet — lesson category tags, time-of-day, "helped another learner",
// etc.), and "comeback" is a dead `lambda: False`. An achievement created
// with one of these can never unlock. Keep them selectable (deleting the
// option would strand any existing achievement already using one), but
// label them so a new one isn't created by accident — see
// backend-service/app/services/achievement_checker_service.py.
const UNTRACKED_CONDITION_TYPES = [
  "study_time_night", "study_time_morning", "speed_lesson",
  "grammar_mastered", "culture_lesson", "writing_complete", "listening_complete",
  "social_interaction", "chat_complete", "help_others", "comeback",
];

const rarityColor: Record<string, "info" | "success" | "warning" | "danger"> = {
  common: "info",
  rare: "success",
  epic: "warning",
  legendary: "danger",
};

type BadgeSource = {
  name?: string | null;
  slug?: string | null;
  badge_icon?: string | null;
  badge_color?: string | null;
};

const BACKEND_BASE = ENV.backendUrl.replace("/api/v1", "");
const CDN_BASE = "https://cdn.jsdelivr.net/gh/InfinityZero3000/LexiLingo@main/flutter-app/assets/badges";

const BADGE_ASSET_BY_SLUG: Record<string, string> = {
  first_steps: "common-lesson.png",
  dedicated_learner: "common-lesson.png",
  knowledge_seeker: "rare-lesson.png",
  scholar: "epic-lesson.png",
  professor: "legendary-lesson.png",
  getting_started: "streak3.png",
  week_warrior: "streak7.png",
  two_weeks_strong: "streak30.png",
  month_master: "streak30.png",
  quarterly_champion: "streak90.png",
  year_legend: "streak365.png",
  word_collector: "common-vocabulary.png",
  vocab_builder: "rare-vocabulary.png",
  vocab_master: "epic-vocabulary.png",
  walking_dictionary: "legendary-vocabulary.png",
  perfectionist: "100%.png",
  first_perfect_score: "first-perfect.png",
  accuracy_master: "perfect-10.png",
  flawless: "perfect-50.png",
  quiz_champion: "quiz-champion.png",
  course_explorer: "course-graduate.png",
  course_champion: "course-master.png",
  voice_beginner: "voice-starter.png",
  voice_talent: "voice-pro.png",
  pronunciation_master: "pronunciation-pro.png",
  level_25: "lv25.png",
  level_50: "lv50.png",
  level_100: "lv100.png",
  level_150: "lv150.png",
  level_200: "lv200.png",
  level_300: "lv300.png",
  level_500: "lv500.png",
  night_owl: "moon.png",
  early_bird: "early-bird.png",
  speed_demon: "speed-demon.png",
  grammar_guardian: "grammar-guardian.png",
  culture_explorer: "culture-explorer.png",
  writing_wizard: "writing-wizard.png",
  listening_legend: "listening-legend.png",
  social_butterfly: "social-butterfly.png",
  conversation_champion: "conversation-champion.png",
  feedback_friend: "feedback-friend.png",
  challenge_crusher: "challenge-crusher.png",
  milestone_maker: "milestone-maker.png",
  comeback_king: "comeback-king.png",
};

const isBadgeFilename = (value: string) => /\.(png|jpe?g|webp)$/i.test(value);

const badgeCdnUrl = (filename: string) =>
  `${CDN_BASE}/${encodeURIComponent(filename).replace(/%2F/g, "/")}`;

const safeDecode = (value: string) => {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
};

export const badgeImgUrl = (badge: BadgeSource) => {
  const icon = badge.badge_icon?.trim();
  const mappedFile = badge.slug ? BADGE_ASSET_BY_SLUG[badge.slug.toLowerCase()] : null;

  if (!icon) return mappedFile ? badgeCdnUrl(mappedFile) : null;

  if (icon.includes("/assets/badges/")) {
    const filename = safeDecode(icon.split("/assets/badges/").pop() || "");
    return isBadgeFilename(filename) ? badgeCdnUrl(filename) : mappedFile ? badgeCdnUrl(mappedFile) : null;
  }

  if (icon.startsWith("http")) return icon;
  if (icon.startsWith("/static") || icon.startsWith("/media")) return `${BACKEND_BASE}${icon}`;
  if (isBadgeFilename(icon)) return badgeCdnUrl(icon);
  if (mappedFile) return badgeCdnUrl(mappedFile);
  return null;
};

const BadgeFallback = ({ badge, size }: { badge: BadgeSource; size: number }) => (
  <div style={{
    width: size, height: size, background: badge.badge_color || "var(--accent, #FF4D00)",
    borderRadius: 12, display: "flex", alignItems: "center", justifyContent: "center",
    fontSize: size <= 44 ? 11 : 12, color: "#fff", fontWeight: 700,
  }}>
    {(badge.name || "BD").substring(0, 2).toUpperCase()}
  </div>
);

const BadgeImage = ({ badge, size = 44 }: { badge: BadgeSource; size?: number }) => {
  const [retryCount, setRetryCount] = useState(0);
  const [permanentFail, setPermanentFail] = useState(false);
  const [visible, setVisible] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "80px" }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const imgUrl = badgeImgUrl(badge);
  // Append ?r=N to bust cache / force HTTP/2 retry after QUIC failure
  const resolvedUrl = imgUrl && retryCount > 0 ? `${imgUrl}?r=${retryCount}` : imgUrl;
  const showFallback = !resolvedUrl || permanentFail;

  const handleError = () => {
    if (retryCount < 2) {
      // Retry up to 2 times with a short delay (avoids hammering CDN)
      setTimeout(() => setRetryCount((n) => n + 1), 800 * (retryCount + 1));
    } else {
      setPermanentFail(true);
    }
  };

  return (
    <div ref={containerRef} style={{ width: size, height: size, flexShrink: 0 }}>
      {showFallback ? (
        <BadgeFallback badge={badge} size={size} />
      ) : visible ? (
        <img
          key={retryCount}
          src={resolvedUrl!}
          alt=""
          loading="lazy"
          onError={handleError}
          style={{
            width: size, height: size, objectFit: "contain", borderRadius: 12,
            background: "var(--panel-soft-2, #f8fafc)", padding: 4, display: "block",
          }}
        />
      ) : (
        <div style={{
          width: size, height: size, background: "var(--panel-soft-2, #f8fafc)",
          borderRadius: 12, opacity: 0.4,
        }} />
      )}
    </div>
  );
};

const BADGE_COLOR_PRESETS = ["#16A34A", "#137FEC", "#FF4D00", "#F59E0B", "#7C3AED", "#00897B", "#E91E63", "#EF4444"];

export const AchievementsPage = () => {
  const { t, locale } = useI18n();
  const confirm = useConfirm();
  const [items, setItems] = useState<AchievementItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const [rarityFilter, setRarityFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  // Form
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const uploadVersion = useRef(0);
  const uploadingRef = useRef(false);
  const editedFields = useRef(new Set<string>());
  const [uploadedFilename, setUploadedFilename] = useState("");
  const [suggestion, setSuggestion] = useState<ReturnType<typeof suggestBadgeFromFilename> | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [form, setForm] = useState({
    slug: "",
    name: "",
    description: "",
    badge_icon: "",
    badge_color: "#FF4D00",
    condition_type: "lesson_complete",
    condition_value: 1,
    category: "lessons",
    rarity: "common",
    xp_reward: 0,
    gems_reward: 0,
    is_hidden: false,
  });

  const invalidateUpload = () => {
    uploadVersion.current += 1;
    uploadingRef.current = false;
    setUploading(false);
  };
  const closeForm = () => {
    if (saving) return;
    invalidateUpload();
    setShowForm(false);
  };
  useEffect(() => () => { uploadVersion.current += 1; }, []);

  const changeField = <K extends keyof typeof form>(key: K, value: typeof form[K]) => {
    editedFields.current.add(key);
    setForm(f => ({ ...f, [key]: value }));
  };

  const resetForm = () => {
    invalidateUpload();
    editedFields.current.clear();
    setUploadedFilename("");
    setSuggestion(null);
    setUploadError(null);
    setError(null);
    setForm({
      slug: "", name: "", description: "", badge_icon: "", badge_color: "#FF4D00",
      condition_type: "lesson_complete", condition_value: 1,
      category: "lessons", rarity: "common", xp_reward: 0, gems_reward: 0, is_hidden: false,
    });
    setEditingId(null);
  };

  const loadItems = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listAchievements();
      setItems(res.data || []);
    } catch (err: any) {
      setError(err?.message || t.achievements.loadFailed);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void loadItems(); }, []);

  const handleEdit = (item: AchievementItem, imageUrl?: string) => {
    invalidateUpload();
    editedFields.current.clear();
    setSuggestion(null);
    setUploadedFilename("");
    setUploadError(null);
    setError(null);
    setEditingId(item.id);
    setForm({
      slug: item.slug || "",
      name: item.name,
      description: item.description,
      badge_icon: imageUrl ?? item.badge_icon ?? "",
      badge_color: item.badge_color || "#FF4D00",
      condition_type: item.condition_type,
      condition_value: item.condition_value ?? 1,
      category: item.category,
      rarity: item.rarity,
      xp_reward: item.xp_reward,
      gems_reward: item.gems_reward,
      is_hidden: item.is_hidden,
    });
    setShowForm(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (saving || uploadingRef.current) return;
    if (!form.condition_type) {
      setUploadError(t.achievements.chooseCondition);
      return;
    }
    if (items.some(item => item.id !== editingId && form.slug && item.slug === form.slug)) {
      setUploadError(t.achievements.duplicateSlug);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const payload = { ...form, slug: form.slug.trim() || undefined };
      if (editingId) {
        await updateAchievement(editingId, payload);
      } else {
        await createAchievement(payload);
      }
      resetForm();
      setShowForm(false);
      await loadItems();
    } catch (err: any) {
      setUploadError(err?.message || t.common.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (row: AchievementItem) => {
    const message = fillText(t.deletion.one, { name: row.name });
    if (!(await confirm({ message, confirmLabel: t.common.delete, danger: true }))) return;
    try {
      await deleteAchievement(row.id);
      await loadItems();
    } catch (err) {
      setError(describeDeletionError(err, t));
    }
  };

  const applySuggestion = (fields: BadgeSuggestion, overwrite = false) => {
    setForm(current => {
      const next = { ...current };
      for (const key of Object.keys(fields) as (keyof BadgeSuggestion)[]) {
        if (overwrite || !editedFields.current.has(key)) Object.assign(next, { [key]: fields[key] });
      }
      return next;
    });
  };

  const uploadFile = async (file?: File) => {
    if (!file || uploadingRef.current || saving) return;
    const validationError = badgeFileError(file);
    if (validationError) {
      setUploadError(validationError === "size" ? t.achievements.fileTooLarge
        : validationError === "empty" ? t.achievements.emptyFile : t.achievements.invalidFileType);
      return;
    }
    const version = ++uploadVersion.current;
    uploadingRef.current = true;
    setUploading(true);
    setUploadError(null);
    try {
      const res = await uploadBadgeImage(file);
      if (version !== uploadVersion.current) return;
      if (!res.data?.url) throw new Error(t.achievements.uploadFailed);
      const inferred = suggestBadgeFromFilename(file.name);
      setSuggestion(inferred);
      setUploadedFilename(file.name);
      setForm(current => ({ ...current, badge_icon: res.data!.url }));
      if (!editingId) applySuggestion(inferred.fields);
    } catch (err: unknown) {
      if (version === uploadVersion.current) {
        setUploadError(err instanceof Error ? err.message : t.achievements.uploadFailed);
      }
    } finally {
      if (version === uploadVersion.current) {
        uploadingRef.current = false;
        setUploading(false);
      }
    }
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    void uploadFile(file);
  };

  const existingMatches = suggestion ? items.filter(item => item.id !== editingId && (
    suggestion.candidates.some(candidate => candidate.slug === item.slug || candidate.name.toLowerCase() === item.name.toLowerCase()) ||
    item.slug === suggestion.fields.slug
  )) : [];

  const needle = search.trim().toLowerCase();
  const filtered = items.filter((a) => {
    if (filter && a.category !== filter) return false;
    if (rarityFilter && a.rarity !== rarityFilter) return false;
    if (!matchesDateRange(a.created_at, dateFrom, dateTo)) return false;
    if (!needle) return true;
    return (
      a.name.toLowerCase().includes(needle) ||
      (a.description || "").toLowerCase().includes(needle) ||
      (a.slug || "").toLowerCase().includes(needle)
    );
  });
  const hasFilters = Boolean(search || filter || rarityFilter || dateFrom || dateTo);
  const selection = useRowSelection(filtered, (row) => row.id, (row) => row.name);

  // Group counts
  const categoryCounts: Record<string, number> = {};
  items.forEach((a) => { categoryCounts[a.category] = (categoryCounts[a.category] || 0) + 1; });
  const totalXpReward = items.reduce((sum, a) => sum + (a.xp_reward || 0), 0);
  const totalGemsReward = items.reduce((sum, a) => sum + (a.gems_reward || 0), 0);

  return (
    <div className="stack">
      <SectionHeader
        title={t.achievements.title}
        description={`${items.length} ${t.achievements.description}`}
        action={
          <button
            className="primary-button small"
            style={{ borderRadius: 9999 }}
            onClick={() => { resetForm(); setShowForm(true); }}
          >
            {t.achievements.createAchievement}
          </button>
        }
      />

      {error && <div className="form-error">{error}</div>}
      <BulkBar
        selection={selection}
        onDone={loadItems}
        actions={[
          { label: t.common.delete, consequence: t.deletion.permanent, danger: true, run: (row) => deleteAchievement(row.id) },
        ]}
      />

      <div className="card-grid">
        <StatCard label={t.achievements.title} value={items.length.toLocaleString()} variant="blue" />
        <StatCard label={t.achievements.category} value={String(Object.keys(categoryCounts).length)} accent="teal" />
        <StatCard label="XP" value={totalXpReward.toLocaleString()} accent="ink" />
        <StatCard label="Gems" value={totalGemsReward.toLocaleString()} accent="teal" />
      </div>

      <div className="panel filter-panel">
        <div className="filter-bar">
          <input
            className="search-input"
            style={{ maxWidth: 260 }}
            placeholder={t.achievements.searchPlaceholder}
            aria-label={t.achievements.searchPlaceholder}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className="filter-select"
            aria-label={t.achievements.category}
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="">{t.achievements.allCategories} ({items.length})</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>{c} ({categoryCounts[c] || 0})</option>
            ))}
          </select>
          <select
            className="filter-select"
            aria-label={t.achievements.rarity}
            value={rarityFilter}
            onChange={(e) => setRarityFilter(e.target.value)}
          >
            <option value="">{t.achievements.allRarities}</option>
            {RARITIES.map((r) => (
              <option key={r} value={r}>{r}</option>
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
                setFilter("");
                setRarityFilter("");
                setDateFrom("");
                setDateTo("");
              }}
            >
              {t.common.clearFilters}
            </button>
          )}
        </div>
      </div>

      <div className="panel" style={{ borderRadius: 20 }}>
        {loading ? (
          <div className="loading">{t.common.loading}</div>
        ) : filtered.length === 0 ? (
          <EmptyState title={t.achievements.noAchievements} description={t.achievements.noAchievementsDesc} />
        ) : (
          <DataTable
            columns={[
              selection.column,
              {
                header: "Badge",
                render: (row) => <BadgeImage key={badgeImgUrl(row) ?? row.id} badge={row} />,
                align: "center",
              },
              {
                header: "Achievement",
                sortValue: (row) => row.name,
                render: (row) => (
                  <div>
                    <div className="table-title">{row.name}</div>
                    <div className="table-sub">{row.description}</div>
                    {row.slug && <div className="table-sub" style={{ opacity: 0.6, fontSize: 11 }}>{row.slug}</div>}
                  </div>
                ),
              },
              {
                header: t.achievements.category,
                sortValue: (row) => row.category,
                render: (row) => (
                  <span
                    className="table-meta"
                    style={{
                      background: "var(--panel-soft-2, #f1f5f9)",
                      borderRadius: 9999,
                      padding: "3px 10px",
                      display: "inline-block",
                    }}
                  >
                    {row.category}
                  </span>
                ),
                align: "center",
              },
              {
                header: t.achievements.rarity,
                sortValue: (row) => row.rarity,
                render: (row) => (
                  <StatusPill tone={rarityColor[row.rarity] || "info"} label={row.rarity} />
                ),
                align: "center",
              },
              {
                header: t.achievements.condition,
                render: (row) => (
                  <span
                    className="table-meta"
                    style={{
                      background: "var(--panel-soft-2, #f1f5f9)",
                      borderRadius: 9999,
                      padding: "3px 10px",
                      display: "inline-block",
                    }}
                  >
                    {row.condition_type} &ge; {row.condition_value}
                  </span>
                ),
              },
              {
                header: t.achievements.reward,
                render: (row) => (
                  <div style={{ display: "inline-flex", gap: 6, justifyContent: "flex-end", flexWrap: "wrap" }}>
                    {row.xp_reward > 0 && (
                      <span
                        className="table-meta"
                        style={{
                          background: "rgba(255, 77, 0, 0.1)",
                          color: "var(--accent, #FF4D00)",
                          borderRadius: 9999,
                          padding: "3px 10px",
                          fontWeight: 600,
                        }}
                      >
                        {row.xp_reward} XP
                      </span>
                    )}
                    {row.gems_reward > 0 && (
                      <span
                        className="table-meta"
                        style={{
                          background: "rgba(255, 122, 0, 0.12)",
                          color: "var(--accent-2, #FF7A00)",
                          borderRadius: 9999,
                          padding: "3px 10px",
                          fontWeight: 600,
                        }}
                      >
                        {row.gems_reward} Gems
                      </span>
                    )}
                    {row.xp_reward === 0 && row.gems_reward === 0 && (
                      <span className="table-meta">{"\u2014"}</span>
                    )}
                  </div>
                ),
                align: "right",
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
                header: "",
                render: (row) => (
                  <div className="table-actions">
                    <button className="ghost-button small" style={{ borderRadius: 9999 }} onClick={() => handleEdit(row)}>
                      {t.common.edit}
                    </button>
                    <button className="ghost-button small danger" style={{ borderRadius: 9999 }} onClick={() => handleDelete(row)}>
                      {t.common.delete}
                    </button>
                  </div>
                ),
                align: "right",
              },
            ]}
            rows={filtered}
          />
        )}
      </div>

      {/* Create/Edit Modal */}
      {showForm && (
        <Dialog onClose={closeForm} maxWidth={720}>
          <h3>{editingId ? t.achievements.editAchievement : t.achievements.createNew}</h3>
          <form className="form" onSubmit={handleSave}>
            <fieldset
              className="form"
              style={{ minWidth: 0, borderColor: "var(--line)", borderRadius: "var(--radius-inner)" }}
              disabled={uploading || saving}
              onDragOver={event => event.preventDefault()}
              onDrop={event => {
                event.preventDefault();
                if (event.dataTransfer.files.length !== 1) {
                  setUploadError(t.achievements.oneFileOnly);
                  return;
                }
                void uploadFile(event.dataTransfer.files[0]);
              }}
            >
              <legend>{t.achievements.uploadTitle}</legend>
              <p className="table-sub">{editingId ? t.achievements.uploadEditHint : t.achievements.uploadHint}</p>
              <label>
                {t.achievements.chooseImage}
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={handleFileUpload}
                  aria-describedby="badge-upload-help"
                />
              </label>
              <small id="badge-upload-help">{t.achievements.uploadHelp}</small>
              {uploading && <p role="status">{t.achievements.uploadingImage}</p>}
              {uploadedFilename && <p className="table-sub" style={{ overflowWrap: "anywhere" }}>{uploadedFilename}</p>}
              {form.badge_icon && <BadgeImage key={form.badge_icon} badge={form} size={64} />}
            </fieldset>
            {uploadError && <p className="form-error" role="alert">{uploadError}</p>}
            {suggestion && (
              <section className="form" aria-label={t.achievements.filenameSuggestions}>
                <p role="status">
                  {t.achievements.filenameSuggestions}: {suggestion.fields.name} · {suggestion.fields.category} · {suggestion.fields.rarity}
                </p>
                {(!suggestion.recognized || UNTRACKED_CONDITION_TYPES.includes(suggestion.fields.condition_type)) && (
                  <p className="table-sub">{t.achievements.reviewCondition}</p>
                )}
                <button type="button" className="ghost-button small" disabled={uploading || saving}
                  onClick={() => applySuggestion(suggestion.fields, true)}>
                  {t.achievements.applySuggestions}
                </button>
                {existingMatches.length > 0 && <p className="table-sub">{t.achievements.existingBadgeHint}</p>}
                {existingMatches.map(item => (
                  <button key={item.id} type="button" className="ghost-button small" disabled={uploading || saving}
                    onClick={() => handleEdit(item, form.badge_icon)}>
                    {t.achievements.replaceExisting}: {item.name}
                  </button>
                ))}
              </section>
            )}
            <fieldset className="form" disabled={saving} style={{ minWidth: 0, borderColor: "var(--line)", borderRadius: "var(--radius-inner)" }}>
            <legend>{t.achievements.detailsTitle}</legend>
            <label>
              {t.achievements.slugLabel}
              <input value={form.slug} maxLength={100} pattern="[a-z0-9]+(?:_[a-z0-9]+)*"
                onChange={e => changeField("slug", e.target.value)} />
              <small>{t.achievements.slugHelp}</small>
            </label>

            <label>
              {t.achievements.nameRequired}
              <input maxLength={100} value={form.name} onChange={(e) => changeField("name", e.target.value)} required />
            </label>
            <label>
              {t.achievements.descriptionRequired}
              <textarea rows={2} value={form.description} onChange={(e) => changeField("description", e.target.value)} required />
            </label>

            <label>
              {t.achievements.badgeIcon}
              <input value={form.badge_icon} maxLength={500} onChange={e => changeField("badge_icon", e.target.value)}
                placeholder="/media/badges/image.png" />
            </label>
            <div className="form-row">
              <label>
                {t.achievements.badgeColor}
                <ColorField
                  value={form.badge_color}
                  onChange={(hex) => changeField("badge_color", hex)}
                  presets={BADGE_COLOR_PRESETS}
                  fallback="#FF4D00"
                />
              </label>
            </div>

            <div className="form-row">
              <label>
                {t.achievements.conditionRequired}
                <select required value={form.condition_type} onChange={(e) => changeField("condition_type", e.target.value)}>
                  <option value="">{t.achievements.chooseCondition}</option>
                  {form.condition_type && ![...TRACKED_CONDITION_TYPES, ...UNTRACKED_CONDITION_TYPES].includes(form.condition_type) && (
                    <option value={form.condition_type}>{form.condition_type}</option>
                  )}
                  <optgroup label={t.achievements.conditionTrackedGroup}>
                    {TRACKED_CONDITION_TYPES.map((ct) => <option key={ct} value={ct}>{ct}</option>)}
                  </optgroup>
                  <optgroup label={t.achievements.conditionUntrackedGroup}>
                    {UNTRACKED_CONDITION_TYPES.map((ct) => <option key={ct} value={ct}>{ct}</option>)}
                  </optgroup>
                </select>
              </label>
              <label>
                {t.achievements.conditionValueLabel}
                <input type="number" min={1} value={form.condition_value} onChange={(e) => changeField("condition_value", Number(e.target.value))} />
              </label>
            </div>
            <div className="form-row">
              <label>
                {t.achievements.categoryLabel}
                <select value={form.category} onChange={(e) => changeField("category", e.target.value)}>
                  {!CATEGORIES.includes(form.category) && <option value={form.category}>{form.category}</option>}
                  {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
              </label>
              <label>
                {t.achievements.rarityLabel}
                <select value={form.rarity} onChange={(e) => changeField("rarity", e.target.value)}>
                  {RARITIES.map((r) => <option key={r} value={r}>{r}</option>)}
                </select>
              </label>
            </div>
            <div className="form-row">
              <label>
                {t.achievements.xpRewardLabel}
                <input type="number" min={0} value={form.xp_reward} onChange={(e) => changeField("xp_reward", Number(e.target.value))} />
              </label>
              <label>
                {t.achievements.gemsRewardLabel}
                <input type="number" min={0} value={form.gems_reward} onChange={(e) => changeField("gems_reward", Number(e.target.value))} />
              </label>
            </div>
            <label className="checkbox">
              <input
                type="checkbox"
                checked={form.is_hidden}
                onChange={(e) => changeField("is_hidden", e.target.checked)}
              />
              <span>{t.achievements.hiddenUntilUnlocked}</span>
            </label>
            </fieldset>
            <div className="table-actions">
              <button className="ghost-button" type="button" style={{ borderRadius: 9999 }} onClick={closeForm} disabled={saving}>
                {t.common.cancel}
              </button>
              <button className="primary-button" type="submit" style={{ borderRadius: 9999 }} disabled={saving || uploading || !form.condition_type}>
                {saving ? t.common.saving : editingId ? t.common.update : t.common.create}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </div>
  );
};
