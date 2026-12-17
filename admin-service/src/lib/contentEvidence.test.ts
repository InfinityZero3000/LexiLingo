import { describe, expect, it } from "vitest";
import {
  canPublish,
  checksNeedingReason,
  editedAfterVerification,
  exerciseEvidence,
  overridesFor,
  reasonsComplete,
  verificationSummary,
  type PublishReadiness,
} from "./contentEvidence";

const readiness = (over: Partial<PublishReadiness> = {}): PublishReadiness => ({
  course_id: "c",
  lesson_count: 2,
  checks: [],
  blockers: [],
  overridable: [],
  level_fit: null,
  ready: false,
  publish_history: [],
  ...over,
});

describe("override reasons", () => {
  const withFit = readiness({ overridable: [{ check: "level_fit", message: "too hard" }] });

  it("asks one reason per unmet overridable check and wants 20 characters", () => {
    expect(checksNeedingReason(withFit)).toEqual(["level_fit"]);
    expect(reasonsComplete(["level_fit"], { level_fit: "too short" })).toBe(false);
    expect(reasonsComplete(["level_fit"], { level_fit: "  " + "x".repeat(20) + "  " })).toBe(true);
  });

  it("never offers publishing while a hard blocker stands, reasons or not", () => {
    const blocked = readiness({ ...withFit, blockers: [{ check: "review", message: "x" }] });
    expect(canPublish(blocked, { level_fit: "x".repeat(30) })).toBe(false);
    expect(canPublish(withFit, { level_fit: "x".repeat(30) })).toBe(true);
    expect(canPublish(null, {})).toBe(false);
  });

  it("sends only the needed checks, trimmed", () => {
    expect(overridesFor(["level_fit"], { level_fit: "  reason  ", other: "ignored" })).toEqual({ level_fit: "reason" });
  });
});

describe("exercise evidence", () => {
  const exercises = [{ id: "a" }, { id: "b" }, { id: "c" }, {}];
  const provenance = {
    origin: "ai_admin_draft" as const,
    human_edited: false,
    verification: { status: "verified", exercises: { a: "verified", b: "edited", c: "unverifiable" } },
  };

  it("reads the stored map and treats unnamed exercises as having no evidence", () => {
    const evidence = exerciseEvidence(exercises, provenance);
    expect(evidence.map((e) => e.state)).toEqual(["verified", "edited", "unverifiable", "none"]);
    expect(verificationSummary(evidence)).toEqual({ verified: 1, edited: 1, retyped: 0, unverifiable: 2 });
  });

  it("counts a re-typed exercise apart from verified ones", () => {
    const evidence = exerciseEvidence([{ id: "a" }, { id: "b" }], {
      origin: "ai_agent",
      verification: { exercises: { a: "verified", b: "retyped" } },
    });
    expect(evidence.map((e) => e.state)).toEqual(["verified", "retyped"]);
    expect(verificationSummary(evidence).retyped).toBe(1);
  });

  it("flags an AI lesson that was edited after verification, but not a human one", () => {
    expect(editedAfterVerification(provenance)).toBe(true);
    expect(editedAfterVerification({ origin: "human", human_edited: true })).toBe(false);
    expect(editedAfterVerification({ origin: "ai_agent", verification: { exercises: { a: "verified" } } })).toBe(false);
  });
});
