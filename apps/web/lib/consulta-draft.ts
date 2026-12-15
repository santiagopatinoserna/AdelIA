// The consult recording, kept on the device while it is being made.
//
// MediaRecorder hands over a chunk every 10 s and the recorder kept them only
// in memory: a reload, a closed tab or a phone that killed the backgrounded
// tab lost the whole visit, which cannot be repeated (QA 2026-11-12, 6/6).
// Each chunk is now also written here, and the recorder offers to upload what
// is left the next time it opens. Since the verification QA of 2026-11-13 a
// chunk comes every second, plus one when the page is hidden or unloads: with
// 10 s chunks a reload at 15 s lost the doctor's last answer and one at 6 s
// lost the visit. The draft is cleared after a 2xx upload,
// when the professional objects (kill switch) and when she discards it, so
// audio stays on the device only while it is the one copy of a visit.
//
// Every call swallows its own failure: private mode, a full disk or a browser
// without IndexedDB must never stop a recording, they only lose this backup.
//
// A draft older than DRAFT_TTL_MS is deleted when it is read instead of
// offered. Without it, a draft that belongs to another account on a shared
// phone (never offered here, see DraftMeta.accountId) stayed on the device
// for good. Seven days is what the server keeps a consult audio whose
// transcription failed (privacy.retentionBody).
//
// One draft per account, not per browser (decided 2026-12-15). The store held
// a single draft and a new recording cleared it, so on a shared phone another
// account tapping "Grabar" erased the first one's visit before she came back
// for it, and it is the only copy. Each account now writes under its own keys
// ("<account>/meta", "<account>/chunk-000001"): its slot. Same database and
// same version, so a tab still running the previous build keeps working. The
// keys with no account are that build's, and a page with no account on it
// still uses them: the shared slot, offered to whoever its child belongs to.

const DB_NAME = "adelia-consulta";
const STORE = "draft";
const META_KEY = "meta";
export const DRAFT_TTL_MS = 7 * 24 * 60 * 60 * 1000;

export type DraftMeta = {
  mime: string;
  /** The account that recorded it, the one whose slot it is in. The draft is
   * only offered back to that account, so a shared phone never hands one
   * family's recording to another. Until 2026-12-14 the only identity was
   * `profileId`, checked against the profile list: a visit recorded while that
   * list could not be read (it fails open to empty) carried no child, was
   * never offered again, and the next "Grabar" erased it. A draft from that
   * build has no account on it and is still matched by its child. */
  accountId?: string;
  /** The child the visit is about, and the upload's child while she is still
   * one of the account's. */
  profileId: string | null;
  startedAt: number;
  /** The consent wording she accepted when she recorded. An upload days later
   * must report that version, not the one current at upload time. */
  policyVersion?: string;
  /** True once she stopped the recording herself ("Terminar y guardar"): the
   * device holds the whole visit and only the upload is missing. Without it a
   * finished visit whose upload failed went up later flagged as cut, and the
   * server then left its last sentence, usually the doctor's closing
   * instruction, out of the summary. Absent on a recording a reload, a killed
   * tab or the browser cut, and on drafts from an older build: those are cut. */
  complete?: boolean;
};

