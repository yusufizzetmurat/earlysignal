// Wording and dates of the report season page. Days are plain "2026-09-30" strings and never
// pass through a time zone.

import type { CompanyReportPeriod, Season } from "@/lib/api";
import { LOCATIVE } from "@/lib/months";
import { formatCount } from "@/lib/story";

const MONTHS = [
  "Ocak",
  "Şubat",
  "Mart",
  "Nisan",
  "Mayıs",
  "Haziran",
  "Temmuz",
  "Ağustos",
  "Eylül",
  "Ekim",
  "Kasım",
  "Aralık",
];
const UNTIL = [
  "Ocak'a",
  "Şubat'a",
  "Mart'a",
  "Nisan'a",
  "Mayıs'a",
  "Haziran'a",
  "Temmuz'a",
  "Ağustos'a",
  "Eylül'e",
  "Ekim'e",
  "Kasım'a",
  "Aralık'a",
];

const parts = (iso: string) => {
  const [y, m, d] = iso.split("-").map(Number);
  return { y, m, d };
};

/** "9 Kasım", or "7 Kasım 2025" for another year. */
export function dayText(iso: string, year: number): string {
  const { y, m, d } = parts(iso);
  return `${d} ${MONTHS[m - 1]}${y === year ? "" : ` ${y}`}`;
}
/** "9 Kasım'da geldi", or "günü 7 Kasım 2025" for another year. */
export function arrived(iso: string, year: number): string {
  const { y, m, d } = parts(iso);
  return y === year
    ? `${d} ${LOCATIVE[m - 1]} geldi`
    : `günü ${dayText(iso, year)}`;
}
/** "7 Kasım'da" */
export function onDayOnly(iso: string): string {
  const { m, d } = parts(iso);
  return `${d} ${LOCATIVE[m - 1]}`;
}
/** "31 Aralık'a kadar", or "31 Ocak 2027 tarihine kadar" for another year. */
export function untilDay(iso: string, year: number): string {
  const { y, m, d } = parts(iso);
  return y === year
    ? `${d} ${UNTIL[m - 1]} kadar`
    : `${d} ${MONTHS[m - 1]} ${y} tarihine kadar`;
}
export const yearOfDay = (iso: string) => parts(iso).y;

/** "30 Eylül dönemi", "31 Aralık 2025 dönemi". */
export const periodName = (periodEnd: string, year: number) =>
  `${dayText(periodEnd, year)} dönemi`;

export const SEASON_TITLE = "Rapor sezonu";
export const SEASON_LINK = "Rapor sezonu";
export const SEASON_LINK_LEAD = "Raporların geldiği günler:";
export const SEASON_EMPTY = "Bu dönem için rapor görünmüyor.";
export const SEASON_METHOD =
  "Yasal teslim tarihi bu sayfada yazmıyor. Yalnızca SPK'nın duyurduğu ek süreler görünür.";
export const SEASON_SCOPE =
  "Listede yalnızca geçen yıl aynı dönem sonuyla rapor veren şirketler var.";
export const SEASON_NOT_YET = "Henüz görünmeyenler";
export const SEASON_DAYS = "Raporların geldiği günler";
export const SEASON_EXTENSIONS = "SPK'nın verdiği ek süreler";
export const SEASON_PERIODS = "Dönem";
export const SEASON_NO_EXTENSION = "Duyuru görünmüyor";
export const listClosedLine = (base: number, filed: number) =>
  `Liste, geçen yıl bu dönemin raporunu veren şirketlerin yarısının raporu gelince açılır. Şu an ${formatCount(base)} şirketten ${formatCount(filed)} tanesinin raporu geldi.`;
export const SEASON_NOT_YET_EMPTY = "Listelenecek şirket yok.";
export const SEASON_DAY_TABLE = "Günlük sayılar";

export function standing(s: Season, year: number): string[] {
  if (s.period_end === null) return [SEASON_EMPTY];
  const name = periodName(s.period_end, year);
  const first =
    s.filed > 0
      ? `${name} için ${formatCount(s.filed)} şirketin raporu geldi.`
      : `${name} için henüz rapor görünmüyor.`;
  // before the list opens, "not yet" would name companies whose day has not come
  if (!s.list_open) return [first];
  const total = s.not_yet.total;
  const second =
    total > 0
      ? `Geçen yıl bu dönemin raporunu veren ${formatCount(total)} şirketin bu yılki raporu görünmüyor.`
      : "Geçen yıl bu dönemin raporunu veren her şirketin bu yılki raporu görünüyor.";
  return [first, second];
}

export const busiestLine = (day: string, companies: number, year: number) =>
  `En çok rapor gelen gün: ${dayText(day, year)}, ${formatCount(companies)} şirket.`;

export const kapLine = (n: number) =>
  n > 0
    ? `KAP, bu dönemde ${formatCount(n)} şirketin finansal raporunu süresinden sonra yayımlanmış diye işaretledi.`
    : "KAP, bu dönemde hiçbir şirketin finansal raporunu süresinden sonra yayımlanmış diye işaretlemedi.";

