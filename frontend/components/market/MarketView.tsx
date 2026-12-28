import Link from "next/link";
import {
  dayLabel,
  formatCount,
  marketCoverage,
  marketUnusualSentence,
  periodOf,
  topStories,
} from "@/lib/story";
import { ApiUnavailable } from "@/components/ApiUnavailable";
import { TopDevelopments } from "@/components/market/TopDevelopments";
import { WeeklyBars } from "@/components/market/WeeklyBars";
import { FilingText, seenMeanings } from "@/components/ui/FilingText";
import { EventTagChip } from "@/components/ui/EventTagChip";
import { FilterChips } from "@/components/ui/FilterChips";
import {
  ApiError,
  api,
  onApiError,
  type MarketEvent,
  type MarketFeed,
  type MarketTop,
} from "@/lib/api";
import { formatDate } from "@/lib/format";
import { titleOf } from "@/lib/labels";
import { TOP_RULE } from "@/lib/copy";

const dayKey = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Europe/Istanbul",
});
const MIN_ITEMS = 5; // with fewer companies than this the page shows 30 days instead of 7
const SHOWN_UNUSUAL = 5;
const HALT = "pay sırasının işleme kapatılması";
const REOPEN = "pay sırasının işleme açılması";

type Line = {
  key: string;
  title: string;
  event: MarketEvent;
  merged?: boolean;
};
type Group = {
  ticker: string;
  name: string;
  lines: Line[];
  high: boolean;
  latest: string;
};

/** One block per company and day; a trading halt and its reopening become one line. */
function groupDay(items: MarketEvent[]): Group[] {
  const groups = new Map<string, Group>();
  for (const e of items) {
    const c = e.companies[0];
    const g = groups.get(c.ticker) ?? {
      ticker: c.ticker,
      name: c.name,
      lines: [],
      high: false,
      latest: e.published_at,
    };
    g.lines.push({ key: e.disclosure_id, title: titleOf(e), event: e });
    g.high ||= e.events.some((t) => t.severity === "high");
    if (e.published_at > g.latest) g.latest = e.published_at;
    groups.set(c.ticker, g);
  }
  for (const g of groups.values()) {
    const lower = (l: Line) => l.title.toLocaleLowerCase("tr-TR");
    const halt = g.lines.find((l) => lower(l).includes(HALT));
    const reopen = g.lines.find((l) => lower(l).includes(REOPEN));
    if (halt && reopen) {
      g.lines = g.lines.filter((l) => l !== halt && l !== reopen);
      g.lines.unshift({
        key: reopen.key,
        title: "İşlemler geçici olarak durduruldu, ardından yeniden açıldı",
        event: reopen.event,
        merged: true,
      });
    }
  }
  return [...groups.values()].sort(
    (a, b) =>
      Number(b.high) - Number(a.high) || b.latest.localeCompare(a.latest),
  );
}

