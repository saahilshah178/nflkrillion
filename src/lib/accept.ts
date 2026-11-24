/**
 * Membership filter for a question's accepted answers (`PlayPrompt.accept`).
 *
 * The browser has to know which entities fit a question, so the answer search
 * can offer only those, but the prompt must not carry the answer list itself
 * (nor priors or details). So the server sends one 32-bit key per accepted
 * answer, salted with the question id:
 *
 *   answerKey(questionId, entityId) = FNV-1a over the UTF-16 code units of
 *                                     `${questionId}\n${entityId}`, unsigned
 *   accept = base64(little-endian Uint32Array of the sorted, distinct keys)
 *
 * and the browser hashes each universe entity the same way and tests
 * membership. A non-answer can collide with a key (about n / 2^32 per entity
 * for n answers), so the filter may very rarely let one through: the server
 * stays the authority and rejects it (POST /api/answer, 422 "not-applicable").
 *
 * Pure and dependency-free: runs on the server, in the page and in the search
 * worker.
 */

export function answerKey(questionId: string, entityId: string): number {
  const text = `${questionId}\n${entityId}`;
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

/** Sorted, distinct keys of the given answers. */
export function acceptKeys(questionId: string, entityIds: Iterable<string>): Uint32Array {
  const keys = new Set<number>();
  for (const id of entityIds) keys.add(answerKey(questionId, id));
  return Uint32Array.from(keys).sort();
}

const CHUNK = 0x2000;

export function encodeAccept(questionId: string, entityIds: Iterable<string>): string {
  const keys = acceptKeys(questionId, entityIds);
  const bytes = new Uint8Array(keys.length * 4);
  const view = new DataView(bytes.buffer);
  keys.forEach((k, i) => view.setUint32(i * 4, k, true));
  let binary = "";
  for (let i = 0; i < bytes.length; i += CHUNK) binary += String.fromCharCode(...bytes.subarray(i, i + CHUNK));
  return btoa(binary);
}

/** The sorted keys of an `accept` string. Throws on text that is not a valid filter. */
export function decodeAccept(accept: string): Uint32Array {
  const binary = atob(accept);
  if (binary.length % 4 !== 0) throw new Error("accept filter has a partial key");
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const view = new DataView(bytes.buffer);
  const keys = new Uint32Array(binary.length / 4);
  for (let i = 0; i < keys.length; i++) keys[i] = view.getUint32(i * 4, true);
  // Encoded sorted; sort again so a hand-made filter still searches correctly.
  for (let i = 1; i < keys.length; i++) {
    if (keys[i] < keys[i - 1]) return keys.sort();
  }
  return keys;
}

/** Binary search in sorted keys. */
export function hasKey(keys: Uint32Array, key: number): boolean {
  let lo = 0;
  let hi = keys.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1;
    const v = keys[mid];
    if (v === key) return true;
    if (v < key) lo = mid + 1;
    else hi = mid - 1;
  }
  return false;
}

/** Whether the filter lets this entity through for this question. */
export function isAcceptedKey(keys: Uint32Array, questionId: string, entityId: string): boolean {
  return hasKey(keys, answerKey(questionId, entityId));
}
