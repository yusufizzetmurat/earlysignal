import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ApiUnavailable } from "@/components/ApiUnavailable";
import { EventTagChip } from "@/components/ui/EventTagChip";
import { FilterChips } from "@/components/ui/FilterChips";
import {
  ApiError,
  api,
  onApiError,
  type ScreenerQuestion,
  type SearchPage,
  type SearchRow,
} from "@/lib/api";
import {
  SCREENER_EMPTY,
  SCREENER_EMPTY_STATE,
  SCREENER_LIST_LOWER_BOUND,
  SCREENER_NOT_A_RANKING,
} from "@/lib/copy";
import { yearOf } from "@/lib/format";
import {
  dayLabel,
  headlineOf,
  screenerHeadline,
  searchDevelopmentLine,
} from "@/lib/story";
import {
  SHOW_STEP,
  listHref,
  periodFrom,
  showFrom,
  sortFrom,
  type Period,
  type SortKey,
} from "./params";

const PAGE_MAX = 50; // the API returns at most this many rows per call

/** Follows the API's cursor until ``want`` rows are read. */
async function rowsOf(
  q: ScreenerQuestion,
  days: Period,
  sort: SortKey,
  want: number,
): Promise<{ first: SearchPage; rows: SearchRow[]; more: boolean }> {
  const rows: SearchRow[] = [];
  let first: SearchPage | null = null;
  let cursor: string | undefined;
  do {
    const page: SearchPage = await api.screenerList({
      question: q.key,
      days,
      sort,
      limit: Math.min(PAGE_MAX, want - rows.length),
      cursor,
    });
    first ??= page;
    rows.push(...page.items);
    cursor = page.next_cursor ?? undefined;
  } while (cursor && rows.length < want);
  return { first, rows, more: cursor !== undefined };
}

