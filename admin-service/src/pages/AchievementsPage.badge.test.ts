import { describe, expect, it, vi } from "vitest";

vi.mock("../lib/env", () => ({ ENV: { backendUrl: "https://api.example/api/v1" } }));
vi.mock("../lib/adminApi", () => ({}));

import { badgeImgUrl } from "./AchievementsPage";

describe("badgeImgUrl", () => {
  it("serves an uploaded badge from the backend media path, not the CDN", () => {
    expect(badgeImgUrl({ slug: "x", badge_icon: "/media/badges/abc123.png" })).toBe(
      "https://api.example/media/badges/abc123.png",
    );
  });

  it("still serves static uploads and bare bundled filenames as before", () => {
    expect(badgeImgUrl({ badge_icon: "/static/badges/a.png" })).toBe("https://api.example/static/badges/a.png");
    expect(badgeImgUrl({ badge_icon: "lv500.png" })).toContain("cdn.jsdelivr.net");
  });
});
