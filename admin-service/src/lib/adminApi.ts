import { apiFetch } from "./api";
import type { LessonProvenance, PublishReadiness } from "./contentEvidence";
import { ENV } from "./env";
import type { IeltsPassageProvenance } from "./ieltsProvenance";
import exerciseTypesContract from "../../../contracts/content-agent/exercise-types-v1.json";

export type AdminResponse<T> = {
  success: boolean;
  message?: string;
  data?: T;
  error?: string;
};

const asAdminResponse = <T>(payload: T | AdminResponse<T>): AdminResponse<T> => {
  if (
    payload &&
    typeof payload === "object" &&
    ("success" in payload || "data" in payload || "error" in payload)
  ) {
    return payload as AdminResponse<T>;
  }

  return {
    success: true,
    data: payload as T,
  };
};

// ============================================================================
// Topic Chat Management (AI Service Admin)
// ============================================================================

export type TopicDifficulty = "A1" | "A2" | "B1" | "B2" | "C1" | "C2";

export type TopicSource = "custom" | "builtin";

export type TopicItem = {
  story_id: string;
  title: { en: string; vi: string };
  difficulty_level: TopicDifficulty;
  category: string;
  estimated_minutes: number;
  icon_key?: string | null;
  suggested_prompts?: string[];
  tags?: string[];
  /** custom = saved from this panel; builtin = bundled with the service, read-only. */
  source?: TopicSource;
  created_at?: string | null;
  updated_at?: string | null;
};

export type TopicsAdminPayload = {
  topics: TopicItem[];
  total: number;
};

/** Extra keys (collocations, common_error, ...) ride along untouched. */
export type TopicVocabulary = {
  term: string;
  definition: string;
  example_in_story: string;
  part_of_speech?: string;
  [extra: string]: unknown;
};

export type TopicGrammar = {
  grammar_structure: string;
  explanation: string;
  usage_in_story?: string;
  examples: string[];
  [extra: string]: unknown;
};

export type TopicPersona = {
  name: string;
  role: string;
  personality: string;
  speaking_style: string;
  background: string;
};

export type TopicContext = { setting: string; scenario: string; objectives: string[] };

export type TopicFull = TopicItem & {
  role_persona?: TopicPersona | null;
  context_description?: TopicContext | null;
  conversation_flow?: { opening_prompt: string; checkpoints?: string[] } | null;
  vocabulary_list?: TopicVocabulary[];
  grammar_points?: TopicGrammar[];
};

export type TopicMeta = {
  category: string;
  icon_key: string;
  /** "low" = no clue or a tie between two icons: the admin should check it. */
  confidence: "high" | "low";
  matched: string[];
};

export type TopicDraft = {
  title_vi: string;
  category: string;
  icon_key: string;
  difficulty_level: TopicDifficulty;
  estimated_minutes: number;
  role_persona: TopicPersona;
  context_description: TopicContext;
  opening_prompt: string;
  suggested_prompts: string[];
  vocabulary_list: TopicVocabulary[];
  grammar_points: TopicGrammar[];
};

export const listTopicStoriesAdmin = async () =>
  apiFetch<AdminResponse<TopicsAdminPayload>>(`${ENV.aiAdminUrl}/topics?limit=300`);

export const getTopicStoryAdmin = async (storyId: string) =>
  apiFetch<AdminResponse<TopicFull>>(`${ENV.aiAdminUrl}/topics/${encodeURIComponent(storyId)}`);

export const suggestTopicMetaAdmin = async (title: string, tags: string[] = []) =>
  apiFetch<AdminResponse<TopicMeta>>(`${ENV.aiAdminUrl}/topics/suggest-meta`, {
    method: "POST",
    body: JSON.stringify({ title, tags }),
  });

