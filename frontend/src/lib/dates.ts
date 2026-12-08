// Pure date helpers. Dates are 'YYYY-MM-DD' strings in the business timezone; instants are ISO strings.
export const BUSINESS_TZ = "Asia/Dhaka";

export function todayInTz(tz: string = BUSINESS_TZ, now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

function parseDay(day: string): number {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!m) throw new Error(`invalid date: ${day}`);
  return Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

export function addDays(day: string, n: number): string {
  return new Date(parseDay(day) + n * 86_400_000).toISOString().slice(0, 10);
}

/** Inclusive number of days between two dates (1 when equal; negative span returns 0). */
export function inclusiveDays(from: string, to: string): number {
  const d = Math.round((parseDay(to) - parseDay(from)) / 86_400_000) + 1;
  return d < 0 ? 0 : d;
}

export function isValidDay(day: string): boolean {
  try {
    return new Date(parseDay(day)).toISOString().slice(0, 10) === day;
  } catch {
    return false;
  }
}

export interface RangeCheck {
  ok: boolean;
  error?: string;
}

export function checkRange(from: string, to: string, maxDays: number): RangeCheck {
  if (!isValidDay(from) || !isValidDay(to)) return { ok: false, error: "Enter valid dates" };
  if (to < from) return { ok: false, error: "The end date must not be before the start date" };
  const days = inclusiveDays(from, to);
  if (days > maxDays) return { ok: false, error: `At most ${maxDays} days are allowed (selected ${days})` };
  return { ok: true };
}
