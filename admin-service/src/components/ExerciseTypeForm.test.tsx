// @vitest-environment jsdom
import { useState } from "react";
import { I18nProvider } from "../lib/i18n";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ExerciseTypeForm, optionsToPairs } from "./ExerciseTypeForm";
import { normalizeExerciseOptions, type Exercise } from "../lib/adminApi";

const blank: Exercise = {
  id: "x", type: "reorder", ui_type: "arrange_the_sentence", question: "Arrange", options: null,
  correct_answer: "", explanation: null, hint: null, audio_url: null, image_url: null, difficulty: 1, points: 10,
};

let latest: Exercise = blank;
const Harness = () => {
  const [value, setValue] = useState(blank);
  latest = value;
  return <ExerciseTypeForm uiType="arrange_the_sentence" value={value} onChange={setValue} />;
};

describe("arrange-the-sentence word bank", () => {
  afterEach(cleanup);

  it("can be typed one character at a time, separators included", () => {
    render(<I18nProvider><Harness /></I18nProvider>);
    const input = screen.getByPlaceholderText("they / study / every / day") as HTMLInputElement;

    for (const char of "they / study") fireEvent.change(input, { target: { value: input.value + char } });

    expect(input.value).toBe("they / study");
    expect(latest.options?.map((o) => o.text)).toEqual(["they", "study"]);
  });
});

describe("content-agent exercises in the editor", () => {
  const generated = {
    ...blank,
    type: "matching",
    ui_type: "match_word_to_meaning",
    options: ["market", "invite", "to ask someone to come", "a place to buy food"],
    correct_answer: "market:a place to buy food, invite:to ask someone to come",
  } as unknown as Exercise;

  it("reads string options instead of showing empty rows", () => {
    const normalized = normalizeExerciseOptions(generated);
    expect(normalized.options?.map((o) => o.text)).toEqual([
      "market", "invite", "to ask someone to come", "a place to buy food",
    ]);
  });

  it("pairs each word with the meaning the answer key gives it, not the one beside it", () => {
    const { options, correct_answer } = normalizeExerciseOptions(generated);
    expect(optionsToPairs(options, correct_answer)).toEqual([
      ["market", "a place to buy food"],
      ["invite", "to ask someone to come"],
    ]);
  });

  it("marks the correct option of a generated choice item", () => {
    const choice = { ...blank, ui_type: "multiple_choice", options: ["cat", "dog"], correct_answer: "dog" } as unknown as Exercise;
    expect(normalizeExerciseOptions(choice).options?.map((o) => o.is_correct)).toEqual([false, true]);
  });
});