/** AI draft for the admin to review; nothing is saved. Can take up to ~40 s. */
export const draftTopicStoryAdmin = async (payload: {
  title_en: string;
  difficulty_level: TopicDifficulty;
  category?: string;
  notes?: string;
}) =>
  apiFetch<AdminResponse<{ draft: TopicDraft; warnings: string[] }>>(`${ENV.aiAdminUrl}/topics/draft`, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export type TopicSavePayload = {
  story_id?: string;
  title: { en: string; vi: string };
  difficulty_level: TopicDifficulty;
  category: string;
  estimated_minutes: number;
  icon_key?: string;
  opening_prompt?: string;
  suggested_prompts?: string[];
  tags?: string[];
  is_published?: boolean;
  role_persona?: TopicPersona;
  context_description?: TopicContext;
  vocabulary_list?: TopicVocabulary[];
  grammar_points?: TopicGrammar[];
};

export const createTopicStoryAdmin = async (payload: TopicSavePayload) =>
  apiFetch<AdminResponse<TopicItem>>(`${ENV.aiAdminUrl}/topics`, {
    method: "POST",
    body: JSON.stringify(payload),
  });

// Grammar
export type GrammarItem = {
  id: string;
  title: string;
  level: string;
  topic?: string | null;
  summary?: string | null;
  summary_vi?: string | null;
  content: string;
  examples?: any[] | null;
  tags?: string[] | null;
  is_active: boolean;
  is_published: boolean;
  created_at?: string | null;
  updated_at?: string | null;
};

export type PageQuery = { limit?: number; offset?: number };

export const listGrammar = async ({ limit = 100, offset = 0 }: PageQuery = {}) =>
  apiFetch<AdminResponse<GrammarItem[]>>(`${ENV.backendUrl}/admin/grammar?limit=${limit}&offset=${offset}`);

export const createGrammar = async (payload: Partial<GrammarItem>) =>
  apiFetch<AdminResponse<GrammarItem>>(`${ENV.backendUrl}/admin/grammar`, {
    method: "POST",
    body: JSON.stringify(payload)
  });

export const updateGrammar = async (id: string, payload: Partial<GrammarItem>) =>
  apiFetch<AdminResponse<GrammarItem>>(`${ENV.backendUrl}/admin/grammar/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload)
  });

export const deleteGrammar = async (id: string) =>
  apiFetch<AdminResponse<{ deleted: boolean }>>(`${ENV.backendUrl}/admin/grammar/${id}`, {
    method: "DELETE"
  });

export const bulkImportGrammar = async (file: File) => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ created: number; skipped: number; errors: string[] }>>(
    `${ENV.backendUrl}/admin/grammar/bulk-import`,
    { method: "POST", body: formData }
  );
};

// Questions
export type QuestionItem = {
  id: string;
  prompt: string;
  question_type: string;
  options?: any[] | null;
  answer?: any | null;
  explanation?: string | null;
  difficulty_level: string;
  tags?: string[] | null;
  grammar_id?: string | null;
  is_active: boolean;
  review_state?: QuestionReviewState | null;
  provenance?: QuestionProvenance | null;
  /** Server hash of what the learner sees; an approval must send it back. */
  content_hash?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};

export type QuestionReviewState = "needs_review" | "approved" | "rejected";

/** What the generator recorded about an AI-drafted question; written by the server only. */
export type QuestionProvenance = {
  origin?: string;
  model?: string | null;
  prompt_version?: string | null;
  blueprint?: { level?: string; kind?: string; focus?: string };
  verification?: {
    original_pick?: string | null;
    shuffled_pick?: string | null;
    accepted_options?: string[];
  };
  lint_warnings?: string[];
  edited?: boolean;
  review?: { decision?: string; reason?: string | null; at?: string };
};

export type QuestionFilter = {
  level?: string;
  q?: string;
  question_type?: string;
  review_state?: QuestionReviewState | "human";
  limit?: number;
  offset?: number;
};

export const listQuestions = async (filter: QuestionFilter = {}) => {
  const params = new URLSearchParams({ limit: String(filter.limit ?? 100), offset: String(filter.offset ?? 0) });
  if (filter.level) params.set("level", filter.level);
  if (filter.q) params.set("q", filter.q);
  if (filter.question_type) params.set("question_type", filter.question_type);
  if (filter.review_state) params.set("review_state", filter.review_state);
  return apiFetch<AdminResponse<QuestionItem[]>>(`${ENV.backendUrl}/admin/questions?${params}`);
};

export const createQuestion = async (payload: Partial<QuestionItem>) =>
  apiFetch<AdminResponse<QuestionItem>>(`${ENV.backendUrl}/admin/questions`, {
    method: "POST",
    body: JSON.stringify(payload)
  });

export const updateQuestion = async (id: string, payload: Partial<QuestionItem>) =>
  apiFetch<AdminResponse<QuestionItem>>(`${ENV.backendUrl}/admin/questions/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload)
  });

export const reviewQuestion = async (id: string, payload: { decision: "approve" | "reject"; reason?: string; expected_hash?: string | null }) =>
  apiFetch<AdminResponse<QuestionItem>>(`${ENV.backendUrl}/admin/questions/${id}/review`, {
    method: "POST",
    body: JSON.stringify(payload)
  });

export const deleteQuestion = async (id: string) =>
  apiFetch<AdminResponse<{ deleted: boolean }>>(`${ENV.backendUrl}/admin/questions/${id}`, {
    method: "DELETE"
  });

export const bulkImportQuestions = async (file: File) => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ created: number; skipped: number; errors: string[] }>>(
    `${ENV.backendUrl}/admin/questions/bulk-import`,
    { method: "POST", body: formData }
  );
};

