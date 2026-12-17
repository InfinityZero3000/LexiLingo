import { z } from "zod";
import { KG_CEFR_ORDER, kgRefusalOf, type KgConceptOption, type KgRefusalReason } from "./kgPrerequisitesApi";

export const MIN_RATIONALE = 20;
export const MIN_REVIEW_NOTE = 10;

export type ProposalDraft = {
  prerequisite: KgConceptOption | null;
  dependent: KgConceptOption | null;
  rationale: string;
};

export type ProposalProblem = "prerequisiteRequired" | "dependentRequired" | "sameConcept" | "rationaleTooShort";

const concept = z.object({ id: z.string().min(1) }).passthrough().nullable();

const proposalSchema = z
  .object({ prerequisite: concept, dependent: concept, rationale: z.string() })
  .superRefine((draft, ctx) => {
    const add = (path: string, message: ProposalProblem) => ctx.addIssue({ code: "custom", path: [path], message });
    if (!draft.prerequisite) add("prerequisite", "prerequisiteRequired");
    if (!draft.dependent) add("dependent", "dependentRequired");
    if (draft.prerequisite && draft.dependent && draft.prerequisite.id === draft.dependent.id) add("dependent", "sameConcept");
    if (draft.rationale.trim().length < MIN_RATIONALE) add("rationale", "rationaleTooShort");
  });

export const validateProposal = (draft: ProposalDraft): ProposalProblem[] => {
  const result = proposalSchema.safeParse(draft);
  return result.success ? [] : result.error.issues.map((issue) => issue.message as ProposalProblem);
};

export const swapDirection = (draft: ProposalDraft): ProposalDraft => ({
  ...draft,
  prerequisite: draft.dependent,
  dependent: draft.prerequisite,
});

const rank = (level: string | null | undefined) => {
  const index = KG_CEFR_ORDER.indexOf(String(level ?? "").toUpperCase() as (typeof KG_CEFR_ORDER)[number]);
  return index < 0 ? null : index;
};

/** A prerequisite pitched above its dependent is unusual, but a warning, not a refusal. */
export const levelInversion = (prerequisite: KgConceptOption | null, dependent: KgConceptOption | null): boolean => {
  const a = rank(prerequisite?.level);
  const b = rank(dependent?.level);
  return a !== null && b !== null && a > b;
};

export const reviewNoteProblem = (note: string, required: boolean): "tooShort" | null =>
  required && note.trim().length < MIN_REVIEW_NOTE ? "tooShort" : null;

export type RefusalMessages = Record<KgRefusalReason, string> & { fallback: string; cycleJoiner: string };

/** Turns a failed request into the sentence shown to the reviewer; a cycle names its path with titles where known. */
export const refusalMessage = (
  error: unknown,
  messages: RefusalMessages,
  titleOf: (id: string) => string = (id) => id,
): string => {
  const { reason, cycle } = kgRefusalOf(error);
  if (!reason) return error instanceof Error && error.message ? error.message : messages.fallback;
  if (reason === "cycle" && cycle.length) return `${messages.cycle} ${cycle.map(titleOf).join(messages.cycleJoiner)}`;
  return messages[reason];
};

export const fmt = (text: string, vars: Record<string, string | number>): string =>
  Object.entries(vars).reduce((out, [key, value]) => out.split(`{${key}}`).join(String(value)), text);
