/** The hosts on its private network that the server may reach (admins). */
import type { OutboundAccess } from "#lib/types.ts";
import { del, get, post } from "./client";

const base = "/admin/outbound";

export const outboundApi = {
  get: () => get(base) as Promise<OutboundAccess>,
  /** A host name, an IP address or a network; counts at once. */
  allow: (entry: string) =>
    post(`${base}/allowed`, { entry }) as Promise<OutboundAccess>,
  remove: (entry: string) =>
    del(
      `${base}/allowed?entry=${encodeURIComponent(entry)}`,
    ) as Promise<OutboundAccess>,
};
