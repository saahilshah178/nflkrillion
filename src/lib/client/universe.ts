/**
 * Browser-side access to the entity universe for answer search.
 *
 * Files are fetched lazily per entity type and indexed inside a Web Worker
 * (falling back to idle-time indexing on the main thread when workers are
 * unavailable). Each type is loaded at most once per page.
 */
import type { EntityType } from "../types";
import type { SearchIndex, Suggestion } from "./search-core";
import type { WorkerRequest, WorkerResponse } from "./search-protocol";

export type { Suggestion } from "./search-core";

const FILES: Record<EntityType, string> = {
  player: "/universe/players.json",
  team: "/universe/teams.json",
  coach: "/universe/coaches.json",
  college: "/universe/colleges.json",
};

interface Engine {
  load(type: EntityType): Promise<void>;
  search(type: EntityType, query: string): Promise<Suggestion[]>;
}

function workerEngine(): Engine | null {
  if (typeof Worker === "undefined") return null;
  let worker: Worker;
  try {
    worker = new Worker(new URL("./search.worker.ts", import.meta.url), { type: "module" });
  } catch {
    return null;
  }
  let nextId = 1;
  const loads = new Map<EntityType, { promise: Promise<void>; resolve: () => void; reject: (e: Error) => void }>();
  const searches = new Map<number, { resolve: (r: Suggestion[]) => void; reject: (e: Error) => void }>();

  worker.onmessage = (event: MessageEvent<WorkerResponse>) => {
    const msg = event.data;
    if (msg.type === "ready") loads.get(msg.entityType)?.resolve();
    else if (msg.type === "results") {
      searches.get(msg.id)?.resolve(msg.results);
      searches.delete(msg.id);
    } else {
      const err = new Error(msg.message);
      if (msg.id !== undefined) {
        searches.get(msg.id)?.reject(err);
        searches.delete(msg.id);
      }
      const pending = loads.get(msg.entityType);
      if (pending) {
        loads.delete(msg.entityType);
        pending.reject(err);
      }
    }
  };

  const send = (msg: WorkerRequest) => worker.postMessage(msg);

  return {
    load(type) {
      const existing = loads.get(type);
      if (existing) return existing.promise;
      let resolve!: () => void;
      let reject!: (e: Error) => void;
      const promise = new Promise<void>((res, rej) => {
        resolve = res;
        reject = rej;
      });
      promise.catch(() => {});
      loads.set(type, { promise, resolve, reject });
      send({ type: "load", entityType: type, url: FILES[type] });
      return promise;
    },
    search(type, query) {
      const id = nextId++;
      return new Promise<Suggestion[]>((resolve, reject) => {
        searches.set(id, { resolve, reject });
        send({ type: "search", id, entityType: type, url: FILES[type], query });
      });
    },
  };
}

function mainThreadEngine(): Engine {
  const indexes = new Map<EntityType, Promise<{ index: SearchIndex; run: typeof import("./search-core").search }>>();
  const get = (type: EntityType) => {
    let pending = indexes.get(type);
    if (!pending) {
      pending = Promise.all([import("./search-core"), fetch(FILES[type]).then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })]).then(
        ([core, file]) =>
          new Promise((resolve) => {
            const idle = (cb: () => void) =>
              "requestIdleCallback" in window ? window.requestIdleCallback(cb, { timeout: 500 }) : setTimeout(cb, 0);
            idle(() => {
              const { entities, alts } = core.entitiesFromFile(type, file);
              resolve({ index: core.buildIndex(entities, alts), run: core.search });
            });
          }),
      );
      pending.catch(() => indexes.delete(type));
      indexes.set(type, pending);
    }
    return pending;
  };
  return {
    load: (type) => get(type).then(() => undefined),
    search: (type, query) => get(type).then(({ index, run }) => run(index, query)),
  };
}

let engine: Engine | null = null;
function getEngine(): Engine {
  if (!engine) engine = workerEngine() ?? mainThreadEngine();
  return engine;
}

/** Start downloading and indexing a universe; resolves when it can be searched. */
export function preloadUniverse(type: EntityType): Promise<void> {
  return getEngine().load(type);
}

export async function searchUniverse(type: EntityType, query: string): Promise<Suggestion[]> {
  const e = getEngine();
  await e.load(type);
  return e.search(type, query);
}

export const ENTITY_NOUN: Record<EntityType, string> = {
  player: "player",
  team: "team",
  coach: "coach",
  college: "college",
};
