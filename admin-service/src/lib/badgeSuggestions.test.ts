import { describe, expect, it } from "vitest";
import { badgeFileError, MAX_BADGE_UPLOAD_BYTES, suggestBadgeFromFilename } from "./badgeSuggestions";

const fields = (name: string) => suggestBadgeFromFilename(name).fields;

describe("badge metadata inferred from filenames", () => {
  it("uses the 30-day target rather than the older shared 14-day image mapping", () => {
    expect(fields("streak30.png")).toMatchObject({ slug: "month_master", condition_type: "reach_streak", condition_value: 30, category: "streak" });
  });

  it("keeps both existing achievements that share the common lesson artwork as candidates", () => {
    expect(suggestBadgeFromFilename("common-lesson.png").candidates.map(p => p.slug)).toEqual(["first_steps", "dedicated_learner"]);
  });

  it.each([
    ["100%.png", "perfectionist", "perfect_score", 1],
    ["lv500.png", "level_500", "numeric_level", 500],
    ["xp-hunter.png", "xp_hunter", "xp_earned", 500],
    ["streak14.png", "two_weeks_strong", "reach_streak", 14],
    ["game-champion.png", "game_champion", "game_complete", 100],
    ["review-keeper.png", "review_keeper", "vocab_reviewed", 100],
    ["BADGE_STREAK_30day_rare.PNG", "month_master", "reach_streak", 30],
    ["common-lesson_1024x1024 (1).PNG", "first_steps", "lesson_complete", 1],
  ])("recognizes %s", (filename, slug, condition_type, condition_value) => {
    expect(fields(filename)).toMatchObject({ slug, condition_type, condition_value });
  });

  it("takes a seeded news badge's goal from the catalog", () => {
    expect(fields("news-explorer.png")).toMatchObject({ name: "News Explorer", category: "news", rarity: "rare", condition_type: "news_quiz", condition_value: 10, is_hidden: false });
  });

  it("suggests category and readable name without inventing a goal for an unseeded badge", () => {
    expect(fields("news-legend.png")).toMatchObject({ name: "News Legend", category: "news", rarity: "legendary", condition_type: "", is_hidden: true });
  });

  it("keeps unknown images editable and hidden until their unlock goal is reviewed", () => {
    expect(fields("my_custom_badge.webp")).toMatchObject({ name: "My Custom Badge", slug: "my_custom_badge", condition_type: "", is_hidden: true });
  });

  it.each(["game-constructor.png", "review-constructor.png", "constructor-starter.png", "__proto__.png", "toString.png"])("does not read inherited properties for %s", name => {
    const result = suggestBadgeFromFilename(name);
    expect(result.recognized).toBe(false);
    expect(result.fields.condition_type).toBe("");
    expect(typeof result.fields.condition_value).toBe("number");
    expect(typeof result.fields.category).toBe("string");
    expect(typeof result.fields.rarity).toBe("string");
  });
});

describe("badge file validation", () => {
  it.each([
    ["badge.png", "image/png"], ["badge.JPG", "image/jpeg"], ["badge.webp", "image/webp"], ["badge.png", ""],
  ])("accepts %s with browser MIME %s", (name, type) => expect(badgeFileError({ name, type, size: 12 })).toBeNull());
  it("accepts the exact maximum size", () => expect(badgeFileError({ name: "badge.png", type: "image/png", size: MAX_BADGE_UPLOAD_BYTES })).toBeNull());
  it("rejects an oversized file", () => expect(badgeFileError({ name: "badge.png", type: "image/png", size: MAX_BADGE_UPLOAD_BYTES + 1 })).toBe("size"));
  it("rejects empty files", () => expect(badgeFileError({ name: "badge.png", type: "image/png", size: 0 })).toBe("empty"));
  it.each([["badge.svg", "image/svg+xml"], ["badge.png", "image/jpeg"], ["badge", "image/png"]])("rejects %s with MIME %s", (name, type) => expect(badgeFileError({ name, type, size: 10 })).toBe("type"));
});
