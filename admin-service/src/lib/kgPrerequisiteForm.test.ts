import { describe, expect, it } from "vitest";
import en from "./i18n/en";
import vi from "./i18n/vi";
import { ApiError, } from "./api";
import { KG_REFUSAL_REASONS } from "./kgPrerequisitesApi";
import {
  MIN_RATIONALE,
  fmt,
  levelInversion,
  refusalMessage,
  reviewNoteProblem,
  swapDirection,
  validateProposal,
  type ProposalDraft,
  type RefusalMessages,
} from "./kgPrerequisiteForm";

const a = { id: "concept:grammar.present_simple", title: "Present simple", level: "A1" };
const b = { id: "concept:grammar.past_simple", title: "Past simple", level: "A2" };
const good = "x".repeat(MIN_RATIONALE);

describe("validateProposal", () => {
  it("accepts two different concepts with a rationale of at least 20 characters", () => {
    expect(validateProposal({ prerequisite: a, dependent: b, rationale: good })).toEqual([]);
  });

  it("counts the trimmed rationale", () => {
    expect(validateProposal({ prerequisite: a, dependent: b, rationale: `  ${"x".repeat(19)}  ` })).toEqual(["rationaleTooShort"]);
  });

  it("refuses the same concept on both sides", () => {
    expect(validateProposal({ prerequisite: a, dependent: { ...a }, rationale: good })).toEqual(["sameConcept"]);
  });

  it("asks for both concepts", () => {
    expect(validateProposal({ prerequisite: null, dependent: null, rationale: good })).toEqual(["prerequisiteRequired", "dependentRequired"]);
  });
});

describe("swapDirection", () => {
  it("exchanges the two concepts and keeps the rationale", () => {
    const draft: ProposalDraft = { prerequisite: a, dependent: b, rationale: "why" };
    expect(swapDirection(draft)).toEqual({ prerequisite: b, dependent: a, rationale: "why" });
  });
});

describe("levelInversion", () => {
  it("warns only when the prerequisite sits above the dependent", () => {
    expect(levelInversion(b, a)).toBe(true);
    expect(levelInversion(a, b)).toBe(false);
    expect(levelInversion(a, { ...a, id: "z" })).toBe(false);
    expect(levelInversion(a, { ...b, level: null })).toBe(false);
    expect(levelInversion(null, b)).toBe(false);
  });
});

describe("reviewNoteProblem", () => {
  it("requires 10 characters only when a note is required", () => {
    expect(reviewNoteProblem("short", true)).toBe("tooShort");
    expect(reviewNoteProblem("long enough!", true)).toBeNull();
    expect(reviewNoteProblem("", false)).toBeNull();
  });
});

describe("refusalMessage", () => {
  const refusal = (reason: string, extra: object = {}) => new ApiError("raw", 422, { error: { details: { reason, ...extra } } });

  for (const [name, messages] of [["en", en.kgPrereq.refusals], ["vi", vi.kgPrereq.refusals]] as const) {
    it(`has a ${name} message for every server reason`, () => {
      for (const reason of KG_REFUSAL_REASONS) {
        expect(messages[reason], reason).toBeTruthy();
        expect(refusalMessage(refusal(reason), messages as RefusalMessages)).toContain(messages[reason]);
      }
    });
  }

  it("shows the cycle path with titles where known and ids otherwise", () => {
    const text = refusalMessage(refusal("cycle", { cycle: ["a", "b", "a"] }), en.kgPrereq.refusals, (id) => ({ a: "Alpha" }[id as "a"] ?? id));
    expect(text).toBe("This edge would create a loop: Alpha → b → Alpha");
  });

  it("falls back to the server message, then to the generic one", () => {
    expect(refusalMessage(new Error("Network down"), en.kgPrereq.refusals)).toBe("Network down");
    expect(refusalMessage({}, en.kgPrereq.refusals)).toBe(en.kgPrereq.refusals.fallback);
  });
});

describe("fmt", () => {
  it("fills every placeholder", () => {
    expect(fmt("{n}/{min} {n}", { n: 3, min: 20 })).toBe("3/20 3");
  });
});