export async function MarketView({
  search,
}: {
  search: Promise<Record<string, string | string[] | undefined>>;
}) {
  const q = await search;
  const seen = seenMeanings();
  const family = typeof q.aile === "string" ? q.aile : undefined;
  let top: MarketTop;
  let days = 7;
  let quiet: number | null = null;
  let feed: MarketFeed;
  try {
    top = await api.marketTop(7);
    if (top.items.length < MIN_ITEMS) {
      quiet = top.items.length;
      top = await api.marketTop(30);
      days = 30;
    }
    feed = await api.market(days);
  } catch (error) {
    if (error instanceof ApiError && error.status === 0)
      return <ApiUnavailable />;
    throw error;
  }
  const [status, weekly, unusual] = await Promise.all([
    api.marketStatus(days).catch(onApiError(null)),
    api.marketWeekly().catch(onApiError(null)),
    api.marketUnusual().catch(onApiError(null)),
  ]);
  const thisWeek = weekly?.weeks.at(-1);
  const stories = topStories(top.items);
  const year = (status?.as_of ?? top.until).slice(0, 4);
  const period = periodOf(top.since, top.until, year);
  const coverage = status ? marketCoverage(status) : null;
  const unusualShown = (unusual ?? []).slice(0, SHOWN_UNUSUAL);
  const unusualRest = (unusual ?? []).slice(SHOWN_UNUSUAL);
  const shown = family
    ? feed.items.filter((e) => e.families.includes(family))
    : feed.items;
  const byDay = new Map<string, MarketEvent[]>();
  for (const e of shown) {
    const k = dayKey.format(new Date(e.published_at));
    byDay.set(k, [...(byDay.get(k) ?? []), e]);
  }
  const unusualLine = (u: NonNullable<typeof unusual>[number]) => (
    <li key={`${u.ticker}-${u.type}-${u.month}`} className="py-2.5 text-sm">
      <Link href={`/${u.ticker}/olaylar`} className="font-bold hover:underline">
        {u.ticker}
      </Link>
      : {marketUnusualSentence(u, status?.as_of ?? top.until)}
    </li>
  );

  return (
    <>
      <section aria-labelledby="home-h">
        <h1
          id="home-h"
          className="max-w-[28ch] text-[clamp(28px,4vw,40px)] leading-tight font-extrabold tracking-tight"
        >
          {`KAP'ta ${period} arasında ne oldu?`}
        </h1>
        <div className="mt-3 grid max-w-[72ch] gap-1.5 text-[15px] text-muted">
          {status && (
            <p id="as-of">{dayLabel(status.as_of, year)} itibarıyla.</p>
          )}
          {quiet !== null && (
            <p>
              {quiet === 0
                ? "Son 7 günde yüksek önemli gelişme yok. Liste son 30 günü gösteriyor."
                : `Son 7 günde yalnızca ${quiet} şirkette yüksek önemli gelişme var, liste son 30 günü gösteriyor.`}
            </p>
          )}
          {coverage && (
            <p id="coverage">
              {coverage}{" "}
              <Link
                href="/yontem#kapsam"
                className="text-brand underline underline-offset-2"
              >
                Nasıl?
              </Link>
            </p>
          )}
        </div>
      </section>

      <div className="mt-8 grid items-start gap-8 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <section aria-labelledby="top-h">
          <h2 id="top-h" className="text-[22px] font-bold tracking-tight">
            Son yüksek önemli gelişmeler
          </h2>
          <p className="mt-1 mb-3 max-w-[62ch] text-sm text-muted">
            {TOP_RULE}
          </p>
          {stories.length === 0 ? (
            <p className="rounded-md border border-rule bg-surface p-6 text-center text-muted">
              Bu dönemde kayda değer bir şey yok. Şirketleri üstteki aramadan
              bulabilirsiniz.
            </p>
          ) : (
            <TopDevelopments stories={stories} year={year} />
          )}
          <p className="mt-2 text-sm">
            <a
              href="#all-h"
              className="text-brand underline underline-offset-2"
            >
              Tümünü gör
            </a>
          </p>
        </section>

        <aside className="grid gap-4">
          {unusualShown.length > 0 && (
            <section
              aria-labelledby="unusual-h"
              className="rounded-md border border-rule bg-surface p-4"
            >
              <h2 id="unusual-h" className="text-[17px] font-bold">
                Olağan dışı sayılar
              </h2>
              <p className="mt-1 text-sm text-muted">
                Bir ayda alışılmadık sayıda bildirimi olan şirketler.{" "}
                <Link
                  href="/yontem#olagan-disi"
                  className="text-brand underline underline-offset-2"
                >
                  Ölçüt
                </Link>
              </p>
              <ul className="mt-2 divide-y divide-rule">
                {unusualShown.map(unusualLine)}
              </ul>
              {unusualRest.length > 0 && (
                <details className="mt-1">
                  <summary className="cursor-pointer py-2 text-sm text-brand">
                    Diğer {new Set(unusualRest.map((u) => u.ticker)).size}{" "}
                    şirket
                  </summary>
                  <ul className="divide-y divide-rule">
                    {unusualRest.map(unusualLine)}
                  </ul>
                </details>
              )}
            </section>
          )}
        </aside>
      </div>

      {status && thisWeek && weekly && (
        <section
          aria-labelledby="numbers-h"
          className="mt-10 grid items-start gap-8 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]"
        >
          <div>
            <h2 id="numbers-h" className="text-[22px] font-bold tracking-tight">
              Sayılarla bu dönem
            </h2>
            <p className="mt-2 max-w-[62ch]">
              {periodOf(thisWeek.start, status.until, year)} arasında{" "}
              <b className="font-extrabold text-brand tabular-nums">
                {thisWeek.files} gelişme, {thisWeek.links} açıklama.
              </b>{" "}
              Önceki 12 haftada tipik hafta {Math.round(weekly.files_baseline)}
              {" gelişmeydi."}
            </p>
            <p className="mt-2 max-w-[62ch] text-[15px] text-muted">
              Bu dönemde {status.companies_filing} şirketten{" "}
              {formatCount(status.scanned)} açıklama geldi. {status.notable}{" "}
              tanesi kayda değer.
            </p>
          </div>
          <div className="rounded-md border border-rule bg-surface p-4">
            <p className="mb-2 text-sm font-semibold text-muted">
              Kayda değer gelişmeler, 7 günlük dönemler, son 13 hafta
            </p>
            <WeeklyBars weekly={weekly} />
          </div>
        </section>
      )}

      <div className="mt-10 grid items-start gap-8 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <section aria-labelledby="all-h">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-3">
            <h2 id="all-h" className="text-[22px] font-bold tracking-tight">
              Tüm yüksek önemli gelişmeler
            </h2>
            <span className="text-sm text-muted">
              {periodOf(feed.since, feed.until, year)}
            </span>
          </div>
          {weekly && (
            <FilterChips
              label="Olay türü"
              options={[
                { href: "/", label: "Tümü", active: !family },
                ...weekly.families.map((f) => ({
                  href: `/?aile=${f.key}`,
                  label: f.label,
                  active: family === f.key,
                })),
              ]}
            />
          )}
          {byDay.size === 0 && (
            <p className="mt-4 rounded-md border border-rule bg-surface p-6 text-center text-muted">
              Bu türde kayda değer bir şey yok.
            </p>
          )}
          {[...byDay.entries()].map(([day, items]) => (
            <div key={day} className="mt-6">
              <h3 className="border-b-2 border-ink pb-1.5 text-[17px] font-bold">
                {formatDate(`${day}T12:00:00+03:00`)}
              </h3>
              <ul>
                {groupDay(items).map((g) => (
                  <li
                    key={g.ticker}
                    className="grid gap-x-4 border-b border-rule px-1 py-3 sm:grid-cols-[9rem_minmax(0,1fr)]"
                  >
                    <Link
                      href={`/${g.ticker}`}
                      className="self-start hover:underline"
                    >
                      <span className="block font-bold">{g.ticker}</span>
                      <span className="block text-sm leading-snug text-muted">
                        {g.name}
                      </span>
                    </Link>
                    <ul className="grid gap-3">
                      {g.lines.map((l) => (
                        <li key={l.key}>
                          <Link
                            href={`/${g.ticker}/aciklama/${l.event.disclosure_id}`}
                            className="block rounded hover:bg-brand-soft"
                          >
                            <FilingText
                              title={l.title}
                              lead={null}
                              plain
                              explain={l.merged ? null : l.event.explain}
                              filing={l.event}
                              tags={l.merged ? [] : l.event.events}
                              quoted={!l.merged}
                              chips={l.event.events.map((t) => (
                                <EventTagChip
                                  key={t.type}
                                  label={t.label}
                                  severity={t.severity}
                                />
                              ))}
                              seen={seen}
                            />
                            {l.event.file_count > 1 && (
                              <span className="mt-1 block text-sm text-muted">
                                {l.event.file_count} açıklama, ilki{" "}
                                {dayLabel(l.event.file_first_at, year)}:{" "}
                                <q>
                                  {l.event.file_title ?? "Başlıksız açıklama"}
                                </q>
                              </span>
                            )}
                          </Link>
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>

        <aside>
          <section className="rounded-md border border-rule bg-surface p-4">
            <h2 className="text-[15px] font-semibold text-muted">
              Gelişme sayısı
            </h2>
            <p className="text-xs text-muted">
              {periodOf(feed.since, feed.until, year)}
            </p>
            <ol className="mt-1 divide-y divide-rule">
              {feed.active_companies.slice(0, 8).map((c) => (
                <li key={c.ticker}>
                  <Link
                    href={`/${c.ticker}`}
                    className="grid grid-cols-[4.5rem_minmax(0,1fr)_auto] items-center gap-2 py-2.5 hover:bg-brand-soft"
                  >
                    <strong>{c.ticker}</strong>
                    <span className="truncate text-sm text-muted">
                      {c.name}
                    </span>
                    <span
                      className="font-bold tabular-nums"
                      title={`${c.disclosures} açıklama`}
                    >
                      {c.count}
                    </span>
                  </Link>
                </li>
              ))}
            </ol>
          </section>
        </aside>
      </div>
    </>
  );
}
