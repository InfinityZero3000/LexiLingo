import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiFetchMock } = vi.hoisted(() => ({ apiFetchMock: vi.fn() }));

vi.mock("./api", async (orig) => ({ ...(await orig<object>()), apiFetch: apiFetchMock }));
vi.mock("./env", () => ({ ENV: { backendUrl: "https://backend.example/api/v1" } }));

import { ApiError } from "./api";
import {
  approveKgEdge,
  getKgCoverage,
  kgRefusalOf,
  listKgEdges,
  listKgFileEdges,
  proposeKgEdge,
  rejectKgEdge,
  retireKgEdge,
  searchKgConcepts,
} from "./kgPrerequisitesApi";

const base = "https://backend.example/api/v1/admin/kg/prerequisites";

describe("kgPrerequisitesApi", () => {
  beforeEach(() => {
    apiFetchMock.mockReset();
    apiFetchMock.mockResolvedValue({ success: true, data: { ok: true } });
  });

  it("lists edges with status, trimmed search and paging, and unwraps the envelope", async () => {
    apiFetchMock.mockResolvedValue({ success: true, data: { items: [], total: 0, counts: { proposed: 1, approved: 2, rejected: 3, retired: 4 } } });
    const list = await listKgEdges({ status: "proposed", q: " past ", page: 2, pageSize: 50 });
    expect(apiFetchMock).toHaveBeenCalledWith(`${base}?status=proposed&q=past&page=2&page_size=50`);
    expect(list.counts.retired).toBe(4);
  });

  it("omits empty params", async () => {
    await listKgEdges();
    expect(apiFetchMock).toHaveBeenCalledWith(base);
    await listKgEdges({ q: "  " });
    expect(apiFetchMock).toHaveBeenLastCalledWith(base);
  });

  it("reads file edges, concepts and coverage from their own paths", async () => {
    apiFetchMock.mockResolvedValue({ data: [{ id: "x" }] });
    expect(await listKgFileEdges()).toEqual([{ id: "x" }]);
    expect(apiFetchMock).toHaveBeenLastCalledWith(`${base}/file-edges`);
    await searchKgConcepts(" tense ", 10);
    expect(apiFetchMock).toHaveBeenLastCalledWith(`${base}/concepts?q=tense&limit=10`);
    await getKgCoverage();
    expect(apiFetchMock).toHaveBeenLastCalledWith(`${base}/coverage`);
  });

  it("proposes with a trimmed rationale and exactly the three contract fields", async () => {
    await proposeKgEdge({ prerequisite_id: "concept:grammar.a", dependent_id: "concept:grammar.b", rationale: "  A is needed before B.  " });
    expect(apiFetchMock).toHaveBeenCalledWith(base, {
      method: "POST",
      body: JSON.stringify({ prerequisite_id: "concept:grammar.a", dependent_id: "concept:grammar.b", rationale: "A is needed before B." }),
    });
  });

  it("posts transitions to the edge id, sending a note only when there is one", async () => {
    await approveKgEdge("e/1");
    expect(apiFetchMock).toHaveBeenLastCalledWith(`${base}/e%2F1/approve`, { method: "POST", body: "{}" });
    await approveKgEdge("e1", " ok ");
    expect(apiFetchMock).toHaveBeenLastCalledWith(`${base}/e1/approve`, { method: "POST", body: JSON.stringify({ review_note: "ok" }) });
    await rejectKgEdge("e1", "wrong direction");
    expect(apiFetchMock).toHaveBeenLastCalledWith(`${base}/e1/reject`, { method: "POST", body: JSON.stringify({ review_note: "wrong direction" }) });
    await retireKgEdge("e1", "superseded by e2");
    expect(apiFetchMock).toHaveBeenLastCalledWith(`${base}/e1/retire`, { method: "POST", body: JSON.stringify({ review_note: "superseded by e2" }) });
  });

  it("reads the refusal reason and cycle path from error.details", () => {
    const err = new ApiError("x", 422, { success: false, error: { message: "x", details: { reason: "cycle", cycle: ["a", "b", "a"] } } });
    expect(kgRefusalOf(err)).toEqual({ reason: "cycle", cycle: ["a", "b", "a"] });
    const objects = new ApiError("x", 422, { error: { details: { reason: "cycle", path: [{ id: "a" }, { id: "b" }] } } });
    expect(kgRefusalOf(objects).cycle).toEqual(["a", "b"]);
  });

  it("ignores unknown reasons and non-API errors", () => {
    expect(kgRefusalOf(new ApiError("x", 500, { error: { details: { reason: "nope" } } }))).toEqual({ reason: null, cycle: [] });
    expect(kgRefusalOf(new Error("boom"))).toEqual({ reason: null, cycle: [] });
    expect(kgRefusalOf(new ApiError("x", 503, "plain"))).toEqual({ reason: null, cycle: [] });
  });
});
