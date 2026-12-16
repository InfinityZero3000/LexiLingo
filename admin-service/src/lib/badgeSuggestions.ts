import { BADGE_PRESETS } from "./badgePresets";

export type BadgeSuggestion = {
  slug: string;
  name: string;
  description: string;
  category: string;
  rarity: string;
  badge_color: string;
  condition_type: string;
  condition_value: number;
  is_hidden: boolean;
};

export const TRACKED_BADGE_CONDITIONS = [
  "lesson_complete", "reach_streak", "vocab_mastered", "vocab_reviewed", "xp_earned",
  "perfect_score", "first_perfect", "quiz_complete", "course_complete", "voice_practice",
  "numeric_level", "daily_challenge_complete", "game_complete",
  "news_quiz", "chapter_quiz", "mistake_reviewed", "podcast_content", "video_content",
  "ielts_attempt", "certified_level", "study_in_window",
];

export const BADGE_CATEGORIES = [
  "lessons", "streak", "vocabulary", "xp", "quiz", "course", "voice", "level",
  "special", "skill", "social", "milestone", "games", "news", "reading",
  "podcast", "video", "ielts", "cefr", "event",
];

const lookup = <T>(map: Record<string, T>, key: string): T | undefined =>
  Object.prototype.hasOwnProperty.call(map, key) ? map[key] : undefined;

const tierRarity = { starter: "common", adept: "rare", explorer: "rare", keeper: "rare", regular: "rare", scholar: "epic", champion: "epic", legend: "legendary" };

/** Infer editable metadata from the original filename, before the upload renames it. */
export function suggestBadgeFromFilename(filename: string): {
  fields: BadgeSuggestion;
  candidates: BadgeSuggestion[];
  recognized: boolean;
} {
  const stem = filename.split(/[\\/]/).pop()!
    .replace(/\.(png|jpe?g|webp)$/i, "")
    .replace(/\s*\(\d+\)$/, "")
    .replace(/[_ -]\d{2,4}x\d{2,4}$/i, "")
    .normalize("NFC").trim();
  const key = stem.toLowerCase().replace(/^badge[-_\s]+/, "").replace(/[\s_]+/g, "-");
  const tokens = key.split("-").filter(Boolean);
  const explicitRarity = tokens.find(t => ["common", "rare", "epic", "legendary"].includes(t));
  let candidates = BADGE_PRESETS.filter(p => p.filename.replace(/\.png$/, "") === key || p.slug.replace(/_/g, "-") === key);
  const streak = key.match(/^streak-?(\d+)(?:-?days?)?(?:-(common|rare|epic|legendary))?$/);
  if (streak) {
    candidates = BADGE_PRESETS.filter(p => p.condition_type === "reach_streak" && p.condition_value === Number(streak[1]));
  }
  if (!candidates.length && explicitRarity && tokens.some(t => ["lesson", "vocabulary"].includes(t))) {
    const subject = tokens.includes("lesson") ? "lesson" : "vocabulary";
    candidates = BADGE_PRESETS.filter(p => p.filename === `${explicitRarity}-${subject}.png`);
  }
  if (candidates.length) {
    const { filename: _, ...fields } = candidates[0];
    return { fields: { ...fields, ...(explicitRarity ? { rarity: explicitRarity } : {}) }, candidates, recognized: true };
  }

  const title = stem.replace(/^badge[-_\s]+/i, "").replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim()
    .split(" ").map(word => /^(xp|cefr|ielts)$/i.test(word) ? word.toUpperCase() : word.charAt(0).toUpperCase() + word.slice(1)).join(" ");
  const slug = key.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d")
    .replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 100).replace(/_$/, "");
  let fields: BadgeSuggestion = {
    slug, name: title.slice(0, 100), description: title,
    category: "special", rarity: explicitRarity ?? "common", badge_color: "#137FEC",
    condition_type: "", condition_value: 1, is_hidden: true,
  };
  const family = tokens[0];
  const tier = tokens[tokens.length - 1] as keyof typeof tierRarity;
  const gameCount = lookup({ starter: 1, adept: 25, champion: 100 }, tier);
  const reviewCount = lookup({ starter: 10, keeper: 100 }, tier);
  if (family === "game" && gameCount) {
    fields = { ...fields, category: "games", condition_type: "game_complete", condition_value: gameCount,
      description: `Complete ${gameCount} eligible games.`, is_hidden: false };
  } else if (family === "review" && reviewCount) {
    fields = { ...fields, category: "vocabulary", condition_type: "vocab_reviewed", condition_value: reviewCount,
      description: `Review ${reviewCount} different vocabulary words.`, is_hidden: false };
  } else {
    const categories: Record<string, string> = { news: "news", reading: "reading", mistake: "milestone", podcast: "podcast", video: "video", ielts: "ielts", cefr: "cefr", event: "event", pronunciation: "voice" };
    const category = lookup(categories, family);
    if (category) fields.category = category;
  }
  fields.rarity = explicitRarity ?? lookup(tierRarity, tier) ?? "common";
  return { fields, candidates: [], recognized: Boolean(fields.condition_type) };
}

export const MAX_BADGE_UPLOAD_BYTES = 2 * 1024 * 1024;

/** Early feedback only; the upload endpoint remains responsible for validating image bytes. */
export function badgeFileError(file: Pick<File, "name" | "type" | "size">): "type" | "size" | "empty" | null {
  if (!file.size) return "empty";
  if (file.size > MAX_BADGE_UPLOAD_BYTES) return "size";
  const extension = file.name.match(/\.(png|jpe?g|webp)$/i)?.[1].toLowerCase();
  const mime = extension === "jpg" || extension === "jpeg" ? "image/jpeg" : `image/${extension}`;
  if (!extension || (file.type && file.type !== mime)) return "type";
  return null;
}
