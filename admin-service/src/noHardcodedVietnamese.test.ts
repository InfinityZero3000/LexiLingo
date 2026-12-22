/// <reference types="vite/client" />
import { describe, expect, it } from "vitest";

// The admin defaults to English, so Vietnamese written into a component reaches
// every admin whatever language they chose. Text belongs in lib/i18n.
const VIETNAMESE =
  /[\u00C0-\u00C3\u00C8-\u00CA\u00CC\u00CD\u00D2-\u00D5\u00D9\u00DA\u00DD\u00E0-\u00E3\u00E8-\u00EA\u00EC\u00ED\u00F2-\u00F5\u00F9\u00FA\u00FD\u0102\u0103\u0110\u0111\u0128\u0129\u0168\u0169\u01A0\u01A1\u01AF\u01B0\u1EA0-\u1EF9]/;

// Lines allowed per file, each with the reason it is not interface text.
const ALLOWED: Record<string, { lines: number; reason: string }> = {
  "components/CourseImportModal.tsx": {
    lines: 21,
    reason: "the text import format's Vietnamese keywords (Mô tả, Ngôn ngữ…), their parser and the Vietnamese sample",
  },
  "components/CreateRoleDialog.tsx": { lines: 1, reason: "strips đ when building a slug" },
  "pages/CategoriesPage.tsx": { lines: 1, reason: "strips đ when building a slug" },
  "lib/badgeSuggestions.ts": { lines: 1, reason: "strips đ when building a slug" },
  "lib/topicForm.ts": { lines: 1, reason: "copy suffix appended to the Vietnamese title of the content" },
  "pages/CoursesPage.tsx": { lines: 1, reason: "the name of the Vietnamese language, written in it" },
};

const sources = import.meta.glob(
  ["./**/*.ts", "./**/*.tsx", "!./**/*.test.ts", "!./**/*.test.tsx", "!./lib/i18n/**"],
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>;

describe("admin interface text", () => {
  it("is not hard-coded in Vietnamese", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(50);
    const found: string[] = [];
    for (const [key, text] of Object.entries(sources)) {
      const path = key.slice(2);
      const hits = text.split("\n").flatMap((line, i) => (VIETNAMESE.test(line) ? [`${path}:${i + 1}: ${line.trim()}`] : []));
      const allowed = ALLOWED[path]?.lines ?? 0;
      if (hits.length > allowed) found.push(...hits);
    }
    expect(found, "Move these strings into lib/i18n/vi.ts and en.ts").toEqual([]);
  });
});