// Test exams
export type TestExam = {
  id: string;
  title: string;
  description?: string | null;
  level: string;
  duration_minutes: number;
  passing_score: number;
  question_ids?: string[] | null;
  is_published: boolean;
  created_at?: string | null;
  updated_at?: string | null;
};

export const listTestExams = async ({ limit = 100, offset = 0 }: PageQuery = {}) =>
  apiFetch<AdminResponse<TestExam[]>>(`${ENV.backendUrl}/admin/test-exams?limit=${limit}&offset=${offset}`);

export const createTestExam = async (payload: Partial<TestExam>) =>
  apiFetch<AdminResponse<TestExam>>(`${ENV.backendUrl}/admin/test-exams`, {
    method: "POST",
    body: JSON.stringify(payload)
  });

export const updateTestExam = async (id: string, payload: Partial<TestExam>) =>
  apiFetch<AdminResponse<TestExam>>(`${ENV.backendUrl}/admin/test-exams/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload)
  });

export const deleteTestExam = async (id: string) =>
  apiFetch<AdminResponse<{ deleted: boolean }>>(`${ENV.backendUrl}/admin/test-exams/${id}`, {
    method: "DELETE"
  });

export const bulkImportTestExams = async (file: File) => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ created: number; skipped: number; errors: string[] }>>(
    `${ENV.backendUrl}/admin/test-exams/bulk-import`,
    { method: "POST", body: formData }
  );
};

// ============================================================================
// Achievement Management
// ============================================================================

export type AchievementItem = {
  id: string;
  slug?: string | null;
  name: string;
  description: string;
  condition_type: string;
  condition_value?: number;
  category: string;
  rarity: string;
  xp_reward: number;
  gems_reward: number;
  is_hidden: boolean;
  badge_icon?: string | null;
  badge_color?: string | null;
  created_at?: string | null;
};

export const listAchievements = async () =>
  apiFetch<AdminResponse<AchievementItem[]>>(`${ENV.backendUrl}/admin/achievements`);

export const createAchievement = async (params: {
  name: string;
  description: string;
  condition_type: string;
  condition_value?: number;
  category?: string;
  rarity?: string;
  xp_reward?: number;
  gems_reward?: number;
  is_hidden?: boolean;
  badge_icon?: string;
  badge_color?: string;
  slug?: string;
}) => {
  const url = new URL(`${ENV.backendUrl}/admin/achievements`);
  Object.entries(params).forEach(([k, v]) => { if (v !== undefined) url.searchParams.set(k, String(v)); });
  return apiFetch<AdminResponse<AchievementItem>>(url.toString(), { method: "POST" });
};

export const updateAchievement = async (id: string, params: Partial<AchievementItem>) => {
  const url = new URL(`${ENV.backendUrl}/admin/achievements/${id}`);
  Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null) url.searchParams.set(k, String(v)); });
  return apiFetch<AdminResponse<AchievementItem>>(url.toString(), { method: "PUT" });
};

export const deleteAchievement = async (id: string) =>
  apiFetch<AdminResponse<{ deleted: boolean }>>(`${ENV.backendUrl}/admin/achievements/${id}`, {
    method: "DELETE",
  });

export const uploadBadgeImage = async (file: File): Promise<AdminResponse<{ url: string; filename: string }>> => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ url: string; filename: string }>>(
    `${ENV.backendUrl}/admin/upload/badge`,
    {
      method: "POST",
      body: formData,
    }
  );
};

// ============================================================================
// Shop Management
// ============================================================================

export type ShopItemEffects = Record<string, unknown>;

export type ShopItemType = {
  id: string;
  name: string;
  description: string;
  item_type: string;
  price_gems: number;
  is_available: boolean;
  stock_quantity?: number | null;
  icon_url?: string | null;
  effects?: ShopItemEffects | null;
  created_at?: string | null;
};

/** One entry of the backend's ITEM_TYPE_REGISTRY. */
export type ItemTypeParam = {
  kind: "int" | "float" | "str";
  default: unknown;
  min: number | null;
  max: number | null;
  choices: string[] | null;
};

export type ItemTypeSpec = {
  item_type: string;
  category: "boost" | "power_up" | "cosmetic";
  usable_in: string[];
  consumable: boolean;
  params: Record<string, ItemTypeParam>;
};

/** Every item type the backend can use; the shop form builds from it. */
export const listItemTypes = async () =>
  apiFetch<AdminResponse<ItemTypeSpec[]>>(`${ENV.backendUrl}/gamification/item-types`);

export const listShopItems = async (includeUnavailable = true) =>
  apiFetch<AdminResponse<ShopItemType[]>>(
    `${ENV.backendUrl}/admin/shop?include_unavailable=${includeUnavailable}`
  );

export const createShopItem = async (params: {
  name: string;
  description: string;
  item_type: string;
  price_gems: number;
  is_available?: boolean;
  stock_quantity?: number;
  icon_url?: string;
  effects?: ShopItemEffects;
}) =>
  apiFetch<AdminResponse<ShopItemType>>(`${ENV.backendUrl}/admin/shop`, {
    method: "POST",
    body: JSON.stringify(params),
  });

export const updateShopItem = async (id: string, params: Partial<ShopItemType>) =>
  apiFetch<AdminResponse<ShopItemType>>(`${ENV.backendUrl}/admin/shop/${id}`, {
    method: "PUT",
    body: JSON.stringify(params),
  });

export const deleteShopItem = async (id: string) =>
  apiFetch<AdminResponse<{ deleted: boolean }>>(`${ENV.backendUrl}/admin/shop/${id}`, {
    method: "DELETE",
  });

// ============================================================================
// Banner Management
// ============================================================================

export type BannerPosition = "hero" | "sidebar" | "interstitial";

export type BannerType = {
  id: string;
  title: string;
  description?: string | null;
  image_url: string;
  link_url?: string | null;
  position: BannerPosition;
  priority: number;
  is_active: boolean;
  start_at?: string | null;
  end_at?: string | null;
  target_min_level?: string | null;
  target_max_level?: string | null;
  target_language?: string | null;
  created_at: string;
  updated_at: string;
};

export const listBanners = async () =>
  apiFetch<AdminResponse<BannerType[]>>(`${ENV.backendUrl}/banners?limit=200`);

export const createBanner = async (
  params: Omit<BannerType, "id" | "created_at" | "updated_at">
) =>
  apiFetch<AdminResponse<BannerType>>(`${ENV.backendUrl}/banners`, {
    method: "POST",
    body: JSON.stringify(params),
  });

export const updateBanner = async (id: string, params: Partial<BannerType>) =>
  apiFetch<AdminResponse<BannerType>>(`${ENV.backendUrl}/banners/${id}`, {
    method: "PUT",
    body: JSON.stringify(params),
  });

export const deleteBanner = async (id: string) =>
  apiFetch<AdminResponse<{ id: string }>>(`${ENV.backendUrl}/banners/${id}`, {
    method: "DELETE",
  });

// ============================================================================
// Course Management
// ============================================================================

export type CourseItem = {
  id: string;
  title: string;
  description?: string | null;
  language: string;
  level: string;
  /** CEFR skill this course mainly exercises; null falls back to tag guessing. */
  skill?: string | null;
  tags?: string[];
  thumbnail_url?: string | null;
  category_id?: string | null;
  /** Filled by the admin list only. */
  category_name?: string | null;
  total_lessons: number;
  total_xp: number;
  estimated_duration: number;
  is_published: boolean;
  created_at: string;
  updated_at: string;
};

export type CoursesPaginated = {
  courses: CourseItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
};

export const listCoursesAdmin = async (params?: {
  page?: number;
  page_size?: number;
  search?: string;
  level?: string;
  is_published?: boolean;
  category_id?: string;
  date_from?: string;
  date_to?: string;
}) => {
  const url = new URL(`${ENV.backendUrl}/admin/courses`);
  if (params?.page) url.searchParams.set("page", String(params.page));
  if (params?.page_size) url.searchParams.set("page_size", String(params.page_size));
  if (params?.search) url.searchParams.set("search", params.search);
  if (params?.level) url.searchParams.set("level", params.level);
  if (params?.is_published !== undefined) url.searchParams.set("is_published", String(params.is_published));
  if (params?.category_id) url.searchParams.set("category_id", params.category_id);
  if (params?.date_from) url.searchParams.set("date_from", params.date_from);
  if (params?.date_to) url.searchParams.set("date_to", params.date_to);
  return apiFetch<AdminResponse<CoursesPaginated>>(url.toString());
};

export const createCourse = async (payload: {
  title: string;
  description?: string;
  language: string;
  level: string;
  skill?: string | null;
  tags?: string[];
  thumbnail_url?: string;
  category_id?: string | null;
  is_published?: boolean;
}) =>
  apiFetch<AdminResponse<CourseItem>>(`${ENV.backendUrl}/admin/courses`, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const updateCourse = async (id: string, payload: Partial<CourseItem>) =>
  apiFetch<AdminResponse<CourseItem>>(`${ENV.backendUrl}/admin/courses/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });

