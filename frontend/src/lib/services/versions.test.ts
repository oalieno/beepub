import { describe, expect, it, vi } from "vitest";

vi.mock("#lib/paraglide/messages.js", () => ({}));

import { findMismatch, isOlder, MIN_SERVER_VERSION } from "./versions";

const NEW_ENOUGH = { status: "ok", version: MIN_SERVER_VERSION };

describe("isOlder", () => {
  it.each([
    ["0.18.0", "0.18.1", true],
    ["0.9.0", "0.18.0", true],
    ["0.20.1", "1.0", true],
    ["1.0", "1.0.0", false],
    ["1.0", "1.0.1", true],
    ["1.10", "1.9", false],
    ["v0.18.0", "0.18.0", false],
    ["2.0", "1.9.9", false],
    ["dev", "0.18.0", false],
    ["edge", "0.18.0", false],
    ["", "1.0", false],
  ])("%s before %s: %s", (version, other, older) => {
    expect(isOlder(version, other)).toBe(older);
  });
});

describe("findMismatch", () => {
  it("has nothing to say of a server that is new enough", () => {
    expect(findMismatch(NEW_ENOUGH, "1.0")).toBeNull();
    expect(findMismatch({ status: "ok", version: "dev" }, "1.0")).toBeNull();
  });

  it("names a server that is too old", () => {
    expect(findMismatch({ status: "ok", version: "0.17.0" }, "1.0")).toEqual({
      update: "server",
      needed: MIN_SERVER_VERSION,
      current: "0.17.0",
    });
  });

  it("takes a server that does not say its version for an old one", () => {
    expect(findMismatch({ status: "ok" }, "1.0")).toEqual({
      update: "server",
      needed: MIN_SERVER_VERSION,
      current: null,
    });
  });

  it("names an app that is too old for the server", () => {
    const health = { ...NEW_ENOUGH, min_app_version: "1.2" };
    expect(findMismatch(health, "1.1.5")).toEqual({
      update: "app",
      needed: "1.2",
      current: "1.1.5",
    });
    expect(findMismatch(health, "1.2")).toBeNull();
    expect(findMismatch(health, "")).toBeNull();
  });

  it("does not judge what is not BeePub's answer", () => {
    for (const answer of [null, "ok", [], {}, { status: "up" }])
      expect(findMismatch(answer, "1.0")).toBeNull();
  });
});
