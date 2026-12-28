import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";
import { ApiUnavailable } from "@/components/ApiUnavailable";
import { DayBars } from "@/components/season/DayBars";
import { FilterChips } from "@/components/ui/FilterChips";
import {
  ApiError,
  api,
  type Season,
  type SeasonExtension,
  type SeasonNotYet,
  type SeasonPeriods,
} from "@/lib/api";
import { ERROR_LOAD } from "@/lib/copy";
import {
  EXTENSION_OUTCOMES,
  SEASON_DAYS,
  SEASON_EXTENSIONS,
  SEASON_METHOD,
  SEASON_NOT_YET,
  SEASON_NOT_YET_EMPTY,
  SEASON_NO_EXTENSION,
  SEASON_PERIODS,
  SEASON_SCOPE,
  SEASON_TITLE,
  busiestLine,
  dayText,
  extensionLine,
  extensionRowsApart,
  extensionsUp,
  extensionReport,
  kapLine,
  listClosedLine,
  notYetShown,
  standing,
  untilDay,
  yearOfDay,
} from "@/lib/season";

export async function SeasonView({ period }: { period: string | null }) {
  let periods: SeasonPeriods;
  let season: Season;
  try {
    [periods, season] = await Promise.all([
      api.seasonPeriods(),
      api.season(period),
    ]);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 0) return <ApiUnavailable />;
    // not a period the API can answer for
    if (error.status === 404 || error.status === 422) notFound();
    console.error("season failed", error);
    return <p className="mt-10 text-muted">{ERROR_LOAD}</p>;
  }
  const year = yearOfDay(season.as_of);
  const sentences = standing(season, year);
  const end = season.period_end;
  const apart = extensionRowsApart(season);

  return (
    <>
      <section aria-labelledby="season-h">
        <h1
          id="season-h"
          className="text-[clamp(28px,4vw,40px)] leading-tight font-extrabold tracking-tight"
        >
          {SEASON_TITLE}
        </h1>
        <div className="mt-3 grid max-w-[72ch] gap-1.5">
          {sentences.map((t, i) => (
            <p
              key={t}
              className={i === 0 ? "text-[19px] font-semibold" : "text-base"}
            >
              {t}
            </p>
          ))}
          <p id="as-of" className="text-[15px] text-muted">
            {dayText(season.as_of, year)} itibarıyla.
          </p>
        </div>
        {periods.items.length > 0 && (
          <div className="mt-5 flex flex-wrap items-center gap-x-3 gap-y-2">
            <span className="text-sm text-muted">{SEASON_PERIODS}</span>
            <FilterChips
              label={SEASON_PERIODS}
              options={periods.items.map((p) => ({
                href: `/rapor-sezonu/${p.period_end}`,
                label: dayText(p.period_end, year),
                active: p.period_end === end,
              }))}
            />
          </div>
        )}
      </section>

      {end !== null && (
        <>
          <section aria-labelledby="days-h" className="mt-10">
            <h2 id="days-h" className="text-[22px] font-bold tracking-tight">
              {SEASON_DAYS}
            </h2>
            {season.busiest && (
              <p className="mt-2">
                {busiestLine(
                  season.busiest.day,
                  season.busiest.companies,
                  year,
                )}
              </p>
            )}
            <DayBars
              byDay={season.by_day}
              busiest={season.busiest}
              periodEnd={end}
              year={year}
            />
            <p className="mt-4 text-sm text-muted">
              {kapLine(season.kap_marked)}
            </p>
          </section>

          <section aria-labelledby="not-yet-h" className="mt-10">
            <h2 id="not-yet-h" className="text-[22px] font-bold tracking-tight">
              {SEASON_NOT_YET}
            </h2>
            {!season.list_open ? (
              <p
                id="list-closed"
                className="mt-4 rounded-md border border-rule bg-surface p-6 text-muted"
              >
                {listClosedLine(season.list_base, season.list_filed)}
              </p>
            ) : (
              <p className="mt-2 text-sm text-muted">{SEASON_SCOPE}</p>
            )}
            {!season.list_open ? null : season.not_yet.items.length === 0 ? (
              <p className="mt-4 rounded-md border border-rule bg-surface p-6 text-center text-muted">
                {SEASON_NOT_YET_EMPTY}
              </p>
            ) : (
              <>
                <ul className="mt-4 divide-y divide-rule rounded-md border border-rule bg-surface px-4">
                  {season.not_yet.items.map((r) => (
                    <NotYetRow key={r.ticker} row={r} year={year} />
                  ))}
                </ul>
                {season.not_yet.total > season.not_yet.items.length && (
                  <p className="mt-3 text-sm text-muted">
                    {notYetShown(season.not_yet.items.length)}
                  </p>
                )}
              </>
            )}
          </section>

          <section aria-labelledby="ext-h" className="mt-10">
            <h2 id="ext-h" className="text-[22px] font-bold tracking-tight">
              {SEASON_EXTENSIONS}
            </h2>
            <p className="mt-2">
              {extensionLine(season.extension_counts.total)}
            </p>
            {season.extension_counts.total > 0 && (
              <>
                <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm">
                  {(
                    Object.keys(
                      EXTENSION_OUTCOMES,
                    ) as SeasonExtension["outcome"][]
                  )
                    .filter((k) => season.extension_counts[k] > 0)
                    .map((k) => (
                      <li key={k}>
                        {EXTENSION_OUTCOMES[k]}{" "}
                        <span className="font-bold tabular-nums">
                          {season.extension_counts[k]}
                        </span>
                      </li>
                    ))}
                </ul>
                {apart.pointedUp > 0 && (
                  <p className="mt-3 text-sm text-muted">
                    {extensionsUp(apart.pointedUp)}
                  </p>
                )}
                {apart.shown.length > 0 && (
                  <ul className="mt-4 divide-y divide-rule rounded-md border border-rule bg-surface px-4">
                    {apart.shown.map((e) => (
                      <ExtensionRow key={e.ticker} row={e} year={year} />
                    ))}
                  </ul>
                )}
              </>
            )}
          </section>
        </>
      )}

      <p className="mt-10 max-w-[72ch] text-sm text-muted">{SEASON_METHOD}</p>
    </>
  );
}

