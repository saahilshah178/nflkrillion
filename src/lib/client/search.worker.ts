/// <reference lib="webworker" />
/**
 * Answer worker: downloads one universe file per entity type on demand, builds
 * its index and resolves typed answers, all off the main thread so the page
 * stays smooth even with the 25k-row player file.
 */
import { decodeAccept } from "../accept";
import type { EntityType, PlayerUniverseFile, SimpleUniverseFile } from "../types";
import { acceptMask, buildIndex, entitiesFromFile, resolveEntry, searchMode, type SearchIndex } from "./search-core";
import type { WorkerRequest, WorkerResponse } from "./search-protocol";

const scope = self as unknown as DedicatedWorkerGlobalScope;
const indexes = new Map<EntityType, Promise<SearchIndex>>();
/** The question each entity type is currently scoped to, and which of its entities fit. */
const questionScopes = new Map<EntityType, { questionId: string; mask: Promise<Uint8Array> }>();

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
        return buildIndex(entities, alts, searchMode(type));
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
    if (msg.type === "scope") {
      // Registered before the first await, so a resolve posted right after it finds it.
      const { questionId, accept } = msg;
      const mask = load(msg.entityType, msg.url).then((index) => acceptMask(index, questionId, decodeAccept(accept)));
      mask.catch(() => {}); // reported by the resolve that needs it
      questionScopes.set(msg.entityType, { questionId, mask });
      return;
    }
    const index = await load(msg.entityType, msg.url);
    if (msg.type === "load") {
      post({ type: "ready", entityType: msg.entityType });
      return;
    }
    let allowed: Uint8Array | null = null;
    if (msg.scope !== undefined) {
      const current = questionScopes.get(msg.entityType);
      if (current?.questionId !== msg.scope) throw new Error("answer scope is not set");
      allowed = await current.mask;
    }
    post({ type: "resolved", id: msg.id, outcome: resolveEntry(index, msg.query, allowed) });
  } catch (err) {
    post({
      type: "error",
      entityType: msg.entityType,
      id: msg.type === "resolve" ? msg.id : undefined,
      message: err instanceof Error ? err.message : String(err),
    });
  }
};