export const extensionLine = (n: number) =>
  n > 0
    ? `SPK, ${formatCount(n)} şirket için bu döneme ek süre verilmesini uygun gördü.`
    : "Bu dönem için SPK'nın ek süre duyurusu görünmüyor.";

/** Extensions whose report is missing are already in the not-yet list, so they are only counted. */
export function extensionRowsApart(s: Season): {
  shown: Season["extensions"];
  pointedUp: number;
} {
  const up = new Set(s.not_yet.items.map((r) => r.ticker));
  const shown = s.extensions.filter(
    (e) => !(e.outcome === "none" && up.has(e.ticker)),
  );
  return { shown, pointedUp: s.extensions.length - shown.length };
}
export const extensionsUp = (n: number) =>
  `Henüz görünmeyen ${formatCount(n)} şirket yukarıdaki listede.`;

export const notYetShown = (shown: number) =>
  `Listede alfabetik ilk ${formatCount(shown)} şirket var.`;

export const EXTENSION_OUTCOMES = {
  within: "Son güne kadar geldi",
  after: "Son günden sonra geldi",
  before_notice: "Duyurudan önce gelmişti",
  none: "Henüz görünmüyor",
} as const;

export function extensionReport(
  e: Season["extensions"][number],
  year: number,
): string {
  if (e.outcome === "before_notice") return EXTENSION_OUTCOMES.before_notice;
  if (e.outcome === "none" || e.report_day === null)
    return EXTENSION_OUTCOMES.none;
  return e.outcome === "after"
    ? `${dayText(e.report_day, year)}, son günden sonra`
    : dayText(e.report_day, year);
}

/** "4 Kas" */
const SHORT = [
  "Oca",
  "Şub",
  "Mar",
  "Nis",
  "May",
  "Haz",
  "Tem",
  "Ağu",
  "Eyl",
  "Eki",
  "Kas",
  "Ara",
];
export const shortDay = (iso: string) => {
  const { m, d } = parts(iso);
  return `${d} ${SHORT[m - 1]}`;
};

/** Late re-filings can stretch a period over years, so the chart stops this many days after the
 * period end. The table below it is complete. */
export const SEASON_DRAW_DAYS = 180;

const addDays = (iso: string, n: number) =>
  new Date(Date.parse(`${iso}T00:00:00Z`) + n * 86_400_000)
    .toISOString()
    .slice(0, 10);

export function drawWindow(
  byDay: Season["by_day"],
  periodEnd: string,
): {
  drawn: Season["by_day"];
  later: { companies: number; last: string } | null;
} {
  const limit = addDays(periodEnd, SEASON_DRAW_DAYS);
  const drawn = byDay.filter((d) => d.day <= limit);
  const rest = byDay.filter((d) => d.day > limit);
  return {
    drawn,
    later:
      rest.length > 0
        ? {
            companies: rest.reduce((a, d) => a + d.companies, 0),
            last: rest[rest.length - 1].day,
          }
        : null,
  };
}

export const laterLine = (n: number, last: string) =>
  `Çizim, dönem sonundan sonraki ${SEASON_DRAW_DAYS} günü gösterir. Ondan sonra ${formatCount(n)} şirketin raporu geldi, sonuncusu ${dayText(last, 0)} günü.`;

/** Every calendar day from the first report to the last. */
export function dailyBars(
  byDay: Season["by_day"],
): { day: string; companies: number }[] {
  if (byDay.length === 0) return [];
  const have = new Map(byDay.map((d) => [d.day, d.companies]));
  const out: { day: string; companies: number }[] = [];
  const last = Date.parse(`${byDay[byDay.length - 1].day}T00:00:00Z`);
  for (
    let t = Date.parse(`${byDay[0].day}T00:00:00Z`);
    t <= last;
    t += 86_400_000
  ) {
    const day = new Date(t).toISOString().slice(0, 10);
    out.push({ day, companies: have.get(day) ?? 0 });
  }
  return out;
}

export function companyReportLine(
  p: CompanyReportPeriod,
  year: number,
): string[] {
  const lines = [
    p.report_day
      ? `Dönem sonu ${dayText(p.period_end, year)}, rapor ${arrived(p.report_day, year)}.`
      : `Dönem sonu ${dayText(p.period_end, year)}, rapor görünmüyor.`,
  ];
  if (p.kap_marked)
    lines.push(
      "KAP, finansal raporu süresinden sonra yayımlanmış diye işaretledi.",
    );
  if (p.extended_to)
    lines.push(
      `SPK ek süre verilmesini uygun gördü, ${untilDay(p.extended_to, year)}.`,
    );
  if (p.last_year_day) lines.push(lastYearLine(p.last_year_day, year));
  return lines;
}

export const lastYearLine = (iso: string, year: number) =>
  yearOfDay(iso) === year
    ? `Geçen yılın raporu ${onDayOnly(iso)} gelmişti.`
    : `Geçen yılın raporu ${dayText(iso, year)} günü gelmişti.`;