export const deleteCourse = async (id: string) =>
  apiFetch<AdminResponse<{ deleted: boolean }>>(`${ENV.backendUrl}/admin/courses/${id}`, {
    method: "DELETE",
  });

export const bulkImportCourses = async (courses: unknown[]) =>
  apiFetch<AdminResponse<{ courses: number; units: number; lessons: number; errors: string[] }>>(
    `${ENV.backendUrl}/admin/courses/bulk-import`,
    { method: "POST", body: JSON.stringify({ courses }) }
  );

// ============================================================================
// Unit Management
// ============================================================================

export type UnitItem = {
  id: string;
  course_id: string;
  title: string;
  description?: string | null;
  order_index: number;
  background_color?: string | null;
  icon_url?: string | null;
  total_lessons: number;
  created_at: string;
  updated_at: string;
};

export const listUnitsAdmin = async (courseId?: string, search?: string) => {
  const url = new URL(`${ENV.backendUrl}/admin/units`);
  if (courseId) url.searchParams.set("course_id", courseId);
  if (search) url.searchParams.set("search", search);
  return apiFetch<AdminResponse<UnitItem[]>>(url.toString());
};

export const createUnit = async (payload: {
  course_id: string;
  title: string;
  description?: string;
  order_index: number;
  background_color?: string;
  icon_url?: string;
}) =>
  apiFetch<AdminResponse<UnitItem>>(`${ENV.backendUrl}/admin/units`, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const updateUnit = async (id: string, payload: Partial<UnitItem>) =>
  apiFetch<AdminResponse<UnitItem>>(`${ENV.backendUrl}/admin/units/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });

export const deleteUnit = async (id: string) =>
  apiFetch<AdminResponse<{ deleted: boolean }>>(`${ENV.backendUrl}/admin/units/${id}`, {
    method: "DELETE",
  });

// ============================================================================
// Exercise Types
// ============================================================================

export type UiType = keyof typeof exerciseTypesContract.ui_type_to_type;

export const UI_TYPES = Object.keys(
  exerciseTypesContract.ui_type_to_type,
) as UiType[];

export const UI_TYPE_LABELS: Record<UiType, string> = {
  multiple_choice: "Multiple Choice",
  true_or_false: "True or False",
  fill_in_the_blank: "Fill in the Blank",
  arrange_the_sentence: "Arrange the Sentence",
  translation_choice: "Translation Choice",
  dialogue_completion: "Dialogue Completion",
  collocation_choice: "Collocation Choice",
  dictation: "Dictation",
  grammar_correction: "Grammar Correction",
  image_based_choice: "Image Based Choice",
  listen_and_choose: "Listen and Choose",
  match_word_to_meaning: "Match Word to Meaning",
  vocabulary_flashcard: "Vocabulary Flashcard",
  pronunciation_practice: "Pronunciation Practice",
  reading_comprehension: "Reading Comprehension",
  short_writing_answer: "Short Writing Answer",
  speaking_repeat: "Speaking Repeat",
  categorization: "Categorization",
  cognitive_fluidity: "Cognitive Fluidity",
};

export const UI_TYPE_TO_TYPE = exerciseTypesContract.ui_type_to_type as Record<
  UiType,
  string
>;

export type ExerciseOption = {
  id: string;
  text: string;
  is_correct: boolean;
};

// Generated content (content agent, scripts) stores options as plain strings; the
// editor reads `.text`, so every option and every pair showed up empty and a save
// could wipe them. Normalised once, when a lesson is loaded for editing.
export const normalizeExerciseOptions = (exercise: Exercise): Exercise => {
  const raw = exercise.options as unknown;
  if (!Array.isArray(raw) || raw.every((o) => typeof o === "object" && o !== null)) {
    return exercise;
  }
  return {
    ...exercise,
    options: raw.map((option, index) =>
      typeof option === "object" && option !== null
        ? (option as ExerciseOption)
        : {
            id: String(index),
            text: String(option),
            is_correct: String(option) === exercise.correct_answer,
          },
    ),
  };
};

export type Exercise = {
  id: string;
  type: string;
  ui_type: string;
  question: string;
  options?: ExerciseOption[] | null;
  correct_answer: string;
  explanation?: string | null;
  hint?: string | null;
  audio_url?: string | null;
  image_url?: string | null;
  difficulty: number;
  points: number;
};

export type LessonContent = {
  exercises: Exercise[];
  provenance?: LessonProvenance | null;
};

// ============================================================================
// Lesson Management
// ============================================================================

export type LessonItem = {
  id: string;
  unit_id: string;
  title: string;
  description?: string | null;
  outcome?: string | null;
  order_index: number;
  lesson_type: string;
  /** CEFR skill credited on completion. Null inherits the course's. */
  skill?: string | null;
  xp_reward: number;
  pass_threshold: number;
  total_exercises: number;
  /** Exercises actually authored in content — total_exercises can be stale. */
  exercise_count: number;
  estimated_minutes?: number;
  prerequisites: string[];
  created_at: string;
  updated_at: string;
};

export type LessonDetail = LessonItem & {
  content?: LessonContent | null;
  review_status?: "needs_review" | "approved" | "legacy";
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  reviewed_content_hash?: string | null;
  /** Sent back on save so the server can refuse a stale copy. */
  content_hash: string;
};

export const listLessonsAdmin = async (params: { unit_id?: string; course_id?: string }) => {
  const url = new URL(`${ENV.backendUrl}/admin/lessons`);
  if (params.unit_id) url.searchParams.set("unit_id", params.unit_id);
  if (params.course_id) url.searchParams.set("course_id", params.course_id);
  return apiFetch<AdminResponse<LessonItem[]>>(url.toString());
};

export const createLesson = async (payload: {
  unit_id: string;
  title: string;
  description?: string;
  outcome?: string;
  order_index: number;
  lesson_type: string;
  xp_reward?: number;
  pass_threshold?: number;
  prerequisites?: string[];
}) =>
  apiFetch<AdminResponse<LessonItem>>(`${ENV.backendUrl}/admin/lessons`, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const updateLesson = async (id: string, payload: Partial<LessonItem>) =>
  apiFetch<AdminResponse<LessonItem>>(`${ENV.backendUrl}/admin/lessons/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });

