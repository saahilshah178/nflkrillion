import type { EntityType } from "../types";
import type { EntryOutcome } from "./search-core";

/**
 * Messages between the page and the answer worker.
 *
 * An answer is resolved for one question. The page sends the question's accept
 * filter once ("scope"), the worker turns it into a mask over the universe and
 * keeps it as the current scope of that entity type; "resolve" then only names
 * the question (`scope`), so nothing is re-sent or re-hashed per answer.
 */
export type WorkerRequest =
  | { type: "load"; entityType: EntityType; url: string }
  | { type: "scope"; entityType: EntityType; url: string; questionId: string; accept: string }
  | { type: "resolve"; id: number; entityType: EntityType; url: string; query: string; scope?: string };

export type WorkerResponse =
  | { type: "ready"; entityType: EntityType }
  | { type: "resolved"; id: number; outcome: EntryOutcome }
  | { type: "error"; entityType: EntityType; id?: number; message: string };
