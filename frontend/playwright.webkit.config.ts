import { defineConfig, devices } from "@playwright/test";
import base from "./playwright.config";

/**
 * The reader's layout in WebKit, the engine of Safari and of the iOS app:
 * scrolled and paged, horizontal and vertical, and what keeps a book from
 * the app. The suite as a whole runs in Chromium (playwright.config.ts).
 *
 * A test in these that only Chromium can run says so and is skipped
 * (`onlyInChromium` in e2e/ng-helpers.ts).
 */
const SPECS = [
  "book-end",
  "book-mode",
  "boxes",
  "case-folded",
  "chapter-label",
  "fonts",
  "foreign-cfis",
  "illustrations",
  "images",
  "inert",
  "isolation",
  "late-styles",
  "measure",
  "navigation",
  "page-edges",
  "page-turn",
  "page-units",
  "plate",
  "progress",
  "settings",
  "strip",
  "strip-marks",
  "strip-setting",
  "strip-settle",
  "text-ahead",
  "upright-numbers",
  "vertical",
  "writing-mode",
];

export default defineConfig({
  ...base,
  // The app's service worker is there on localhost. In WebKit a request it
  // makes for the page goes past `page.route`, which many of these use.
  use: { ...base.use, serviceWorkers: "block" },
  testMatch: [
    "reader-ng.spec.ts",
    ...SPECS.map((s) => `reader-ng-${s}.spec.ts`),
  ],
  projects: [{ name: "webkit", use: { ...devices["Desktop Safari"] } }],
});