export const deleteLesson = async (id: string) =>
  apiFetch<AdminResponse<{ deleted: boolean }>>(`${ENV.backendUrl}/admin/lessons/${id}`, {
    method: "DELETE",
  });

export const getLessonDetail = async (id: string) =>
  apiFetch<AdminResponse<LessonDetail>>(`${ENV.backendUrl}/admin/lessons/${id}`);

export const updateLessonContent = async (
  id: string,
  exercises: Exercise[],
  estimatedMinutes: number,
  draftId: string | null,
  expectedContentHash: string,
) =>
  apiFetch<AdminResponse<LessonDetail>>(`${ENV.backendUrl}/admin/lessons/${id}/content`, {
    method: "PUT",
    // total_exercises is derived from content server-side — don't send it.
    body: JSON.stringify({
      content: { exercises },
      estimated_minutes: estimatedMinutes,
      ...(draftId ? { draft_id: draftId } : {}),
      expected_content_hash: expectedContentHash,
    }),
  });

export const reviewLesson = async (id: string, approve: boolean, acknowledged: string[] = []) =>
  apiFetch<AdminResponse<{ review_status: string; reviewed_by: string | null; reviewed_at: string | null; reviewed_content_hash: string | null }>>(
    `${ENV.backendUrl}/admin/lessons/${id}/review`,
    { method: "POST", body: JSON.stringify({ approve, acknowledged_exercise_ids: acknowledged }) },
  );

