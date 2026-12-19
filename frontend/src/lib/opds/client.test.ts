import { beforeEach, describe, expect, it, vi } from "vitest";

const get = vi.fn();
const downloadEpubToLibrary = vi.fn();
vi.mock("@capacitor/core", () => ({ CapacitorHttp: { get } }));
vi.mock("#lib/services/epubDownload.ts", () => ({ downloadEpubToLibrary }));
vi.mock("#lib/services/localLibrary.ts", () => ({
  DuplicateBookError: class extends Error {},
  InvalidEpubError: class extends Error {},
}));

const { credentialsOf, fetchImageDataUri, fetchSearchTemplate } =
  await import("./client");
const { downloadAndImport } = await import("./download");

const signIn = credentialsOf({
  url: "https://books.example/opds",
  username: "ada",
  password: "lovelace",
})!;

/** Whether what was sent to `url` held the password, by each way there is
 *  of asking a catalog for something. */
async function signedIn(url: string, creds = signIn): Promise<boolean[]> {
  get.mockReset().mockResolvedValue({ status: 200, data: "AA==", headers: {} });
  downloadEpubToLibrary.mockReset().mockResolvedValue({ id: "1" });
  await fetchImageDataUri(url, creds);
  await fetchSearchTemplate(url, creds);
  await downloadAndImport(
    { title: "A", epubUrl: url } as Parameters<typeof downloadAndImport>[0],
    creds,
  );
  // Asked for either way: another site's file is still fetched.
  expect(get.mock.calls.map(([o]) => o.url)).toEqual([url, url]);
  expect(downloadEpubToLibrary.mock.calls[0][0].url).toBe(url);
  return [...get.mock.calls, ...downloadEpubToLibrary.mock.calls].map(
    ([o]) => "Authorization" in o.headers,
  );
}

const ALL = [true, true, true];
const NONE = [false, false, false];

describe("a catalog's password", () => {
  beforeEach(() => vi.spyOn(console, "error").mockImplementation(() => {}));

  it("goes to the catalog's own address", async () => {
    expect(await signedIn("https://books.example/get/1.epub")).toEqual(ALL);
    expect(await signedIn("https://books.example:443/cover/1")).toEqual(ALL);
  });

  it("goes to no other: another site, port, subdomain, or plain http", async () => {
    for (const url of [
      "https://cdn.example/1.epub",
      "https://books.example.evil.example/1.epub",
      "https://books.example@evil.example/1.epub",
      "https://files.books.example/1.epub",
      "https://books.example:8443/1.epub",
      "http://books.example/1.epub",
    ])
      expect(await signedIn(url), url).toEqual(NONE);
  });

  it("follows a catalog that has moved from http to https", async () => {
    const old = credentialsOf({
      url: "http://books.example/opds",
      username: "ada",
    })!;
    expect(await signedIn("https://books.example/1.epub", old)).toEqual(ALL);
    expect(await signedIn("https://books.example:8443/1", old)).toEqual(NONE);
  });

  it("is none where the catalog has no sign-in", () => {
    expect(
      credentialsOf({ url: "https://books.example", username: null }),
    ).toBe(undefined);
  });
});
