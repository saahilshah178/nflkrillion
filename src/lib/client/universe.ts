/**
 * Browser-side access to the entity universe for answer search.
 *
 * Files are fetched lazily per entity type and indexed inside a Web Worker
 * (falling back to idle-time indexing on the main thread when workers are
 * unavailable). Each type is loaded at most once per page.
 *
 * A search can be scoped to a question (SearchScope, from PlayPrompt): then
 * only entities that pass the question's accept filter are suggested, and the
 * outcome says which matches were left out.
 */
import { decodeAccept } from "../accept";
import type { EntityType } from "../types";
import type { SearchIndex, SearchOutcome } from "./search-core";
import type { WorkerRequest, WorkerResponse } from "./search-protocol";

export type { SearchOutcome, Suggestion } from "./search-core";

/** The question a search is for: its id and its accept filter (PlayPrompt.id / .accept). */
export interface SearchScope {
  questionId: string;
  accept: string;
}

const FILES: Record<EntityType, string> = {
  player: "/universe/players.json",
  team: "/universe/teams.json",
  coach: "/universe/coaches.json",
  college: "/universe/colleges.json",
  season: "/universe/seasons.json",
  superbowl: "/universe/superbowls.json",
};

interface Engine {
  load(type: EntityType): Promise<void>;
  search(type: EntityType, query: string, scope?: SearchScope): Promise<SearchOutcome>;
}

const sameScope = (a: SearchScope | undefined, b: SearchScope) =>
  a !== undefined && a.questionId === b.questionId && a.accept === b.accept;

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
  const searches = new Map<number, { resolve: (r: SearchOutcome) => void; reject: (e: Error) => void }>();
  /** The scope the worker currently holds for each entity type. */
  const scopes = new Map<EntityType, SearchScope>();

  worker.onmessage = (event: MessageEvent<WorkerResponse>) => {
    const msg = event.data;
    if (msg.type === "ready") loads.get(msg.entityType)?.resolve();
    else if (msg.type === "results") {
      searches.get(msg.id)?.resolve(msg.outcome);
      searches.delete(msg.id);
    } else {
      const err = new Error(msg.message);
      if (msg.id !== undefined) {
        searches.get(msg.id)?.reject(err);
        searches.delete(msg.id);
      }
      // Whatever failed, set the scope again before the next scoped search.
      scopes.delete(msg.entityType);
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
    search(type, query, scope) {
      const id = nextId++;
      return new Promise<SearchOutcome>((resolve, reject) => {
        searches.set(id, { resolve, reject });
        if (scope && !sameScope(scopes.get(type), scope)) {
          scopes.set(type, scope);
          send({ type: "scope", entityType: type, url: FILES[type], questionId: scope.questionId, accept: scope.accept });
        }
        send({ type: "search", id, entityType: type, url: FILES[type], query, scope: scope?.questionId });
      });
    },
  };
}

function mainThreadEngine(): Engine {
  type Core = typeof import("./search-core");
  const indexes = new Map<EntityType, Promise<{ index: SearchIndex; core: Core }>>();
  const masks = new Map<EntityType, { scope: SearchScope; mask: Uint8Array }>();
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
              resolve({ index: core.buildIndex(entities, alts, core.searchMode(type)), core });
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
    search: (type, query, scope) =>
      get(type).then(({ index, core }) => {
        let allowed: Uint8Array | null = null;
        if (scope) {
          let hit = masks.get(type);
          if (!hit || !sameScope(hit.scope, scope)) {
            hit = { scope, mask: core.acceptMask(index, scope.questionId, decodeAccept(scope.accept)) };
            masks.set(type, hit);
          }
          allowed = hit.mask;
        }
        return core.searchScoped(index, query, allowed);
      }),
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

/** Search one universe; with a scope, only entities that fit that question are results. */
export async function searchUniverse(type: EntityType, query: string, scope?: SearchScope): Promise<SearchOutcome> {
  const e = getEngine();
  await e.load(type);
  return e.search(type, query, scope);
}
