// Turns filings into sentences and rows. Sentences are templates from
// backend/event_rules/type_texts.yaml.

import type { EventFile, EventTag, MarketTopItem } from "@/lib/api";
import { GENERIC_TITLES } from "@/lib/copy";
import { formatDate, shortDate, yearOf } from "@/lib/format";
import { monthIn, monthName } from "@/lib/months";

const PLATFORM = "KAMUYU AYDINLATMA PLATFORMU";
const KEEP_UPPER = new Set([
  "AŞ",
  "BIST",
  "BISTECH",
  "KAP",
  "MKK",
  "SPK",
  "TFRS",
  "TMS",
]);
const SMALL = new Set(["VE", "İLE"]);
const INITIALS = /^([A-ZÇĞİÖŞÜ]\.)+$/; // "A.Ş.", "T.A.Ş."
const VOWEL = /[AEIİOÖUÜ]/;

const lower = (w: string) => w.toLocaleLowerCase("tr");
const capital = (w: string) =>
  w.charAt(0).toLocaleUpperCase("tr") + lower(w.slice(1));

/** "ÖRNEK KATILIM BANKASI A.Ş." becomes "Örnek Katılım Bankası A.Ş."; acronyms stay. */
export function displayName(name: string): string {
  return name
    .trim()
    .split(/\s+/)
    .map((w) => {
      const bare = w.replace(/[.,]+$/, "");
      if (INITIALS.test(w) || KEEP_UPPER.has(bare)) return w;
      if (SMALL.has(bare)) return lower(w);
      // a short word with no vowel is an acronym
      if (/^[A-ZÇĞİÖŞÜ]{2,5}$/.test(bare) && !VOWEL.test(bare)) return w;
      return capital(w);
    })
    .join(" ");
}

type Filing = { filer_name: string; own_filing: boolean };

const isPlatform = (f: Filing) =>
  !f.own_filing && f.filer_name.trim().toUpperCase() === PLATFORM;

export const filerInSentence = (f: Filing) =>
  isPlatform(f) ? "KAP" : displayName(f.filer_name);

const RANK = { high: 0, medium: 1, recurring: 2 } as const;

/** The most serious tag that has a sentence. */
export function leadTag(tags: EventTag[]): EventTag | null {
  return (
    [...tags]
      .filter((t) => t.sentences_other?.length)
      .sort((a, b) => RANK[a.severity] - RANK[b.severity])[0] ?? null
  );
}

type Dated = Filing & {
  disclosure_id: string;
  published_at: string;
  events: EventTag[];
};

/** A stable number from an id, used to vary the wording. */
const seedOf = (id: string) =>
  [...id].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);

/** One sentence saying what the filing is about, or null when its type has none. */
export function sentenceOf(d: Dated): string | null {
  const tag = leadTag(d.events);
  if (!tag) return null;
  // a type only an authority can file has no sentence for the company's own filing
  const variants =
    d.own_filing && tag.sentences_own?.length
      ? tag.sentences_own
      : tag.sentences_other;
  if (!variants?.length) return null;
  return variants[seedOf(d.disclosure_id) % variants.length].replace(
    "{filer}",
    filerInSentence(d),
  );
}

export type StoryItem = Dated & {
  disclosure_id: string;
  summary: string | null;
  subject: string | null;
  lead: string | null;
  explain: string | null;
  file_id?: string | null;
};

export type Story = {
  key: string;
  newest: StoryItem;
  oldest: StoryItem;
  count: number;
  ids: string[];
  file?: EventFile;
};

const FOURTEEN_DAYS = 14 * 86_400_000;
const keyOf = (e: StoryItem) =>
  [
    e.events
      .map((t) => t.type)
      .sort()
      .join(),
    (e.summary ?? e.subject ?? "").trim(),
    e.filer_name,
  ].join("|");

/** One row per development. A filing outside any development is grouped with the same notice
 * repeated within two weeks. */
export function whatHappened(
  items: StoryItem[],
  limit: number,
  files: EventFile[] = [],
): Story[] {
  const byId = new Map(files.map((f) => [f.file_id, f]));
  const ordered = [...items].sort((a, b) =>
    b.published_at.localeCompare(a.published_at),
  );
  const stories: Story[] = [];
  for (const item of ordered) {
    const file = item.file_id ? byId.get(item.file_id) : undefined;
    const key = file ? `dosya:${file.file_id}` : keyOf(item);
    const t = Date.parse(item.published_at);
    const same = stories.find(
      (s) =>
        s.key === key &&
        (file !== undefined ||
          Date.parse(s.oldest.published_at) - t <= FOURTEEN_DAYS),
    );
    if (same) {
      same.oldest = item;
      same.count += 1;
      same.ids.push(item.disclosure_id);
    } else {
      stories.push({
        key,
        newest: item,
        oldest: item,
        count: 1,
        ids: [item.disclosure_id],
        file,
      });
    }
  }
  return stories.slice(0, limit);
}

