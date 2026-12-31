import type { AiMeta } from "./api";
import type { V4Card } from "./types";

export interface StoredV4Draft {
  card: V4Card;
  nota: string;
  meta: AiMeta | null;
  source?: "flex" | "background";
  savedAt?: number;
}

export type V4DraftMap = Record<string, StoredV4Draft>;

const LS_KEY = "estudos_anki_v4_drafts_v1";
const IDB_NAME = "estudos_v4_drafts_db";
const IDB_STORE = "kv";
const IDB_KEY = "drafts_v1";
const MAX_DRAFTS = 120;

function compactDraftMap(map: V4DraftMap, maxItems = MAX_DRAFTS): V4DraftMap {
  const entries = Object.entries(map).filter(([, v]) => v && v.card && v.card.frente && v.card.verso);
  entries.sort((a, b) => (a[1].savedAt || 0) - (b[1].savedAt || 0));
  const sliced = entries.length > maxItems ? entries.slice(-maxItems) : entries;
  const out: V4DraftMap = {};
  for (const [k, v] of sliced) {
    out[k] = {
      card: {
        frente: v.card.frente,
        verso: v.card.verso,
        tags: v.card.tags || [],
        ...(v.card.card_id != null ? { card_id: v.card.card_id } : {}),
        ...(v.card.note_id != null ? { note_id: v.card.note_id } : {}),
        ...(v.card.deck ? { deck: v.card.deck } : {}),
        ...(v.card.rodape ? { rodape: v.card.rodape } : {}),
        ...(v.card.origem ? { origem: v.card.origem } : {}),
      },
      nota: v.nota || "",
      meta: v.meta
        ? {
            model_used: v.meta.model_used,
            provider: v.meta.provider,
            fallback_used: Boolean(v.meta.fallback_used),
            service_tier: v.meta.service_tier,
            elapsed_s: v.meta.elapsed_s,
            cost_usd: v.meta.cost_usd,
          }
        : null,
      ...(v.source ? { source: v.source } : {}),
      savedAt: v.savedAt || Date.now(),
    };
  }
  return out;
}

export function loadV4DraftsSync(): V4DraftMap {
  try {
    const raw = localStorage.getItem(LS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? (parsed as V4DraftMap) : {};
  } catch {
    return {};
  }
}

function openDraftDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === "undefined") return Promise.resolve(null);
  return new Promise((resolve) => {
    try {
      const req = indexedDB.open(IDB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(IDB_STORE)) {
          db.createObjectStore(IDB_STORE);
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

export async function loadV4DraftsAsync(): Promise<V4DraftMap> {
  const fromLs = loadV4DraftsSync();
  const db = await openDraftDb();
  if (!db) return fromLs;
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(IDB_STORE, "readonly");
      const req = tx.objectStore(IDB_STORE).get(IDB_KEY);
      req.onsuccess = () => {
        const fromIdb = req.result && typeof req.result === "object" ? (req.result as V4DraftMap) : {};
        db.close();
        resolve({ ...fromIdb, ...fromLs });
      };
      req.onerror = () => {
        db.close();
        resolve(fromLs);
      };
    } catch {
      db.close();
      resolve(fromLs);
    }
  });
}

export function saveV4DraftsPersistent(map: V4DraftMap): void {
  const compact = compactDraftMap(map, MAX_DRAFTS);

  // 1) localStorage com redução progressiva em caso de QuotaExceededError (nunca descarta tudo silenciosamente)
  for (const limit of [MAX_DRAFTS, 60, 30, 15]) {
    try {
      const subset = limit === MAX_DRAFTS ? compact : compactDraftMap(compact, limit);
      localStorage.setItem(LS_KEY, JSON.stringify(subset));
      break;
    } catch {
      // tenta com menos itens antigos
    }
  }

  // 2) Backup em IndexedDB (suporta dezenas de MB no celular e sobrevive a recarregamentos)
  void openDraftDb().then((db) => {
    if (!db) return;
    try {
      const tx = db.transaction(IDB_STORE, "readwrite");
      tx.objectStore(IDB_STORE).put(compact, IDB_KEY);
      tx.oncomplete = () => db.close();
      tx.onerror = () => db.close();
    } catch {
      db.close();
    }
  });
}
