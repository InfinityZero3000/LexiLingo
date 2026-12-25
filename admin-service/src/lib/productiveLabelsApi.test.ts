// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";

const fetchMock = vi.hoisted(() => vi.fn());
vi.mock("./api", () => ({ apiFetch: fetchMock }));

import { getLabelReport, getNextLabelItem, submitLabelRating } from "./productiveLabelsApi";

beforeEach(() => fetchMock.mockReset());

describe("productiveLabelsApi", () => {
  it("sends every skipped id and unwraps the item", async () => {
    fetchMock.mockResolvedValue({ data: { item: null } });
    expect(await getNextLabelItem(["a", "b"])).toBeNull();
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/admin\/productive-labels\/next\?skip=a&skip=b$/);
  });

  it("asks for next without a query when nothing was skipped", async () => {
    fetchMock.mockResolvedValue({ data: { item: { question_attempt_id: "q", cefr: "B1", prompt: "p", answer: "a" } } });
    expect((await getNextLabelItem())?.question_attempt_id).toBe("q");
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/next$/);
  });

  it("posts the rating to the attempt and reads the report envelope", async () => {
    fetchMock.mockResolvedValue({ data: { verdict: "insufficient" } });
    await submitLabelRating("q1", { unratable: true, note: "off topic" });
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/admin\/productive-labels\/q1\/ratings$/);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ unratable: true, note: "off topic" });
    expect((await getLabelReport()).verdict).toBe("insufficient");
  });
});