const dayMonth = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "long",
  timeZone: "Europe/Istanbul",
});
const dayOnly = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  timeZone: "Europe/Istanbul",
});

/** "10 Kasım", "23–27 Kasım" or "28 Ekim–3 Kasım", with the year when it is not the current one. */
export function dateRange(
  from: string,
  to: string,
  now: Date = new Date(),
): string {
  const a = new Date(from);
  const b = new Date(to);
  if (formatDate(from) === formatDate(to)) return shortDate(to, now);
  if (yearOf(a) !== yearOf(b)) return `${formatDate(from)}–${formatDate(to)}`;
  const year = yearOf(b) === yearOf(now) ? "" : ` ${yearOf(b)}`;
  const sameMonth =
    dayMonth.format(a).split(" ")[1] === dayMonth.format(b).split(" ")[1];
  return sameMonth
    ? `${dayOnly.format(a)}–${dayMonth.format(b)}${year}`
    : `${dayMonth.format(a)}–${dayMonth.format(b)}${year}`;
}

export function storyDates(s: Story): string {
  if (s.file) return dateRange(s.file.first_at, s.file.latest_at);
  if (s.count === 1) return shortDate(s.newest.published_at);
  return dateRange(s.oldest.published_at, s.newest.published_at);
}

/** Collapses spaces and turns an all-capitals title into title case. */
export function tidyTitle(title: string): string {
  const t = title.replace(/\s+/g, " ").trim();
  const upper =
    t === t.toLocaleUpperCase("tr") && t !== t.toLocaleLowerCase("tr");
  return upper ? displayName(t) : t;
}

export const titleOfFiling = (e: {
  summary: string | null;
  subject: string | null;
}) => tidyTitle((e.summary && e.summary.trim()) || e.subject || "Açıklama");

const folded = (t: string) =>
  t
    .replace(/\s+/g, " ")
    .trim()
    .toLocaleLowerCase("tr")
    .replace(/(\s+hk\.?|\.)$/, "");

/** True for titles that only repeat the type, such as "Finansal Rapor". */
export function isGenericTitle(title: string, tags: EventTag[] = []): boolean {
  const t = folded(title);
  if (!t) return true;
  if (GENERIC_TITLES.some((p) => new RegExp(p, "u").test(t))) return true;
  return tags.some((tag) => folded(tag.label) === t);
}

export type Headline = { kind: "title" | "sentence"; text: string };

/** The filing's own title, or the type's sentence when the title is generic. */
export function headlineOf(
  d: Dated & { summary: string | null; subject: string | null },
): Headline {
  const title = titleOfFiling(d);
  if (!isGenericTitle(title, d.events)) return { kind: "title", text: title };
  const sentence = sentenceOf(d);
  return sentence
    ? { kind: "sentence", text: sentence }
    : { kind: "title", text: title };
}

/** The sentence when it has to head the row, else null. */
export function sentenceHeadline(
  d: Dated & { summary: string | null; subject: string | null },
): string | null {
  const h = headlineOf(d);
  return h.kind === "sentence" ? h.text : null;
}

const atMost = (median: number) => Math.ceil(median);

export function unusualSentence(
  u: {
    month: string;
    count: number;
    market_typical: number;
    count_noun: string | null;
    label: string;
  },
  now: Date = new Date(),
): string {
  const noun = u.count_noun ?? `${u.label.toLocaleLowerCase("tr")} bildirimi`;
  const ceiling = atMost(u.market_typical);
  const peers =
    ceiling === 0
      ? "en az yarısında o ay hiç yoktu"
      : `en az yarısında o ay en fazla ${ceiling} tane vardı`;
  return `${monthIn(u.month, now)} bu payla ilgili ${u.count} ${noun} çıktı. Benzer şirketlerin ${peers}.`;
}

export function coverageSentence(
  listFrom: string | null,
  textFrom: string | null,
): string | null {
  if (!listFrom) return null;
  const list = formatDate(listFrom);
  if (!textFrom)
    return `Açıklama listesi ${list} tarihinden beri yüklü. Bazı açıklamaların metni yok.`;
  if (Date.parse(textFrom) - Date.parse(listFrom) < 2 * 86_400_000)
    return `Açıklamaların listesi ve tam metinleri ${list} tarihinden beri yüklü.`;
  return `Açıklama listesi ${list} tarihinden, tam metinler ${formatDate(textFrom)} tarihinden beri yüklü. Daha eskilerin bir kısmında metin yok.`;
}

