import { describe, expect, it } from "vitest";

import { appMayConnect } from "./localAddress";

const may = (url: string) => appMayConnect(new URL(url));

describe("addresses the app may connect to", () => {
  it("takes https anywhere", () => {
    expect(may("https://books.example/opds")).toBe(true);
    expect(may("https://203.0.113.5/opds")).toBe(true);
  });

  it.each([
    "http://localhost:8083/opds",
    "http://calibre:8083/opds",
    "http://NAS.local/opds",
    "http://127.0.0.1",
    "http://10.0.0.5",
    "http://172.16.0.1",
    "http://172.31.255.1",
    "http://192.168.1.20:8080",
    "http://169.254.1.1",
    "http://100.64.0.1",
    "http://[::1]:8083",
    "http://[fd12:3456::1]",
    "http://[fe80::1]",
  ])("takes http on the local network: %s", (url) => {
    expect(may(url)).toBe(true);
  });

  it.each([
    "http://books.example/opds",
    "http://203.0.113.5",
    "http://172.15.0.1",
    "http://172.32.0.1",
    "http://192.169.1.1",
    "http://100.128.0.1",
    "http://11.0.0.1",
    "http://[2001:db8::1]",
    // Names made to look local.
    "http://192.168.1.20.evil.example",
    "http://10.evil.example",
    "http://nas.local.evil.example",
    "http://localhost.evil.example",
    "http://192.168.1.20@evil.example",
    "ftp://nas.local/books",
    "file:///books",
  ])("refuses %s", (url) => {
    expect(may(url)).toBe(false);
  });
});
