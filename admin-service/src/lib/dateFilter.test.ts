import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { formatAdminDate, matchesDateRange } from "./dateFilter";

// Node's types are not installed here.
declare const process: { env: Record<string, string | undefined> };

describe("matchesDateRange", () => {
  const zone = process.env.TZ;
  beforeEach(() => { process.env.TZ = "UTC"; });
  afterEach(() => { if (zone === undefined) delete process.env.TZ; else process.env.TZ = zone; });

  it("uses the day the table shows, in the admin's time zone", () => {
    process.env.TZ = "Asia/Ho_Chi_Minh";
    const lateUtc = "2026-05-09T20:00:00Z"; // 03:00 on 10 May in Vietnam
    expect(formatAdminDate(lateUtc, "en")).toBe("10/05/2026");
    expect(matchesDateRange(lateUtc, "2026-05-10", "2026-05-10")).toBe(true);
    expect(matchesDateRange(lateUtc, "2026-05-09", "2026-05-09")).toBe(false);
  });

  it("matches everything when no date range is set", () => {
    expect(matchesDateRange(null, "", "")).toBe(true);
    expect(matchesDateRange(undefined)).toBe(true);
    expect(matchesDateRange("2026-05-10T12:00:00Z", "", "")).toBe(true);
  });

  it("filters by dateFrom and dateTo inclusively", () => {
    expect(matchesDateRange("2026-05-10T00:00:00Z", "2026-05-10", "2026-05-15")).toBe(true);
    expect(matchesDateRange("2026-05-15T23:59:59Z", "2026-05-10", "2026-05-15")).toBe(true);
    expect(matchesDateRange("2026-05-09T23:59:59Z", "2026-05-10", "2026-05-15")).toBe(false);
    expect(matchesDateRange("2026-05-16T00:00:00Z", "2026-05-10", "2026-05-15")).toBe(false);
    expect(matchesDateRange(null, "2026-05-10", "")).toBe(false);
  });
});

describe("formatAdminDate", () => {
  it("formats valid ISO dates and returns dash for empty or invalid values", () => {
    expect(formatAdminDate(null)).toBe("—");
    expect(formatAdminDate("not-a-date")).toBe("—");
    expect(formatAdminDate("2026-05-10T10:00:00Z", "vi")).toContain("2026");
  });
});
