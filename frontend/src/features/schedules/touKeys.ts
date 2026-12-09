/** Every TOU query key starts with TOU_PREFIX; TOU_KEYS refreshes schedules, versions, holidays, assignments and the coverage card. */
export const TOU_PREFIX = ["schedules", "tou"];
export const TOU_KEYS: string[][] = [TOU_PREFIX, ["schedules", "coverage"]];
