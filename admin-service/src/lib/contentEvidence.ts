export const OVERRIDE_REASON_MIN_CHARS = 20;

export type ExerciseVerification = "verified" | "unverifiable" | "dropped" | "edited" | "retyped";

export type LessonProvenance = {
  origin: "ai_agent" | "ai_admin_draft" | "ai_batch" | "human" | "import" | "seed" | "legacy";
  generator?: string | null;
  model?: string | null;
  prompt_version?: string | null;
  generated_at?: string | null;
  source_job_id?: string | null;
  human_edited?: boolean;
  verification?: {
    method?: string | null;
    status?: string | null;
    exercises?: Record<string, ExerciseVerification | string>;
    flags?: Record<string, string[]>;
  } | null;
};

export type ReadinessCheck = {
  id: string;
  label: string;
  passed: boolean;
  overridable: boolean;
  issue_count: number;
};

export type ReadinessItem = { check: string; message: string; lesson_id?: string | null; detail?: LevelFitSummary };

export type LevelFitSummary = {
  declared?: string;
  verdict?: string;
  listed?: number;
  unlisted?: number;
  above_share?: number | null;
  near_or_above_share?: number | null;
  counts?: Record<string, number>;
};

export type PublishReadiness = {
  course_id: string;
  lesson_count: number;
  checks: ReadinessCheck[];
  blockers: ReadinessItem[];
  overridable: ReadinessItem[];
  level_fit: LevelFitSummary | null;
  ready: boolean;
  publish_history: { id: string; published_at: string; published_by: string | null; overrides: { check: string; reason: string }[] }[];
};

export const AI_ORIGINS = new Set(["ai_agent", "ai_admin_draft", "ai_batch"]);

export const isAiOrigin = (provenance?: LessonProvenance | null) =>
  !!provenance && AI_ORIGINS.has(provenance.origin);

/** Overridable checks that are still unmet, each needing a reason of its own. */
export const checksNeedingReason = (readiness: PublishReadiness): string[] =>
  [...new Set(readiness.overridable.map((item) => item.check))];

export const reasonsComplete = (needed: string[], reasons: Record<string, string>): boolean =>
  needed.every((check) => (reasons[check] ?? "").trim().length >= OVERRIDE_REASON_MIN_CHARS);

/** The overrides body: only checks that are actually unmet, with their trimmed reason. */
export const overridesFor = (needed: string[], reasons: Record<string, string>): Record<string, string> =>
  Object.fromEntries(needed.map((check) => [check, (reasons[check] ?? "").trim()]));

export const canPublish = (readiness: PublishReadiness | null, reasons: Record<string, string>): boolean =>
  !!readiness && readiness.blockers.length === 0 && reasonsComplete(checksNeedingReason(readiness), reasons);

export type ExerciseEvidence = { id: string; state: ExerciseVerification | "none" };

/** Per-exercise state from the stored map; an exercise it does not name has no evidence. */
export const exerciseEvidence = (
  exercises: { id?: string }[],
  provenance?: LessonProvenance | null,
): ExerciseEvidence[] => {
  const marks = provenance?.verification?.exercises ?? {};
  return exercises.map((exercise, index) => {
    const id = exercise.id ? String(exercise.id) : `#${index}`;
    const state = marks[id] as ExerciseVerification | undefined;
    return { id, state: state ?? "none" };
  });
};

/** Exercises carrying a generator warning; the reviewer confirms each before approving. */
export const flaggedExercises = (
  exercises: { id?: string; question?: string }[],
  provenance?: LessonProvenance | null,
) => {
  const flags = provenance?.verification?.flags ?? {};
  return exercises.flatMap((exercise, index) => {
    const id = exercise.id ? String(exercise.id) : `#${index}`;
    const notes = flags[id];
    return notes?.length ? [{ id, number: index + 1, question: exercise.question ?? "", notes }] : [];
  });
};

export const verificationSummary = (evidence: ExerciseEvidence[]) => ({
  verified: evidence.filter((e) => e.state === "verified").length,
  edited: evidence.filter((e) => e.state === "edited").length,
  retyped: evidence.filter((e) => e.state === "retyped").length,
  unverifiable: evidence.filter((e) => e.state === "unverifiable" || e.state === "none").length,
});

/** True when a human changed exercises the model wrote after they were checked. */
export const editedAfterVerification = (provenance?: LessonProvenance | null): boolean =>
  isAiOrigin(provenance) &&
  (!!provenance?.human_edited ||
    Object.values(provenance?.verification?.exercises ?? {}).some((state) => state === "edited"));
