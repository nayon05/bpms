// Remembered UI choices (for example the last Zone or Grid on Hourly entry), per user, on this device. NUMBERS ONLY: an id
// the server re-checks on every request, so nothing secret or trusted can be kept here (feature screens never touch browser
// storage themselves; see lib/stateAudit.test.ts). Storage that is missing or refused (private mode) just means "not remembered".
export interface PreferenceStore { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void }

function defaultStore(): PreferenceStore | null {
  try { return globalThis.localStorage ?? null; } catch { return null; }
}

/** A remembered positive integer id, or null. */
export function readIdPreference(key: string, store: PreferenceStore | null = defaultStore()): number | null {
  try {
    const v = store?.getItem(key) ?? null;
    return v !== null && /^[1-9]\d{0,17}$/.test(v) ? Number(v) : null;
  } catch { return null; }
}

/** Remember a positive integer id (null forgets it). Anything else is refused. */
export function writeIdPreference(key: string, value: number | null, store: PreferenceStore | null = defaultStore()): void {
  if (value !== null && !(Number.isSafeInteger(value) && value > 0)) throw new Error("only positive integer ids are remembered");
  try {
    if (value === null) store?.removeItem(key); else store?.setItem(key, String(value));
  } catch { /* storage refused: not remembered */ }
}