export async function ScreenerListView({
  question,
  search,
}: {
  question: Promise<string>;
  search: Promise<Record<string, string | string[] | undefined>>;
}) {
  const key = await question;
  const q = await search;
  const days = periodFrom(q.gun);
  const sort = sortFrom(q.sira);
  const show = showFrom(q.goster);
  const statusAsked = api.marketStatus(7).catch(onApiError(null));
  let index, list;
  try {
    index = await api.screenerQuestions();
    const found = index.items.find((x) => x.key === key);
    if (!found) notFound();
    // a state question has no period, so it has one address
    if (found.stateful && days !== 30) redirect(listHref(key, 30, sort, show));
    list = {
      question: found,
      ...(await rowsOf(found, days, sort, show)),
    };
  } catch (error) {
    if (error instanceof ApiError && error.status === 0)
      return <ApiUnavailable />;
    throw error;
  }
  const status = await statusAsked;
  const { question: qn, first, rows, more } = list;
  const year = String(yearOf(new Date(status?.as_of ?? first.until)));
  const other: Period = days === 30 ? 90 : 30;
  const otherCount = other === 30 ? qn.companies_30 : qn.companies_90;
  const lowerBound = days === 30 ? qn.at_least_30 : qn.at_least_90;

  return (
    <>
      <section aria-labelledby="list-h">
        <p className="mb-2 text-sm">
          <Link
            href={`/tarayici?gun=${days}`}
            className="text-brand underline underline-offset-2"
          >
            Tarayıcı&apos;ya dön
          </Link>
        </p>
        <h1
          id="list-h"
          className="max-w-[28ch] text-[clamp(26px,4vw,38px)] leading-tight font-extrabold tracking-tight"
        >
          {qn.title}
        </h1>
        <div className="mt-3 grid max-w-[72ch] gap-1.5 text-[15px] text-muted">
          {first.total > 0 && (
            <p id="headline" className="text-base text-ink">
              {screenerHeadline({
                sentence: qn.sentence,
                companies: first.total,
                since: first.since,
                until: first.until,
                year,
                stateful: qn.stateful,
              })}
            </p>
          )}
          <p id="list-rule">
            {qn.rule}{" "}
            {qn.stateful
              ? "Her şirket bir kez, tedbirin dayandığı duyuruyla."
              : "Her şirket bir kez, en yeni gelişmesiyle."}{" "}
            {sort === "date" ? "Tarih sırasıyla." : "Şirket koduna göre."}{" "}
            {SCREENER_NOT_A_RANKING}
          </p>
          <p id="as-of">
            {dayLabel(status?.as_of ?? first.until, year)} itibarıyla.
          </p>
          {lowerBound && <p id="lower-bound">{SCREENER_LIST_LOWER_BOUND}</p>}
        </div>
        <div className="mt-5 flex flex-wrap items-center gap-x-6 gap-y-3">
          {!qn.stateful && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <span className="text-sm text-muted">Dönem</span>
              <FilterChips
                label="Dönem"
                options={([30, 90] as const).map((d) => ({
                  href: listHref(key, d, sort),
                  label: `${d} gün`,
                  active: d === days,
                }))}
              />
            </div>
          )}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <span className="text-sm text-muted">Sırala</span>
            <FilterChips
              label="Sırala"
              options={[
                {
                  href: listHref(key, days, "date"),
                  label: "Tarih",
                  active: sort === "date",
                },
                {
                  href: listHref(key, days, "ticker"),
                  label: "Şirket kodu",
                  active: sort === "ticker",
                },
              ]}
            />
          </div>
        </div>
      </section>

      <section aria-label="Şirketler" className="mt-6">
        {rows.length === 0 ? (
          <div className="rounded-md border border-rule bg-surface p-6 text-center text-muted">
            <p>{qn.stateful ? SCREENER_EMPTY_STATE : SCREENER_EMPTY}</p>
            {!qn.stateful && otherCount > 0 && (
              <p className="mt-2">
                <Link
                  href={listHref(key, other, sort)}
                  className="text-brand underline underline-offset-2"
                >
                  {other} güne bak
                </Link>
              </p>
            )}
          </div>
        ) : (
          <>
            <ol className="divide-y divide-rule rounded-md border border-rule bg-surface px-4">
              {rows.map((r) => (
                <Row key={r.company.ticker} row={r} year={year} />
              ))}
            </ol>
            <p className="mt-3 text-sm text-muted tabular-nums">
              {rows.length} / {first.total} şirket gösteriliyor.
            </p>
            {more && (
              <p className="mt-3">
                <Link
                  href={listHref(key, days, sort, show + SHOW_STEP)}
                  scroll={false}
                  className="inline-block rounded-full border border-rule bg-surface px-4 py-2 text-sm hover:border-ink"
                >
                  Devamını göster
                </Link>
              </p>
            )}
          </>
        )}
      </section>
    </>
  );
}

function Row({ row, year }: { row: SearchRow; year: string }) {
  const code = row.company.ticker;
  const head = headlineOf({ ...row, summary: row.title });
  return (
    <li className="grid gap-x-5 gap-y-1.5 py-3.5 sm:grid-cols-[9rem_minmax(0,1fr)]">
      <Link href={`/${code}`} className="self-start hover:underline">
        <span className="block font-bold">{code}</span>
        <span className="block text-sm leading-snug text-muted">
          {row.company.name}
        </span>
        <span className="mt-1 block text-sm text-muted tabular-nums">
          {dayLabel(row.published_at, year)}
        </span>
      </Link>
      <div className="grid content-start gap-1.5">
        <Link
          href={`/${code}/olaylar?dosya=${row.file_id}#dosya-${row.file_id}`}
          className="rounded font-semibold hover:bg-brand-soft"
        >
          {row.line ?? (head.kind === "title" ? `“${head.text}”` : head.text)}
        </Link>
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {row.events.map((t) => (
            <EventTagChip key={t.type} label={t.label} severity={t.severity} />
          ))}
        </span>
        <p className="text-sm text-muted">{searchDevelopmentLine(row, year)}</p>
      </div>
    </li>
  );
}