export type BulkReviewResult = {
  approved: string[];
  skipped: { lesson_id: string; title: string; reason: string; exercise_ids: string[] }[];
};

export const reviewCourseLessons = async (courseId: string) =>
  apiFetch<AdminResponse<BulkReviewResult>>(`${ENV.backendUrl}/admin/courses/${courseId}/lessons/review-bulk`, {
    method: "POST",
    body: JSON.stringify({}),
  });

export const getPublishReadiness = async (courseId: string) =>
  apiFetch<AdminResponse<PublishReadiness>>(`${ENV.backendUrl}/admin/courses/${courseId}/publish-readiness`);

export const publishCourse = async (courseId: string, overrides: Record<string, string>) =>
  apiFetch<AdminResponse<CourseItem>>(`${ENV.backendUrl}/admin/courses/${courseId}`, {
    method: "PUT",
    body: JSON.stringify({ is_published: true, overrides }),
  });

// ============================================================================
// Vocabulary Management
// ============================================================================

export type VocabItem = {
  id: string;
  word: string;
  definition?: string;
  translation?: Record<string, any>;
  part_of_speech: string;
  pronunciation?: string;
  difficulty_level: string;
  created_at?: string | null;
};

export type VocabularyList = AdminResponse<VocabItem[]> & { total?: number };

export const listVocabulary = async (params: {
  limit?: number;
  offset?: number;
  search?: string;
  level?: string;
  part_of_speech?: string;
  date_from?: string;
  date_to?: string;
} = {}) => {
  const url = new URL(`${ENV.backendUrl}/admin/vocabulary`, window.location.origin);
  url.searchParams.set("limit", String(params.limit ?? 50));
  url.searchParams.set("offset", String(params.offset ?? 0));
  if (params.search?.trim()) url.searchParams.set("search", params.search.trim());
  if (params.level) url.searchParams.set("level", params.level);
  if (params.part_of_speech) url.searchParams.set("part_of_speech", params.part_of_speech);
  if (params.date_from) url.searchParams.set("date_from", params.date_from);
  if (params.date_to) url.searchParams.set("date_to", params.date_to);
  return apiFetch<VocabularyList>(url.toString());
};

