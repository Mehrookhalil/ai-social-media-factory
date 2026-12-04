/** Wall-clock parts of an instant in a given IANA time zone. */
export function tzParts(d: Date, tz: string) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(d).map((x) => [x.type, x.value]));
  return { y: p.year, m: p.month, d: p.day, h: p.hour, min: p.minute };
}

/** UTC ISO -> "YYYY-MM-DDTHH:MM" in tz (for datetime-local inputs). */
export function toLocalInput(iso: string, tz: string) {
  const p = tzParts(new Date(iso), tz);
  return `${p.y}-${p.m}-${p.d}T${p.h}:${p.min}`;
}

/** "YYYY-MM-DDTHH:MM" wall-clock in tz -> UTC ISO. */
export function fromLocalInput(v: string, tz: string) {
  const guess = new Date(v + ":00Z");
  const diff = new Date(toLocalInput(guess.toISOString(), tz) + ":00Z").getTime() - guess.getTime();
  return new Date(guess.getTime() - diff).toISOString();
}

/** "YYYY-MM-DD" of an instant in tz. */
export const dayKey = (iso: string, tz: string) => { const p = tzParts(new Date(iso), tz); return `${p.y}-${p.m}-${p.d}`; };
