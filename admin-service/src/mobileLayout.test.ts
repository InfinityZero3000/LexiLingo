// jsdom does no layout, so these pin the rules whose absence broke pages at 390px.
import { describe, expect, it } from "vitest";
// @ts-expect-error the app tsconfig carries no node types; only this test reads a file
import { readFileSync } from "node:fs";


// @ts-expect-error see above
const css: string = readFileSync(`${process.cwd()}/src/styles.css`, "utf8");

describe("narrow-screen styles", () => {
  it("keeps phone dialogs within the available viewport and enlarges row controls", () => {
    expect(css).toMatch(/\.modal-content\s*\{[^}]*margin: 0 !important;[^}]*100dvh/);
    expect(css).toMatch(/\.table-actions \.row-action,[^{]+\{[^}]*min-width: 44px;[^}]*min-height: 44px;/);
  });

  it("never breaks table cells letter by letter", () => {
    expect(css).not.toMatch(/\.panel t[dh][^{}]*\{[^}]*word-break:\s*break-all/);
  });

  it("resets the filter bar's width-based flex-basis once it stacks into a column", () => {
    expect(css).toMatch(/\.filter-bar > \.search-input,\s*\.filter-bar > \.filter-search-form,[^{]*\{\s*flex: 0 0 auto;/);
  });

  it("lets a single-column grid shrink below its widest child", () => {
    expect(css).toMatch(/\.grid-2 \{[^}]*minmax\(0, 1fr\) !important/);
  });

  it("sizes stacked section titles to their content on mobile", () => {
    expect(css).toMatch(
      /@media \(max-width: 768px\) \{\s*\.section-header \{[^}]*flex-direction: column[^}]*\}\s*\.section-header-main \{\s*flex-basis: auto;/,
    );
  });

  it("keeps form checkboxes horizontal instead of inheriting .form label column layout", () => {
    expect(css).toMatch(/\.form label\.checkbox\s*\{[^}]*flex-direction:\s*row/);
  });

  it("gives modal dialogs a wider default max-width and avoids capping tablet modals at 600px", () => {
    expect(css).toMatch(/\.modal-content\s*\{[^}]*max-width:\s*680px/);
    expect(css).not.toMatch(/max-width:\s*600px !important/);
  });
});
