/**
 * RAKSHA offline persistence — IndexedDB (with a localStorage fallback for
 * environments without IDB).
 *
 * Database: "raksha-offline"
 *  - sync_ops        pending/synced/failed operation queue (idempotent by op id)
 *  - cached_patients permitted patient profiles for offline field workflows
 *  - meta            sync metadata (last warm, sync watermark, …)
 *
 * Rules:
 *  - PostgreSQL stays authoritative; this DB is cache + queue only.
 *  - Queued ops are only ever removed after the server CONFIRMS success.
 *  - No API responses, tokens or passwords are stored here.
 */
import type { SyncOp } from "./types";

const DB_NAME = "raksha-offline";
const DB_VERSION = 3;
const OPS = "sync_ops";
const PATIENTS = "cached_patients";
const REFERRALS = "cached_referrals";
const FOLLOWUPS = "cached_followups";
const META = "meta";
const LS_KEY = "raksha.syncops.v1";

let dbPromise: Promise<IDBDatabase | null> | null = null;

function open(): Promise<IDBDatabase | null> {
  if (dbPromise) return dbPromise;
  dbPromise = new Promise(resolve => {
    try {
      if (typeof indexedDB === "undefined") { resolve(null); return; }
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(OPS)) db.createObjectStore(OPS, { keyPath: "id" });
        if (!db.objectStoreNames.contains(PATIENTS)) db.createObjectStore(PATIENTS, { keyPath: "id" });
        if (!db.objectStoreNames.contains(REFERRALS)) db.createObjectStore(REFERRALS, { keyPath: "id" });
        if (!db.objectStoreNames.contains(FOLLOWUPS)) db.createObjectStore(FOLLOWUPS, { keyPath: "id" });
        if (!db.objectStoreNames.contains(META)) db.createObjectStore(META, { keyPath: "key" });
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    } catch { resolve(null); }
  });
  return dbPromise;
}

function lsRead(): SyncOp[] {
  try { return JSON.parse(localStorage.getItem(LS_KEY) || "[]") as SyncOp[]; } catch { return []; }
}
function lsWrite(ops: SyncOp[]) { localStorage.setItem(LS_KEY, JSON.stringify(ops)); }

function tx<T>(store: string, mode: IDBTransactionMode, run: (s: IDBObjectStore) => IDBRequest, fallback: T): Promise<T> {
  return open().then(db => new Promise<T>(resolve => {
    if (!db) { resolve(fallback); return; }
    try {
      const t = db.transaction(store, mode);
      const r = run(t.objectStore(store));
      r.onsuccess = () => resolve(r.result as T);
      r.onerror = () => resolve(fallback);
    } catch { resolve(fallback); }
  }));
}

/* ------------------------------------------------------------- sync queue */

async function readOps(): Promise<SyncOp[]> {
  const ops = await tx<SyncOp[]>(OPS, "readonly", s => s.getAll(), lsRead());
  return ops ?? lsRead();
}

export async function syncOpsAll(ownerId: string): Promise<SyncOp[]> {
  return (await readOps()).filter(op => op.ownerId === ownerId);
}

export async function unassignedSyncCount(): Promise<number> {
  return (await readOps()).filter(op => !op.ownerId && op.status !== "SYNCED").length;
}

export async function syncOpsPut(op: SyncOp): Promise<void> {
  const db = await open();
  if (!db) {
    const ops = lsRead().filter(o => o.id !== op.id);
    ops.push(op); lsWrite(ops); return;
  }
  await new Promise<void>((resolve, reject) => {
    const t = db.transaction(OPS, "readwrite");
    t.oncomplete = () => resolve();
    t.onabort = () => reject(new Error("Could not save the operation to offline storage."));
    t.objectStore(OPS).put(op);
  });
}

export async function syncOpsRemove(id: string): Promise<void> {
  const db = await open();
  if (!db) { lsWrite(lsRead().filter(o => o.id !== id)); return; }
  await tx(OPS, "readwrite", s => s.delete(id), null);
}

/* -------------------------------------------------------- patient cache */

interface CachedRecord { id: string; ownerId: string; data: { id: string } }

async function cachedPutMany(store: string, ownerId: string, items: { id: string }[]): Promise<void> {
  const db = await open();
  if (!db) return;
  return new Promise(resolve => {
    try {
      const t = db.transaction(store, "readwrite");
      const s = t.objectStore(store);
      const existing = s.getAll();
      existing.onsuccess = () => {
        for (const row of existing.result as CachedRecord[]) {
          if (row.ownerId === ownerId) s.delete(row.id);
        }
        items.slice(0, 250).forEach(p => s.put({ id: `${ownerId}:${p.id}`, ownerId, data: p }));
      };
      t.oncomplete = () => resolve();
      t.onabort = () => resolve();
    } catch { resolve(); }
  });
}

async function cachedAll(store: string, ownerId: string): Promise<{ id: string }[]> {
  const rows = await tx<CachedRecord[]>(store, "readonly", s => s.getAll(), []);
  return (rows ?? []).filter(row => row.ownerId === ownerId).map(row => row.data);
}

export async function cachedPatientsPutMany(ownerId: string, items: { id: string }[]): Promise<void> {
  return cachedPutMany(PATIENTS, ownerId, items);
}
export async function cachedPatientsAll(ownerId: string): Promise<{ id: string }[]> {
  return cachedAll(PATIENTS, ownerId);
}
export async function cachedReferralsPutMany(ownerId: string, items: { id: string }[]): Promise<void> {
  return cachedPutMany(REFERRALS, ownerId, items);
}
export async function cachedReferralsAll(ownerId: string): Promise<{ id: string }[]> {
  return cachedAll(REFERRALS, ownerId);
}
export async function cachedFollowupsPutMany(ownerId: string, items: { id: string }[]): Promise<void> {
  return cachedPutMany(FOLLOWUPS, ownerId, items);
}
export async function cachedFollowupsAll(ownerId: string): Promise<{ id: string }[]> {
  return cachedAll(FOLLOWUPS, ownerId);
}

/* ----------------------------------------------------------------- metadata */

export async function metaSet(key: string, value: unknown): Promise<void> {
  await tx(META, "readwrite", s => s.put({ key, value, at: Date.now() }), null);
}

export async function metaGet<T>(key: string): Promise<T | null> {
  const row = await tx<{ key: string; value: T } | undefined>(META, "readonly", s => s.get(key), undefined);
  return row?.value ?? null;
}
