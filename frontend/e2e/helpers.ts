import { test } from "@playwright/test";

/** The transfer panel's desktop card (downloads, imports, uploads). */
export function transferPanel(page: import("@playwright/test").Page) {
  return page.getByRole("region", { name: "Transfers" });
}

export const ADMIN = {
  username: process.env.E2E_ADMIN_USERNAME ?? "e2e-admin",
  password: process.env.E2E_ADMIN_PASSWORD ?? "e2e-password-123",
};

/** Cookie state written by global-setup, consumed via test.use(). */
export const ADMIN_STATE = "e2e/.auth/admin.json";

export const LIBRARY_NAME = "E2E Library";

/** For a spec with a route that rewrites the server's answers. The reader
 *  fetches ahead of the page, so such a route can still be waiting for an
 *  answer when its test ends; its error would fail that test, or the next. */
export function unrouteAfterEach() {
  test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));
}
