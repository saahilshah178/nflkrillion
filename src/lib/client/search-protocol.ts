import type { EntityType } from "../types";
import type { Suggestion } from "./search-core";

export type WorkerRequest =
  | { type: "load"; entityType: EntityType; url: string }
  | { type: "search"; id: number; entityType: EntityType; url: string; query: string };

export type WorkerResponse =
  | { type: "ready"; entityType: EntityType }
  | { type: "results"; id: number; results: Suggestion[] }
  | { type: "error"; entityType: EntityType; id?: number; message: string };