const QUOTE_MAX = 220;
const NOT_AN_END =
  /^(?:[A-ZÇĞİÖŞÜ]\.?)+$|^\d+$|^(?:No|Sn|Md|Tic|San|Ltd|Şti|Mah|Cad|Sok|Bkz|vb|vs)$/;

/** Ends at . ! or ? followed by a capital, but not after "A.Ş.", "No." or a number. */
function firstSentence(text: string): string {
  const words = text.split(" ");
  for (let i = 0; i < words.length - 1; i++) {
    const w = words[i];
    if (!/[.!?]$/.test(w)) continue;
    if (NOT_AN_END.test(w.replace(/[.!?]+$/, ""))) continue;
    if (/^[A-ZÇĞİÖŞÜ]/.test(words[i + 1]))
      return words.slice(0, i + 1).join(" ");
  }
  return text;
}

const clauseEnd = (text: string) =>
  Math.max(text.lastIndexOf(";"), text.lastIndexOf(":"), text.lastIndexOf(","));

/** The first complete sentence of the filing. A long or truncated one is cut at the last clause
 * boundary. Null when it only repeats the title. */
export function quoteOf(
  lead: string | null,
  title: string,
): { text: string; cut: boolean } | null {
  if (!lead) return null;
  const t = title.trim();
  if (lead === t || lead.startsWith(t)) return null;
  const truncated = lead.endsWith("…");
  const body = lead.replace(/…$/, "").trim();
  let text = firstSentence(body);
  let cut = false;
  if (truncated && text === body) {
    cut = true;
    const at = clauseEnd(body);
    text = at > 20 ? body.slice(0, at) : body.slice(0, body.lastIndexOf(" "));
  } else if (text.length > QUOTE_MAX) {
    cut = true;
    const head = text.slice(0, QUOTE_MAX);
    const at = clauseEnd(head);
    text = at > 20 ? head.slice(0, at) : head.slice(0, head.lastIndexOf(" "));
  }
  text = text.replace(/[\s,;:]+$/, "");
  return text ? { text, cut } : null;
}

export type TopStory = {
  key: string;
  company: { ticker: string; name: string };
  item: StoryItem;
  fileId: string;
  count: number;
  firstAt: string;
  latestAt: string;
};

export function topStories(items: MarketTopItem[]): TopStory[] {
  return items.map((t) => ({
    key: t.file_id,
    company: t.company,
    item: {
      disclosure_id: t.disclosure_id,
      published_at: t.published_at,
      filer_name: t.filer_name,
      own_filing: t.own_filing,
      events: t.events,
      summary: t.summary,
      subject: t.subject,
      lead: null,
      explain: t.explain,
      file_id: t.file_id,
    },
    fileId: t.file_id,
    count: t.file_count,
    firstAt: t.file_first_at,
    latestAt: t.file_latest_at,
  }));
}

/** "4 açıklama, 13 Ekim–24 Kasım" */
export const developmentLine = (s: TopStory, year: string) =>
  s.count > 1
    ? `${s.count} açıklama, ${withoutYear(dateRange(s.firstAt, s.latestAt), year)}`
    : null;

/** "29 Kasım 2026" becomes "29 Kasım" for the given year. */
const withoutYear = (text: string, year: string) =>
  text.endsWith(` ${year}`) ? text.slice(0, -(year.length + 1)) : text;

export const periodOf = (since: string, until: string, year: string) =>
  withoutYear(dateRange(since, until), year);

export const dayLabel = (iso: string, year: string) =>
  withoutYear(formatDate(iso), year);

export function filerLine(f: Filing): string {
  if (f.own_filing) return "Şirketin kendi açıklaması";
  if (isPlatform(f)) return "KAP duyurusu";
  return displayName(f.filer_name);
}

const hash = (text: string) =>
  [...text].reduce((n, ch) => (n * 31 + ch.charCodeAt(0)) % 9973, 7);

const IN_MONTH = [
  "Ocak'ta", "Şubat'ta", "Mart'ta", "Nisan'da", "Mayıs'ta", "Haziran'da",
  "Temmuz'da", "Ağustos'ta", "Eylül'de", "Ekim'de", "Kasım'da", "Aralık'ta",
]; // prettier-ignore
const MONTH_OF = [
  "Ocak'ın", "Şubat'ın", "Mart'ın", "Nisan'ın", "Mayıs'ın", "Haziran'ın",
  "Temmuz'un", "Ağustos'un", "Eylül'ün", "Ekim'in", "Kasım'ın", "Aralık'ın",
]; // prettier-ignore