export const createVocabulary = async (params: {
  word: string;
  definition: string;
  translation: string;
  part_of_speech?: string;
  pronunciation?: string;
  difficulty_level?: string;
}) => {
  const url = new URL(`${ENV.backendUrl}/admin/vocabulary`);
  Object.entries(params).forEach(([k, v]) => { if (v) url.searchParams.set(k, v); });
  return apiFetch<AdminResponse<VocabItem>>(url.toString(), { method: "POST" });
};

export const updateVocabulary = async (id: string, params: Partial<{
  word: string;
  definition: string;
  translation: string;
  part_of_speech: string;
  pronunciation: string;
  difficulty_level: string;
}>) => {
  const url = new URL(`${ENV.backendUrl}/admin/vocabulary/${id}`);
  Object.entries(params).forEach(([k, v]) => { if (v !== undefined) url.searchParams.set(k, v); });
  return apiFetch<AdminResponse<VocabItem>>(url.toString(), { method: "PUT" });
};

export const deleteVocabulary = async (id: string) =>
  apiFetch<AdminResponse<{ deleted: boolean }>>(`${ENV.backendUrl}/admin/vocabulary/${id}`, {
    method: "DELETE",
  });

export const bulkImportVocabulary = async (file: File) => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ created: number; skipped: number; errors: string[] }>>(
    `${ENV.backendUrl}/admin/vocabulary/bulk-import`,
    { method: "POST", body: formData }
  );
};

export const extractPdfText = async (file: File) => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ text: string }>>(
    `${ENV.backendUrl}/admin/import/extract-pdf-text`,
    { method: "POST", body: formData }
  );
};

// ============================================================================
// Content Analytics
// ============================================================================

export type ContentPerformance = {
  courses: Array<{
    course_id: string;
    course_title: string;
    enrollments: number;
    completions: number;
    completion_rate: number;
    avg_score: number;
    avg_time_minutes: number;
  }>;
  lessons: Array<{
    lesson_id: string;
    lesson_title: string;
    attempts: number;
    completions: number;
    avg_score: number;
  }>;
};

export type VocabEffectiveness = {
  total_words: number;
  avg_mastery_rate: number;
  avg_reviews_to_master: number;
  hardest_words: Array<{
    word: string;
    mastery_rate: number;
    avg_reviews: number;
  }>;
};

export const getContentPerformance = async () =>
  asAdminResponse(
    await apiFetch<ContentPerformance | AdminResponse<ContentPerformance>>(
      `${ENV.backendUrl}/admin/analytics/content-performance`
    )
  );

export const getVocabEffectiveness = async () =>
  asAdminResponse(
    await apiFetch<VocabEffectiveness | AdminResponse<VocabEffectiveness>>(
      `${ENV.backendUrl}/admin/analytics/vocabulary-effectiveness`
    )
  );

// ============================================================================
// System Info
// ============================================================================

export type SystemInfo = {
  app_name: string;
  app_env: string;
  debug: boolean;
  api_prefix: string;
  log_level: string;
  token_expire_minutes: number;
  refresh_token_days: number;
  cors_origins: string[];
  ai_service_url: string;
  google_oauth: boolean;
  firebase: boolean;
  migration?: { current: string[] | null; head: string[] | null; up_to_date: boolean | null };
  totals: {
    users: number;
    courses: number;
    vocabulary: number;
    achievements: number;
  };
};

export const getSystemInfo = async () =>
  apiFetch<AdminResponse<SystemInfo>>(`${ENV.backendUrl}/admin/system-info`);

// ---------------------------------------------------------------------------
// IELTS mock tests
// ---------------------------------------------------------------------------

export type IeltsTestType = "academic" | "general_training";
export type IeltsSkillScope = "full" | "listening" | "reading" | "writing" | "speaking";

export type IeltsTest = {
  id: string;
  title: string;
  description?: string | null;
  test_type: IeltsTestType;
  skill_scope: IeltsSkillScope;
  target_band?: string | null;
  slug?: string | null;
  content?: Record<string, unknown> | null;
  provenance?: { passages?: IeltsPassageProvenance[] } | null;
  /** Sent back on save so the server can refuse a stale copy. */
  content_hash?: string | null;
  is_published: boolean;
  question_count: number;
  attempt_count: number;
  created_at?: string | null;
  updated_at?: string | null;
};

export type IeltsValidation = {
  publishable: boolean;
  problems: string[];
  counts: Record<string, number>;
};

export type IeltsAttemptRow = {
  attempt_id: string;
  user_id: string;
  test_id: string;
  status: string;
  overall_band: number | null;
  started_at?: string | null;
  submitted_at?: string | null;
};

export const listIeltsTests = async ({ limit = 100, offset = 0 }: PageQuery = {}) =>
  apiFetch<AdminResponse<IeltsTest[]>>(`${ENV.backendUrl}/admin/ielts/tests?limit=${limit}&offset=${offset}`);

