import Link from "next/link";
import { ApiUnavailable } from "@/components/ApiUnavailable";
import { FilterChips } from "@/components/ui/FilterChips";
import {
  ApiError,
  api,
  onApiError,
  type ScreenerIndex as Index,
} from "@/lib/api";
import {
  SCREENER_INDEX_RULE,
  SCREENER_LEAD,
  SCREENER_LOWER_BOUND,
  SCREENER_STATE_NOTE,
} from "@/lib/copy";
import { yearOf } from "@/lib/format";
import { SEASON_LINK, SEASON_LINK_LEAD } from "@/lib/season";
import { dayLabel, formatCount, periodOf } from "@/lib/story";
import { periodFrom } from "./params";

export async function ScreenerIndexView({
  search,
}: {
  search: Promise<Record<string, string | string[] | undefined>>;
}) {
  const days = periodFrom((await search).gun);
  const statusAsked = api.marketStatus(7).catch(onApiError(null));
  let index: Index;
  try {
    index = await api.screenerQuestions();
  } catch (error) {
    if (error instanceof ApiError && error.status === 0)
      return <ApiUnavailable />;
    throw error;
  }
  const status = await statusAsked;
  const year = String(yearOf(new Date(status?.as_of ?? index.until)));
  const since = days === 30 ? index.since_30 : index.since_90;
  const atLeast = (q: Index["items"][number]) =>
    days === 30 ? q.at_least_30 : q.at_least_90;
  const lowerBound = index.items.some(atLeast);
  const hasState = index.items.some((q) => q.stateful);

  return (
    <>
      <section aria-labelledby="screener-h">
        <h1
          id="screener-h"
          className="text-[clamp(28px,4vw,40px)] leading-tight font-extrabold tracking-tight"
        >
          Tarayıcı
        </h1>
        <div className="mt-3 grid max-w-[72ch] gap-1.5 text-[15px] text-muted">
          <p>{SCREENER_LEAD}</p>
          <p id="as-of">
            {dayLabel(status?.as_of ?? index.until, year)} itibarıyla.
          </p>
          <p id="range">
            Sayılar {periodOf(since, index.until, year)} arasını kapsıyor.
          </p>
        </div>
        <div className="mt-5 flex flex-wrap items-center gap-x-3 gap-y-2">
          <span className="text-sm text-muted">Dönem</span>
          <FilterChips
            label="Dönem"
            options={[30, 90].map((d) => ({
              href: `/tarayici?gun=${d}`,
              label: `${d} gün`,
              active: d === days,
            }))}
          />
        </div>
      </section>

      <div className="mt-7 grid items-start gap-5 md:grid-cols-2">
        {index.groups.map((g) => {
          const questions = index.items.filter((q) => q.group === g.key);
          if (questions.length === 0) return null;
          return (
            <section
              key={g.key}
              aria-labelledby={`g-${g.key}`}
              className="rounded-md border border-rule bg-surface"
            >
              <h2
                id={`g-${g.key}`}
                className="border-b border-rule px-4 py-2.5 text-[17px] font-bold"
              >
                {g.label}
              </h2>
              <ul className="divide-y divide-rule">
                {questions.map((q) => {
                  const n = days === 30 ? q.companies_30 : q.companies_90;
                  return (
                    <li key={q.key}>
                      <Link
                        href={`/tarayici/${q.key}?gun=${q.stateful ? 30 : days}`}
                        className="flex min-h-11 items-center justify-between gap-4 px-4 py-3 hover:bg-brand-soft"
                      >
                        <span>{q.title}</span>
                        <span className="shrink-0 font-bold tabular-nums">
                          {atLeast(q) && (
                            <span className="mr-1 text-sm font-normal text-muted">
                              en az
                            </span>
                          )}
                          {formatCount(n)}
                          <span className="sr-only"> şirket</span>
                        </span>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
      </div>

      <p id="rule" className="mt-6 max-w-[72ch] text-sm text-muted">
        {SCREENER_INDEX_RULE}
        {hasState && ` ${SCREENER_STATE_NOTE}`}
        {lowerBound && ` ${SCREENER_LOWER_BOUND}`}
      </p>
      <p id="season-link" className="mt-2 max-w-[72ch] text-sm text-muted">
        {SEASON_LINK_LEAD}{" "}
        <Link
          href="/rapor-sezonu"
          className="text-brand underline underline-offset-2"
        >
          {SEASON_LINK}
        </Link>
      </p>
    </>
  );
}
