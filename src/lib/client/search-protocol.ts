import type { EntityType } from "../types";
import type { SearchOutcome } from "./search-core";

/**
 * Messages between the page and the search worker.
 *
 * A search can be scoped to one question. The page sends the question's accept
 * filter once ("scope"), the worker turns it into a mask over the universe and
 * keeps it as the current scope of that entity type; searches then only name
 * the question (`scope`), so nothing is re-sent or re-hashed per keystroke.
 */
export type WorkerRequest =
  | { type: "load"; entityType: EntityType; url: string }
  | { type: "scope"; entityType: EntityType; url: string; questionId: string; accept: string }
  | { type: "search"; id: number; entityType: EntityType; url: string; query: string; scope?: string };

export type WorkerResponse =
  | { type: "ready"; entityType: EntityType }
  | { type: "results"; id: number; outcome: SearchOutcome }
  | { type: "error"; entityType: EntityType; id?: number; message: string };
