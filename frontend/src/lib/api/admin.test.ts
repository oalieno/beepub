import { beforeEach, describe, expect, it, vi } from "vitest";
import { adminApi } from "./admin";
import { get, put } from "./client";

vi.mock("./client", () => ({
  get: vi.fn(),
  put: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
}));

const library = (id: string, excluded: boolean) => ({
  library_id: id,
  library_name: id,
  excluded,
  open_to_new_users: !excluded,
});

/** What the last write left closed. */
const written = () =>
  (vi.mocked(put).mock.lastCall![1] as { excluded_library_ids: string[] })
    .excluded_library_ids;

describe("setLibraryAccess", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // As it is now: "new" was made, closed, after the caller last looked.
    vi.mocked(get).mockResolvedValue([
      library("a", false),
      library("b", true),
      library("new", true),
    ]);
  });

  it("keeps a library closed that the caller does not know of", async () => {
    const access = await adminApi.setLibraryAccess("u", ["a"], true);
    expect(written()).toEqual(["a", "b", "new"]);
    expect(access.map((a) => a.excluded)).toEqual([true, true, true]);

    // (Nor does opening all the ones shown open it.)
    await adminApi.setLibraryAccess("u", ["a", "b"], false);
    expect(written()).toEqual(["new"]);
  });

  it("leaves out a library that is gone", async () => {
    await adminApi.setLibraryAccess("u", ["a", "deleted"], true);
    expect(written()).toEqual(["a", "b", "new"]);
  });
});
