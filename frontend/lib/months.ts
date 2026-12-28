// Calendar months in Europe/Istanbul.

const monthKey = new Intl.DateTimeFormat("en-CA", {
  year: "numeric",
  month: "2-digit",
  timeZone: "Europe/Istanbul",
});
const longMonth = new Intl.DateTimeFormat("tr-TR", {
  month: "long",
  year: "numeric",
  timeZone: "Europe/Istanbul",
});
const shortMonth = new Intl.DateTimeFormat("tr-TR", {
  month: "short",
  timeZone: "Europe/Istanbul",
});

/** "2026-09" for an ISO timestamp. */
export const istanbulMonth = (iso: string) =>
  monthKey.format(new Date(iso)).slice(0, 7);

const middleOf = (key: string) => new Date(`${key}-15T12:00:00+03:00`);

/** "Eylül 2026" */
export const monthName = (key: string) => longMonth.format(middleOf(key));
/** "Eylül'de", or "Eylül 2025 ayında" for another year. */
export const LOCATIVE = [
  "Ocak'ta",
  "Şubat'ta",
  "Mart'ta",
  "Nisan'da",
  "Mayıs'ta",
  "Haziran'da",
  "Temmuz'da",
  "Ağustos'ta",
  "Eylül'de",
  "Ekim'de",
  "Kasım'da",
  "Aralık'ta",
];
export function monthIn(key: string, now: Date = new Date()): string {
  const [year, month] = key.split("-").map(Number);
  const thisYear = Number(
    new Intl.DateTimeFormat("en-CA", {
      year: "numeric",
      timeZone: "Europe/Istanbul",
    }).format(now),
  );
  return year === thisYear
    ? LOCATIVE[month - 1]
    : `${monthName(key).replace(/ \d+$/, "")} ${year} ayında`;
}

/** "Eyl" */
export const monthShort = (key: string) => shortMonth.format(middleOf(key));

/** Every month key from first to last, inclusive. */
export function monthsBetween(first: string, last: string): string[] {
  const months: string[] = [];
  let [year, month] = first.split("-").map(Number);
  const [endYear, endMonth] = last.split("-").map(Number);
  while (year < endYear || (year === endYear && month <= endMonth)) {
    months.push(`${year}-${String(month).padStart(2, "0")}`);
    month += 1;
    if (month > 12) [year, month] = [year + 1, 1];
  }
  return months;
}
