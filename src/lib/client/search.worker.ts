/// <reference lib="webworker" />
/**
 * Search worker: downloads one universe file per entity type on demand,
 * builds its index and answers queries, all off the main thread so typing
 * stays smooth even with the 25k-row player file.
 */
import type { EntityType, PlayerUniverseFile, SimpleUniverseFile } from "../types";
import { buildIndex, entitiesFromFile, search, type SearchIndex } from "./search-core";
import type { WorkerRequest, WorkerResponse } from "./search-protocol";

const scope = self as unknown as DedicatedWorkerGlobalScope;
const indexes = new Map<EntityType, Promise<SearchIndex>>();

function load(type: EntityType, url: string): Promise<SearchIndex> {
  let pending = indexes.get(type);
  if (!pending) {
    pending = fetch(url)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<PlayerUniverseFile | SimpleUniverseFile>;
      })
      .then((file) => {
        const { entities, alts } = entitiesFromFile(type, file);
        return buildIndex(entities, alts);
      });
    pending.catch(() => indexes.delete(type));
    indexes.set(type, pending);
  }
  return pending;
}

const post = (msg: WorkerResponse) => scope.postMessage(msg);

scope.onmessage = async (event: MessageEvent<WorkerRequest>) => {
  const msg = event.data;
  try {
    const index = await load(msg.entityType, msg.url);
    if (msg.type === "load") post({ type: "ready", entityType: msg.entityType });
    else post({ type: "results", id: msg.id, results: search(index, msg.query) });
  } catch (err) {
    post({
      type: "error",
      entityType: msg.entityType,
      id: msg.type === "search" ? msg.id : undefined,
      message: err instanceof Error ? err.message : String(err),
    });
  }
};