/** Two wordings, chosen by the ticker. The month of the as-of date is partial. */
export function marketUnusualSentence(
  u: Parameters<typeof unusualSentence>[0] & { ticker: string },
  asOf: string,
): string {
  const noun = u.count_noun ?? `${u.label.toLocaleLowerCase("tr")} bildirimi`;
  const ceiling = atMost(u.market_typical);
  const monthIndex = Number(u.month.slice(5, 7)) - 1;
  const running = asOf.slice(0, 7) === u.month;
  const sameYear = u.month.startsWith(asOf.slice(0, 4));
  const when = running
    ? `${MONTH_OF[monthIndex]} ilk ${Number(asOf.slice(8, 10))} gününde`
    : sameYear
      ? IN_MONTH[monthIndex]
      : `${monthName(u.month)} ayında`;
  if (hash(u.ticker) % 2 === 0)
    return `${when} ${u.count} ${noun} çıktı. ${
      ceiling === 0
        ? "Benzer şirketlerin en az yarısında hiç yoktu."
        : `Benzer şirketlerin en az yarısında en fazla ${ceiling} vardı.`
    }`;
  return `${u.count} ${noun}, ${when}. ${
    ceiling === 0
      ? "Benzer şirketlerin en az yarısında yok."
      : `Benzer şirketlerin en az yarısında en fazla ${ceiling}.`
  }`;
}

const count = new Intl.NumberFormat("tr-TR");
/** 12900 -> "12.900" */
export const formatCount = (n: number) => count.format(n);

export function marketCoverage(s: {
  covered_companies: number;
  total_companies: number;
  scanned_90: number;
  without_text_90: number;
}): string | null {
  if (s.total_companies === 0) return null;
  const line = `Kapsam: ${count.format(s.covered_companies)} / ${count.format(s.total_companies)} şirket.`;
  return s.without_text_90 * 2 > s.scanned_90
    ? `${line} Çoğu açıklamanın yalnızca başlığı var, metni içe aktarılmamış.`
    : line;
}

export function screenerHeadline(p: {
  sentence: string;
  companies: number;
  since: string;
  until: string;
  year: string;
  stateful?: boolean;
}): string {
  if (p.stateful) return p.sentence.replace("{n}", count.format(p.companies));
  return `${periodOf(p.since, p.until, p.year)} arasında ${p.sentence.replace("{n}", count.format(p.companies))}`;
}

export const searchDevelopmentLine = (
  r: { file_count: number; file_first_at: string; file_latest_at: string },
  year: string,
) =>
  r.file_count > 1
    ? `${r.file_count} açıklama, ${periodOf(r.file_first_at, r.file_latest_at, year)}`
    : "1 açıklama";

const istanbulDay = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Europe/Istanbul",
});

/** "8 gün sonra", "ertesi gün"; null on the same day. */
export function gapLabel(from: string, to: string): string | null {
  const day = (iso: string) => Date.parse(istanbulDay.format(new Date(iso)));
  const days = Math.round((day(to) - day(from)) / 86_400_000);
  if (days <= 0) return null;
  return days === 1 ? "ertesi gün" : `${days} gün sonra`;
}

/** Steps whose title is generic or repeated, and the first step. */
export function stepsWithQuote(
  steps: { disclosure_id: string; title: string; events: EventTag[] }[],
): Set<string> {
  const used = new Set<string>();
  const out = new Set<string>();
  steps.forEach((s, i) => {
    // compare titles without punctuation
    const key = s.title.toLocaleLowerCase("tr").replace(/[^\p{L}\p{N}]/gu, "");
    if (i === 0 || isGenericTitle(s.title, s.events) || used.has(key))
      out.add(s.disclosure_id);
    used.add(key);
  });
  return out;
}

const STEP_OF = [
  "1'incisi",
  "2'ncisi",
  "3'üncüsü",
  "4'üncüsü",
  "5'incisi",
  "6'ncısı",
  "7'ncisi",
  "8'incisi",
  "9'uncusu",
  "10'uncusu",
]; // prettier-ignore

/** "5 adımın 3'üncüsü", or "12 adımdan 7 numaralısı" above ten. */
export function stepPlace(position: number, steps: number): string {
  return steps <= STEP_OF.length
    ? `${steps} adımın ${STEP_OF[position - 1]}`
    : `${steps} adımdan ${position} numaralısı`;
}

export function newSentences(c: {
  prose_sentences: number;
  new_count: number;
  new_share: number;
}): string {
  if (c.new_count === 0) return "Önceki rapora göre yeni cümle yok.";
  const share =
    c.new_share >= 0.01 ? `, %${Math.round(c.new_share * 100)}` : "";
  return c.new_share < 0.01
    ? `${c.prose_sentences} cümlenin yalnızca ${c.new_count} tanesi yeni.`
    : `${c.prose_sentences} cümlenin ${c.new_count} tanesi yeni${share}.`;
}
