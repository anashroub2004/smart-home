// Small display helpers. All timestamps are ms (UTC), shown in the home's time: the hub names its days and hours in it
// (/energy_daily, /summaries, plans), and the phone or PC may be abroad or set to another time zone.

export const HOME_TZ = "Asia/Hebron"; // the same as pi/deploy/install.sh and ai/settings.py

const parts = new Intl.DateTimeFormat("en-GB", {
  timeZone: HOME_TZ, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric",
});

/** A Date whose getHours(), getDate() ... give the home's time. For reading only: its getTime() is not a real moment. */
export function homeDate(at: number | Date = Date.now()): Date {
  const p = Object.fromEntries(parts.formatToParts(at).map((x) => [x.type, Number(x.value)]));
  return new Date(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
}

export function timeAgo(ms?: number): string {
  if (!ms) return "—";
  const s = Math.round((Date.now() - ms) / 1000);
  if (s < 5) return "just now";
  if (s < 60) return `${s} s ago`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  return new Date(ms).toLocaleDateString("en-GB", { timeZone: HOME_TZ });
}

/** "18:42" (24 h, like the prototype) */
export function clock(ms?: number): string {
  if (!ms) return "—";
  return new Date(ms).toLocaleTimeString("en-GB", { timeZone: HOME_TZ, hour: "2-digit", minute: "2-digit" });
}

export function dayKey(at = new Date()): string {
  const d = homeDate(at);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export const round = (n: number | undefined | null, digits = 0) =>
  n === undefined || n === null ? "—" : n.toFixed(digits);
