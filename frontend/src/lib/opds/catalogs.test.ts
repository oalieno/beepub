import { afterEach, describe, expect, it, vi } from "vitest";

import { blockedIn } from "#lib/api/errors.ts";
import { saveCatalog } from "./catalogs";
import {
  fetchServerFeed,
  fetchServerSearchTemplate,
  importToServer,
} from "./serverCatalogs";
import type { OpdsBookEntry } from "./parse";

function serverAnswers(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(JSON.stringify(body), {
          status,
          headers: { "Content-Type": "application/json" },
        }),
    ),
  );
}

const blocked = {
  code: "outbound_blocked",
  detail: "opds:blocked",
  reason: "private",
  host: "nas.lan",
  redirected: false,
};

afterEach(() => vi.unstubAllGlobals());

describe("a server catalog", () => {
  it.each([
    ["opds:outside", "outside"],
    ["opds:auth", "auth"],
    ["opds:too_large", "network"],
  ])("tells what %s means", async (detail, kind) => {
    serverAnswers(403, { detail });
    await expect(fetchServerFeed("1")).rejects.toMatchObject({ kind });
  });

  it("says where the server did not connect", async () => {
    serverAnswers(403, blocked);
    const told = { kind: "blocked", blocked };
    await expect(fetchServerFeed("1")).rejects.toMatchObject(told);
    // Not taken for a catalog that has no search.
    await expect(
      fetchServerSearchTemplate("1", "http://nas.lan/search"),
    ).rejects.toMatchObject(told);
  });

  it("names the host to allow when it cannot be saved", async () => {
    serverAnswers(409, { ...blocked, detail: "…" });
    const error = await saveCatalog("server", null, {
      name: "Home",
      url: "http://nas.lan/opds",
    }).catch((e: Error) => e);
    expect(blockedIn(error)).toMatchObject({
      host: "nas.lan",
      reason: "private",
    });
    expect((error as Error).message).toContain("nas.lan");
  });

  it("says why a file did not become a book", async () => {
    serverAnswers(400, { detail: "Not a book", code: "not_known_here" });
    const entry = {
      title: "Tides",
      downloads: [{ href: "http://nas.lan/1", type: "text/plain" }],
    } as OpdsBookEntry;
    await expect(importToServer("1", entry, "2")).rejects.toThrow("Not a book");
  });
});
