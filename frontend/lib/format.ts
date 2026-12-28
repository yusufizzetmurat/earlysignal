const dateFormat = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Europe/Istanbul",
});

export const formatDate = (iso: string) => dateFormat.format(new Date(iso));

const dayMonthFormat = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "long",
  timeZone: "Europe/Istanbul",
});
const yearFormat = new Intl.DateTimeFormat("en-CA", {
  year: "numeric",
  timeZone: "Europe/Istanbul",
});

export const yearOf = (date: Date) => Number(yearFormat.format(date));

/** "10 Kasım", with the year when it is not the current one. */
export function shortDate(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  return yearOf(d) === yearOf(now)
    ? dayMonthFormat.format(d)
    : dateFormat.format(d);
}
export const percent = (p: number) => `%${Math.round(p * 100)}`;

/** "…rapor" takes "la", "…raporu" takes "yla". */
export function withEnding(label: string): string {
  return label.endsWith("u") ? "yla" : "la";
}
