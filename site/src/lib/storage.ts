/**
 * Versioned localStorage that never throws: private mode, a full quota or a corrupt or
 * outdated value all read as "nothing saved", so the page always starts.
 */

const PREFIX = "parline:";

interface Envelope {
  v: number;
  data: unknown;
}

function store(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null; // access itself can throw (blocked third-party storage)
  }
}

export function loadState<T>(key: string, version: number, guard: (v: unknown) => v is T): T | null {
  try {
    const raw = store()?.getItem(PREFIX + key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<Envelope> | null;
    if (parsed?.v !== version) return null;
    return guard(parsed.data) ? parsed.data : null;
  } catch {
    return null;
  }
}

export function saveState(key: string, version: number, data: unknown): boolean {
  try {
    const s = store();
    if (!s) return false;
    s.setItem(PREFIX + key, JSON.stringify({ v: version, data } satisfies Envelope));
    return true;
  } catch {
    return false;
  }
}

export function clearState(key: string): void {
  try {
    store()?.removeItem(PREFIX + key);
  } catch {
    // nothing to do: the value is unreachable either way
  }
}