export const getIeltsTest = async (id: string) =>
  apiFetch<AdminResponse<IeltsTest>>(`${ENV.backendUrl}/admin/ielts/tests/${id}`);

export const createIeltsTest = async (payload: Partial<IeltsTest>) =>
  apiFetch<AdminResponse<IeltsTest>>(`${ENV.backendUrl}/admin/ielts/tests`, {
    method: "POST",
    body: JSON.stringify(payload)
  });

export const updateIeltsTest = async (id: string, payload: Partial<IeltsTest>, expectedContentHash?: string | null) =>
  apiFetch<AdminResponse<IeltsTest>>(`${ENV.backendUrl}/admin/ielts/tests/${id}`, {
    method: "PUT",
    body: JSON.stringify({ ...payload, ...(expectedContentHash ? { expected_content_hash: expectedContentHash } : {}) })
  });

export const validateIeltsTest = async (id: string) =>
  apiFetch<AdminResponse<IeltsValidation>>(`${ENV.backendUrl}/admin/ielts/tests/${id}/validate`, {
    method: "POST"
  });

export const deleteIeltsTest = async (id: string) =>
  apiFetch<AdminResponse<{ id: string }>>(`${ENV.backendUrl}/admin/ielts/tests/${id}`, {
    method: "DELETE"
  });

export const listIeltsAttempts = async (testId?: string) =>
  apiFetch<AdminResponse<IeltsAttemptRow[]>>(
    `${ENV.backendUrl}/admin/ielts/attempts?limit=50${testId ? `&test_id=${testId}` : ""}`
  );

export const uploadIeltsAudio = async (file: File) => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ url: string; size_bytes: number }>>(
    `${ENV.backendUrl}/admin/ielts/upload-audio`,
    { method: "POST", body: formData }
  );
};

// ============================================================================
// Banner image upload
// ============================================================================

export const uploadBannerImage = async (file: File): Promise<AdminResponse<{ url: string; filename: string }>> => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ url: string; filename: string }>>(
    `${ENV.backendUrl}/admin/upload/banner`,
    { method: "POST", body: formData }
  );
};

export type CourseImageKind = "thumbnail" | "unit" | "exercise";

export const uploadCourseImage = async (
  file: File,
  kind: CourseImageKind,
): Promise<AdminResponse<{ url: string; filename: string }>> => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ url: string; filename: string }>>(
    `${ENV.backendUrl}/admin/upload/course-image?kind=${kind}`,
    { method: "POST", body: formData }
  );
};

/** Resolve an upload to its stored URL, the shape ImageUrlField expects. */
export const courseImageUploader = (kind: CourseImageKind) => async (file: File): Promise<string> =>
  (await uploadCourseImage(file, kind)).data?.url ?? "";

export const uploadShopIcon = async (file: File): Promise<AdminResponse<{ url: string; filename: string }>> => {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch<AdminResponse<{ url: string; filename: string }>>(
    `${ENV.backendUrl}/admin/upload/shop-icon`,
    { method: "POST", body: formData }
  );
};

export const shopIconUploader = async (file: File): Promise<string> => (await uploadShopIcon(file)).data?.url ?? "";

// ============================================================================
// AI exercise drafts
// ============================================================================

// Returns a draft only — nothing is saved until updateLessonContent is called.
export const generateLessonExercises = async (lessonId: string) =>
  apiFetch<AdminResponse<{ exercises: Exercise[]; draft_id?: string; verification?: LessonProvenance["verification"] }>>(
    `${ENV.backendUrl}/admin/lessons/${lessonId}/generate-exercises`,
    { method: "POST" }
  );

export type OpenCourse = {
  key: string;
  title: string;
  level: string;
  credit: string;
  source: string;
  license: string;
  imported_id: string | null;
  units: {
    title: string;
    lessons: {
      title: string;
      exercises: {
        question: string;
        options?: { id: string; text: string }[];
        correct_answer: string;
        explanation?: string;
      }[];
    }[];
  }[];
};

export async function listOpenCourses() {
  const res = await apiFetch<AdminResponse<OpenCourse[]>>(
    `${ENV.backendUrl}/admin/courses/open/catalog`,
  );
  if (!res.data) throw new Error(res.message || "Could not load the open courseware catalog.");
  return res.data;
}

export async function importOpenCourse(key: string) {
  const res = await apiFetch<AdminResponse<{ id: string }>>(
    `${ENV.backendUrl}/admin/courses/open/${encodeURIComponent(key)}/import`,
    { method: "POST" },
  );
  if (!res.data?.id) throw new Error(res.message || "Could not create the draft.");
  return res.data.id;
}