function Company({ ticker, name }: { ticker: string; name: string }) {
  return (
    <Link href={`/${ticker}`} className="self-start hover:underline">
      <span className="block font-bold">{ticker}</span>
      <span className="block text-sm leading-snug text-muted">{name}</span>
    </Link>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd className="tabular-nums">{children}</dd>
    </div>
  );
}

function NotYetRow({ row, year }: { row: SeasonNotYet; year: number }) {
  return (
    <li className="grid gap-x-5 gap-y-1.5 py-3.5 sm:grid-cols-[9rem_minmax(0,1fr)]">
      <Company ticker={row.ticker} name={row.name} />
      <dl className="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2">
        <Fact label="Geçen yılın raporu">
          {dayText(row.last_year_day, year)}
        </Fact>
        <Fact label="Ek süre">
          {row.extended_to ? (
            <>
              {untilDay(row.extended_to, year)}
              {row.notice_day && (
                <span className="block text-muted">
                  {`SPK duyurusu ${dayText(row.notice_day, year)}`}
                </span>
              )}
            </>
          ) : (
            SEASON_NO_EXTENSION
          )}
        </Fact>
      </dl>
    </li>
  );
}

function ExtensionRow({ row, year }: { row: SeasonExtension; year: number }) {
  return (
    <li className="grid gap-x-5 gap-y-1.5 py-3.5 sm:grid-cols-[9rem_minmax(0,1fr)]">
      <Company ticker={row.ticker} name={row.name} />
      <dl className="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2">
        <Fact label="Ek süre">
          {untilDay(row.extended_to, year)}
          <span className="block text-muted">
            {`SPK duyurusu ${dayText(row.notice_day, year)}`}
          </span>
        </Fact>
        <Fact label="Rapor">{extensionReport(row, year)}</Fact>
      </dl>
    </li>
  );
}
