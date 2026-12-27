import { test, expect } from "@playwright/test";
import { ADMIN_STATE } from "./helpers";

/**
 * A library closed to new accounts: made so with the switch in the dialog
 * that creates it, told apart in the list, opened again where it is
 * edited; and a user's page opened before it was made does not open it.
 * (Who sees it then is the backend's: test_new_accounts.py.)
 */

test.use({ storageState: ADMIN_STATE });

test("a library is created closed to new accounts, and opened to them later", async ({
  page,
}) => {
  const name = `Closed Stacks ${Date.now()}`;
  const label = "New accounts can see this library";
  await page.goto("/libraries");
  try {
    await page.getByRole("button", { name: "New Library" }).click();
    const creating = page.getByRole("dialog", { name: "Create Library" });
    await creating.getByLabel("Name").fill(name);
    const atFirst = creating.getByRole("switch", { name: label });
    await expect(atFirst).toBeChecked();
    await atFirst.click();
    // What it means is said on asking: under the mouse here.
    const help = page.getByText("When off, only admins see it.");
    await expect(help).toHaveCount(0);
    await creating.getByRole("button", { name: /^What is this/ }).hover();
    await expect(help).toBeVisible();
    await creating.getByLabel("Name").hover();
    await expect(help).toHaveCount(0);
    await creating.getByRole("button", { name: "Create Library" }).click();

    const card = page.locator(".group", {
      has: page.getByRole("heading", { name }),
    });
    const lock = card.getByRole("img", { name: "Closed to new accounts" });
    await expect(lock).toBeVisible();

    await card.hover();
    await card.getByRole("button", { name: "More actions" }).click();
    await page.getByRole("menuitem", { name: "Edit library" }).click();
    const editing = page.getByRole("dialog", { name: "Edit library" });
    const later = editing.getByRole("switch", { name: label });
    await expect(later).not.toBeChecked();
    // Asked for on a phone, it is a tap, which leaves the switch alone.
    await editing.getByRole("button", { name: /^What is this/ }).click();
    await expect(
      page.getByText("Only for accounts created from now on."),
    ).toBeVisible();
    await expect(later).not.toBeChecked();
    await later.click();
    await editing.getByRole("button", { name: "Save" }).click();
    await expect(editing).toHaveCount(0);
    await expect(lock).toHaveCount(0);
  } finally {
    const libraries = await (await page.request.get("/api/libraries")).json();
    for (const library of libraries)
      if (library.name === name)
        await page.request.delete(`/api/libraries/${library.id}`);
  }
});

test("a user's page opened before a closed library was made leaves it closed", async ({
  page,
}) => {
  const stamp = Date.now();
  const api = page.request;
  const create = async (name: string, open: boolean): Promise<string> => {
    const response = await api.post("/api/libraries", {
      data: { name, open_to_new_users: open },
    });
    expect(response.ok()).toBeTruthy();
    return (await response.json()).id;
  };
  const made = await api.post("/api/admin/users", {
    data: { username: `stale-${stamp}`, password: "stale-password-123" },
  });
  expect(made.ok()).toBeTruthy();
  const userId = (await made.json()).id;
  const libraries: string[] = [];
  const excluded = async () => {
    const access = await (
      await api.get(`/api/admin/users/${userId}/library-access`)
    ).json();
    return libraries.map(
      (id) =>
        access.find((a: { library_id: string }) => a.library_id === id)
          .excluded,
    );
  };
  try {
    const shown = `Shown ${stamp}`;
    libraries.push(await create(shown, true));
    await page.goto(`/admin/users/${userId}`);
    const toggle = page.getByRole("button", {
      name: `Toggle access to ${shown}`,
    });
    await expect(toggle).toBeVisible();

    libraries.push(await create(`Made Meanwhile ${stamp}`, false));
    expect(await excluded()).toEqual([false, true]);
    await toggle.click();
    await expect.poll(excluded).toEqual([true, true]);
    await toggle.click();
    await expect.poll(excluded).toEqual([false, true]);
  } finally {
    await api.delete(`/api/admin/users/${userId}`);
    for (const id of libraries) await api.delete(`/api/libraries/${id}`);
  }
});
