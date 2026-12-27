import net from "node:net";
import tls from "node:tls";
import { test, expect } from "@playwright/test";

/** What nginx and the backend together make of a request that is too
 *  large, or that nobody signed (nginx/nginx.conf, backend/app/
 *  body_limits.py, backend/app/sign_in_first.py). */

const MB = 1024 * 1024;

for (const path of ["/", "/api/auth/login", "/opds/x", "/kosync/x"]) {
  test(`a large request to ${path} is refused`, async ({ request }) => {
    const response = await request.post(path, {
      headers: { "Content-Type": "application/json" },
      data: Buffer.alloc(3 * MB, "x"),
    });
    expect(response.status()).toBe(413);
  });
}

/** The first line of the answer to a request of which only the headers
 *  are ever sent. */
function answerToHeaders(baseURL: string, headers: string[]): Promise<string> {
  const url = new URL(baseURL);
  const secure = url.protocol === "https:";
  const port = Number(url.port) || (secure ? 443 : 80);
  const socket = secure
    ? tls.connect({ host: url.hostname, port, servername: url.hostname })
    : net.connect({ host: url.hostname, port });
  return new Promise((resolve, reject) => {
    socket.setTimeout(10_000, () => {
      socket.destroy();
      reject(new Error("no answer before the rest was sent"));
    });
    socket.on("error", reject);
    socket.once("data", (data) => {
      socket.destroy();
      resolve(data.toString().split("\r\n")[0]);
    });
    socket.write(
      [...headers, `Host: ${url.host}`, "", ""].join("\r\n"),
      "latin1",
    );
  });
}

for (const [path, size] of [
  ["/api/books", 400 * MB],
  ["/api/books/00000000-0000-4000-8000-000000000000/cover", 4 * MB],
  ["/api/books/00000000-0000-4000-8000-000000000000/sync", 4 * MB],
] as const) {
  test(`${path} asks for a login before the rest is sent`, async ({
    baseURL,
  }) => {
    const answer = await answerToHeaders(baseURL!, [
      `POST ${path} HTTP/1.1`,
      "Content-Type: multipart/form-data; boundary=x",
      `Content-Length: ${size}`,
    ]);
    expect(answer).toContain("401");
  });
}
