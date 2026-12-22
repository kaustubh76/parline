/**
 * Encode state into a URL fragment and back (base64url of UTF-8 JSON). Decoding is
 * validated by a guard and bounded in size: a mangled or hostile link falls back to the
 * default state instead of breaking the page.
 */

const MAX_ENCODED = 8192;

export function encodeState(value: unknown): string {
  const bytes = new TextEncoder().encode(JSON.stringify(value));
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function decodeState<T>(encoded: string, guard: (v: unknown) => v is T): T | null {
  if (!encoded || encoded.length > MAX_ENCODED || !/^[A-Za-z0-9_-]+$/.test(encoded)) return null;
  try {
    const b64 = encoded.replace(/-/g, "+").replace(/_/g, "/");
    const bin = atob(b64 + "=".repeat((4 - (b64.length % 4)) % 4));
    const bytes = Uint8Array.from(bin, (ch) => ch.charCodeAt(0));
    const value: unknown = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
    return guard(value) ? value : null;
  } catch {
    return null;
  }
}

/** Read `#<key>=<encoded>` from a hash string. */
export function readHashParam(hash: string, key: string): string | null {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  return params.get(key);
}