type StoredChunk = { type: string; bytes: ArrayBuffer };

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function run<T>(
  mode: IDBTransactionMode,
  body: (store: IDBObjectStore) => IDBRequest<T> | void,
): Promise<T | undefined> {
  const db = await open();
  try {
    return await new Promise<T | undefined>((resolve, reject) => {
      const tx = db.transaction(STORE, mode);
      const req = body(tx.objectStore(STORE));
      tx.oncomplete = () => resolve(req ? req.result : undefined);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}

/** Whose draft it is: the prefix of its keys. No account, the shared slot. */
export type DraftSlot = string;

export function draftSlot(accountId: string | null | undefined): DraftSlot {
  return accountId ? `${accountId}/` : "";
}

function chunkKey(slot: DraftSlot, seq: number): string {
  // Zero-padded so the keys sort in recording order.
  return `${slot}chunk-${String(seq).padStart(6, "0")}`;
}

// Built when it is needed, not at module level: this module is also imported
// while the page renders on the server, where IDBKeyRange does not exist.
function chunkRange(slot: DraftSlot): IDBKeyRange {
  return IDBKeyRange.bound(`${slot}chunk-`, `${slot}chunk-\uffff`);
}

function emptySlot(store: IDBObjectStore, slot: DraftSlot): void {
  store.delete(slot + META_KEY);
  store.delete(chunkRange(slot));
}

/** Start a new draft in this slot: whatever an earlier one of the same
 * account held is gone, and nobody else's is touched. */
export async function draftStart(slot: DraftSlot, meta: DraftMeta): Promise<void> {
  try {
    await run("readwrite", (store) => {
      emptySlot(store, slot);
      store.put(meta, slot + META_KEY);
    });
  } catch {
    /* no backup on this device; the recording itself goes on */
  }
}

export async function draftAppend(slot: DraftSlot, seq: number, chunk: Blob): Promise<void> {
  try {
    // Bytes, not the Blob: older WebKit could not store a Blob in IndexedDB.
    const stored: StoredChunk = { type: chunk.type, bytes: await chunk.arrayBuffer() };
    await run("readwrite", (store) => {
      store.put(stored, chunkKey(slot, seq));
    });
  } catch {
    /* see draftStart */
  }
}

/** She stopped it herself: mark the draft as the whole visit (DraftMeta.complete).
 * The chunks stay; only the meta is rewritten, in one transaction. */
export async function draftMarkComplete(slot: DraftSlot): Promise<void> {
  try {
    await run("readwrite", (store) => {
      const req = store.get(slot + META_KEY);
      req.onsuccess = () => {
        const meta = req.result as DraftMeta | undefined;
        if (meta) store.put({ ...meta, complete: true }, slot + META_KEY);
      };
    });
  } catch {
    /* see draftStart */
  }
}

export async function draftClear(slot: DraftSlot): Promise<void> {
  try {
    await run("readwrite", (store) => emptySlot(store, slot));
  } catch {
    /* nothing stored, nothing to clear */
  }
}

/** Delete every draft on this device older than DRAFT_TTL_MS, whoever it
 * belongs to, and chunks no meta speaks for. With a slot per account this is
 * what keeps the promise of 7 days: the next recording used to erase whatever
 * was there, and now it only replaces its own. */
async function dropExpired(now: number): Promise<void> {
  await run("readwrite", (store) => {
    const keysReq = store.getAllKeys();
    keysReq.onsuccess = () => {
      const slots = new Set(
        keysReq.result.map((key) => String(key).replace(/(meta|chunk-\d+)$/, "")),
      );
      for (const slot of slots) {
        const metaReq = store.get(slot + META_KEY);
        metaReq.onsuccess = () => {
          const meta = metaReq.result as DraftMeta | undefined;
          if (!meta || !(now - meta.startedAt < DRAFT_TTL_MS)) emptySlot(store, slot);
        };
      }
    };
  });
}

/** The interrupted recording in this slot, if it has at least one chunk.
 *
 * One readonly transaction for the meta and every chunk. It used to open the
 * database once per chunk (about 180 opens for a 30-minute visit), and the
 * recorder keeps "Grabar" disabled until this answers: a start that ran
 * first queued draftStart, whose clear() erased the visit before it was ever
 * offered. */
async function readSlot(slot: DraftSlot): Promise<StoredDraft | null> {
  try {
    const db = await open();
    let meta: DraftMeta | undefined;
    let chunks: StoredChunk[] = [];
    try {
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction(STORE, "readonly");
        const store = tx.objectStore(STORE);
        const metaReq = store.get(slot + META_KEY);
        // getAll returns values in key order: the zero-padded chunk keys
        // are the recording order.
        const chunksReq = store.getAll(chunkRange(slot));
        tx.oncomplete = () => {
          meta = metaReq.result as DraftMeta | undefined;
          chunks = (chunksReq.result ?? []) as StoredChunk[];
          resolve();
        };
        tx.onerror = () => reject(tx.error);
        tx.onabort = () => reject(tx.error);
      });
    } finally {
      db.close();
    }
    if (!meta || chunks.length === 0) return null;
    const parts: BlobPart[] = chunks.map((c) => c.bytes);
    return { slot, meta, blob: new Blob(parts, { type: meta.mime || "audio/webm" }) };
  } catch {
    return null;
  }
}

export type StoredDraft = { slot: DraftSlot; meta: DraftMeta; blob: Blob };

/** What this account can be offered: its own draft, or the one in the shared
 * slot if `isHers` says so (no account wrote it, so its child decides). What
 * has waited longer than DRAFT_TTL_MS is deleted first, not offered. */
export async function draftLoad(
  accountId: string | null,
  isHers: (meta: DraftMeta) => boolean,
  now = Date.now(),
): Promise<StoredDraft | null> {
  if (typeof indexedDB === "undefined") return null;
  try {
    await dropExpired(now);
  } catch {
    /* the reads below answer for themselves */
  }
  const own = accountId ? await readSlot(draftSlot(accountId)) : null;
  if (own) return own;
  const shared = await readSlot(draftSlot(null));
  return shared && isHers(shared.meta) ? shared : null;
}

/** The account is gone: its visit must not wait on a shared computer. The
 * shared slot goes with it unless it carries another account: nobody can tell
 * whose that audio is, and somebody else's slot is not touched. */
export async function draftClearAccount(accountId: string | null): Promise<void> {
  if (accountId) await draftClear(draftSlot(accountId));
  const shared = await readSlot(draftSlot(null));
  if (shared?.meta.accountId && shared.meta.accountId !== accountId) return;
  await draftClear(draftSlot(null));
}
