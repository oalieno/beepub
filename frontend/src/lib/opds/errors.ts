import type { BlockedConnection } from "#lib/api/errors.ts";

/** Of a server catalog:
 *  - blocked: the server does not connect there (`blocked` says where)
 *  - outside: not an address of the catalog */
export type OpdsErrorKind =
  "auth" | "http" | "network" | "parse" | "blocked" | "outside";

/** Typed transport/parse failure; the UI translates by `kind`. */
export class OpdsError extends Error {
  constructor(
    public readonly kind: OpdsErrorKind,
    public readonly status?: number,
    cause?: unknown,
    /** `redirected`: to another host than the catalog's, whose name only
     *  admins are given. */
    public readonly blocked?: BlockedConnection & { redirected?: boolean },
  ) {
    super(`OPDS ${kind} error${status ? ` (${status})` : ""}`, { cause });
    this.name = "OpdsError";
  }
}
