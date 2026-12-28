import Link from "next/link";
import { FilingText, seenMeanings } from "@/components/ui/FilingText";
import { EventTagChip } from "@/components/ui/EventTagChip";
import { FilterChips } from "@/components/ui/FilterChips";
import { AsOfLine } from "@/components/company/AsOfLine";
import { FileSummary } from "@/components/company/FileSummary";
import { ApiError, api, type EventFile, type RadarItem } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { titleOf } from "@/lib/labels";
import {
  istanbulMonth,
  monthName,
  monthShort,
  monthsBetween,
} from "@/lib/months";
import {
  dateRange,
  displayName,
  gapLabel,
  headlineOf,
  leadTag,
  stepsWithQuote,
  tidyTitle,
  unusualSentence,
} from "@/lib/story";
import { ERROR_LOAD, UNUSUAL_SHORT, developments } from "@/lib/copy";

const RECURRING = [
  { type: "circuit_breaker", label: "Devre kesici" },
  { type: "insider_trade", label: "İçeriden veya büyük ortak pay işlemi" },
];
const SHADE = [
  "",
  "bg-shade-1",
  "bg-shade-2",
  "bg-shade-3 text-paper",
  "bg-shade-4 text-paper",
];
const shade = (n: number) =>
  SHADE[n >= 6 ? 4 : n >= 3 ? 3 : n >= 2 ? 2 : n >= 1 ? 1 : 0];

const notable = (e: RadarItem) =>
  e.events.filter((t) => t.severity === "high" || t.severity === "medium");
const aboutCompany = (e: RadarItem) =>
  e.relevance === "own" || e.relevance === "about" || e.relevance === null;

type Filters = {
  family?: string;
  high: boolean;
  listed: boolean;
  older: boolean;
};

const YEAR = 365 * 86_400_000;

export async function EventsView({
  ticker,
  search,
}: {
  ticker: Promise<string>;
  search: Promise<Record<string, string | string[] | undefined>>;
}) {
  const code = (await ticker).toUpperCase();
  const q = await search;
  const opened = typeof q.dosya === "string" ? q.dosya : undefined;
  const f: Filters = {
    family: typeof q.aile === "string" ? q.aile : undefined,
    high: q.onem === "yuksek",
    listed: q.liste === "1",
    older: q.eski === "1",
  };
  let radar, company;
  try {
    [radar, company] = await Promise.all([api.events(code), api.company(code)]);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    console.error("events failed", error);
    return <p className="mt-10 text-muted">{ERROR_LOAD}</p>;
  }
  if (!company.first_disclosure_at || !company.latest_disclosure_at) {
    return <p className="mt-10 text-muted">Bu şirket için henüz olay yok.</p>;
  }

  const href = (patch: Partial<Filters>) => {
    const next = { ...f, ...patch };
    const p = new URLSearchParams();
    if (next.family) p.set("aile", next.family);
    if (next.high) p.set("onem", "yuksek");
    if (next.listed) p.set("liste", "1");
    if (next.older) p.set("eski", "1");
    if (opened) p.set("dosya", opened);
    const s = p.toString();
    return `/${code}/olaylar${s ? `?${s}` : ""}`;
  };

  const months = monthsBetween(
    istanbulMonth(company.first_disclosure_at),
    istanbulMonth(company.latest_disclosure_at),
  ).slice(-12);
  const byId = new Map(radar.items.map((e) => [e.disclosure_id, e]));
  const developmentsOf = radar.files.filter((x) => x.recurring_type === null);
  const recurringFiles = radar.files.filter((x) => x.recurring_type !== null);
  // a development counts in every month it has a notable disclosure in
  const notableMonths = (x: EventFile) =>
    new Set(
      x.disclosure_ids
        .map((id) => byId.get(id))
        .filter(
          (e): e is RadarItem =>
            e !== undefined && notable(e).length > 0 && aboutCompany(e),
        )
        .map((e) => istanbulMonth(e.published_at)),
    );
  const count = (family: string, m: string) =>
    developmentsOf.filter((x) => x.family === family && notableMonths(x).has(m))
      .length;
  const recurring = (type: string, m: string) =>
    radar.items.filter(
      (e) =>
        istanbulMonth(e.published_at) === m &&
        e.relevance !== "listed" &&
        e.events.some((t) => t.type === type),
    ).length;
  const unusual = new Map(
    radar.unusual.map((u) => [`${u.type}|${u.month}`, u]),
  );

  const since = new Date(
    Date.parse(company.latest_disclosure_at) - YEAR,
  ).toISOString();
  const inFamily = developmentsOf.filter(
    (x) =>
      (!f.family || x.family === f.family) &&
      (!f.high || x.severity === "high"),
  );
  // an opened development older than 12 months is shown with the rest
  const openedOlder = inFamily.some(
    (x) => x.file_id === opened && x.latest_at < since,
  );
  const showAll = f.older || openedOlder;
  const shown = showAll
    ? inFamily
    : inFamily.filter((x) => x.latest_at >= since);
  const olderCount = inFamily.length - shown.length;
  const listed = f.listed
    ? radar.items.filter(
        (e) =>
          e.relevance === "listed" &&
          notable(e).length > 0 &&
          (!f.family || notable(e).some((t) => t.family === f.family)),
      )
    : [];
  const titles = new Map(radar.files.map((x) => [x.file_id, x]));
  const nextOf = new Map<string, EventFile>();
  for (const x of [...developmentsOf].reverse())
    if (x.previous_file_id) nextOf.set(x.previous_file_id, x);
  const seen = seenMeanings();
  const totalSteps = shown.reduce((n, x) => n + x.count, 0);
  const unusualRows = radar.unusual
    .filter((u) => months.includes(u.month))
    .reverse();

  const relatedLink = (lead: string, x: EventFile) => (
    <p className="mt-3 text-sm">
      {lead}{" "}
      <Link
        href={`/${code}/olaylar?dosya=${x.file_id}#dosya-${x.file_id}`}
        className="text-brand underline underline-offset-2"
      >
        {x.title ? `“${tidyTitle(x.title)}”` : "Başlıksız açıklama"}
      </Link>
      <span className="text-muted">, {shortDate(x.first_at)}.</span>
    </p>
  );

  return (
    <>
      <AsOfLine ticker={code} />
      <section className="mt-6" aria-labelledby="events-h">
        <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3 sm:mb-3">
          <h2 id="events-h" className="text-[22px] font-bold tracking-tight">
            Gelişmeler
          </h2>
          <span className="text-sm text-muted">
            {showAll
              ? `Tüm zamanlarda ${developments(shown.length, totalSteps)}.`
              : `Son 12 ayda ${developments(shown.length, totalSteps)}.`}
          </span>
        </div>
        <p className="mb-3 max-w-[70ch] text-sm text-muted sm:mb-4">
          Aynı konudaki açıklamalar tek gelişmede toplanır.{" "}
          <Link
            href="/yontem"
            className="text-brand underline underline-offset-2"
          >
            Yöntem
          </Link>
        </p>
        <div className="grid gap-2.5">
          <FilterChips
            scrollOnPhone
            label="Olay türü"
            options={[
              {
                href: href({ family: undefined }),
                label: "Tümü",
                active: !f.family,
              },
              ...radar.families.map((fam) => ({
                href: href({ family: fam.key }),
                label: fam.label,
                active: f.family === fam.key,
              })),
            ]}
          />
          <FilterChips
            scrollOnPhone
            label="Gösterim"
            options={[
              {
                href: href({ high: !f.high }),
                label: "Yalnızca yüksek önem",
                active: f.high,
              },
              {
                href: href({ listed: !f.listed }),
                label: "Listelerdekiler de",
                active: f.listed,
              },
            ]}
          />
        </div>
        {shown.length === 0 ? (
          <p className="mt-6 rounded-md border border-rule bg-surface p-6 text-center text-muted">
            Bu filtrede gelişme yok.
          </p>
        ) : (
          <ul className="mt-4 grid gap-3 sm:mt-5">
            {shown.map((x) => {
              const previous = x.previous_file_id
                ? titles.get(x.previous_file_id)
                : undefined;
              const next = nextOf.get(x.file_id);
              const steps = x.disclosure_ids
                .map((id) => byId.get(id))
                .filter((e): e is RadarItem => e !== undefined);
              const first = steps[0];
              const lastStep =
                steps.length > 1 ? steps[steps.length - 1] : null;
              const lastHead = lastStep ? headlineOf(lastStep) : null;
              const meaning = first
                ? (first.explain ?? leadTag(first.events)?.meaning ?? null)
                : null;
              const showMeaning = meaning && !seen.has(meaning);
              if (meaning) seen.add(meaning);
              const quoted = stepsWithQuote(
                steps.map((e) => ({
                  disclosure_id: e.disclosure_id,
                  title: titleOf(e),
                  events: e.events,
                })),
              );
              const headTypes = first
                ? first.events
                    .map((t) => t.type)
                    .sort()
                    .join()
                : "";
              return (
                <li
                  key={x.file_id}
                  id={`dosya-${x.file_id}`}
                  className="rounded-md border border-rule bg-surface"
                >
                  <details open={opened === x.file_id || shown.length === 1}>
                    <summary className="cursor-pointer list-none px-4 py-3.5 hover:bg-brand-soft">
                      <FileSummary
                        f={x}
                        last={
                          lastStep && lastHead
                            ? {
                                date: shortDate(lastStep.published_at),
                                text:
                                  lastHead.kind === "title"
                                    ? `“${lastHead.text}”`
                                    : lastHead.text,
                              }
                            : null
                        }
                        meaning={showMeaning ? meaning : null}
                      />
                      <span className="mt-1 block text-sm text-brand underline underline-offset-2">
                        Adımları gör
                      </span>
                    </summary>
                    <div className="border-t border-rule px-4 pb-3">
                      {previous &&
                        relatedLink("Bundan önceki gelişme:", previous)}
                      {next && relatedLink("Sonraki gelişme:", next)}
                      <p className="mt-3 text-sm text-muted">
                        {`${steps.length} adım, ${dateRange(x.first_at, x.latest_at)}.`}
                      </p>
                      <ol className="mt-1">
                        {steps.map((e, i) => {
                          const title = titleOf(e);
                          const gap =
                            i > 0
                              ? gapLabel(
                                  steps[i - 1].published_at,
                                  e.published_at,
                                )
                              : null;
                          const types = e.events
                            .map((t) => t.type)
                            .sort()
                            .join();
                          const chips =
                            i === 0 || types !== headTypes
                              ? e.events.map((t) => (
                                  <EventTagChip
                                    key={t.type}
                                    label={t.label}
                                    severity={t.severity}
                                  />
                                ))
                              : null;
                          return (
                            <li
                              key={e.disclosure_id}
                              className="border-b border-rule last:border-0"
                            >
                              <Link
                                href={`/${code}/aciklama/${e.disclosure_id}`}
                                className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-x-4 gap-y-1 px-1 py-3 hover:bg-brand-soft"
                              >
                                <span className="text-sm text-muted">
                                  {`${i + 1}. ${shortDate(e.published_at)}`}
                                  {gap && (
                                    <span className="block text-xs">{gap}</span>
                                  )}
                                </span>
                                <FilingText
                                  title={title}
                                  lead={e.lead}
                                  explain={e.explain}
                                  filing={e}
                                  tags={e.events}
                                  showQuote={quoted.has(e.disclosure_id)}
                                  foldCut
                                  chips={chips}
                                  seen={seen}
                                />
                              </Link>
                            </li>
                          );
                        })}
                      </ol>
                    </div>
                  </details>
                </li>
              );
            })}
          </ul>
        )}
        {olderCount > 0 && (
          <p className="mt-4">
            <Link
              href={href({ older: true })}
              className="inline-block rounded-md border border-brand px-4 py-2 font-semibold text-brand hover:bg-brand-soft"
            >
              Daha eski gelişmeler
            </Link>{" "}
            <span className="text-sm text-muted tabular-nums">
              {olderCount}
            </span>
          </p>
        )}

        {listed.length > 0 && (
          <div className="mt-8">
            <h3 className="border-b-2 border-ink pb-1.5 text-[17px] font-bold">
              Listelerde adı geçenler
            </h3>
            <ul>
              {listed.map((e) => (
                <li key={e.disclosure_id} className="border-b border-rule">
                  <Link
                    href={`/${code}/aciklama/${e.disclosure_id}`}
                    className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-4 px-1 py-3 hover:bg-brand-soft"
                  >
                    <span className="text-sm text-muted tabular-nums">
                      {shortDate(e.published_at)}
                    </span>
                    <span>
                      {titleOf(e)}
                      <span className="mt-1 block text-sm text-muted">
                        {displayName(e.filer_name)}. Birçok hisseyi sıralayan
                        duyuru.
                      </span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <details className="mt-10 rounded-md border border-rule bg-surface">
        <summary className="cursor-pointer px-4 py-3 font-semibold">
          Aylara göre dağılım
        </summary>
        <p className="px-4 text-sm text-muted">
          Üst satırlar gelişme, alttaki satırlar bildirim sayar. Hücredeki sayı:
          o ay kayda değer açıklaması olan gelişme ya da bildirim.
        </p>
        <div
          className="m-3 overflow-x-auto"
          tabIndex={0}
          role="region"
          aria-label="Aylara göre olay tablosu"
        >
          <table className="w-full min-w-[640px] border-separate border-spacing-[3px]">
            <caption className="sr-only">
              Olay türü ve aya göre gelişme ve bildirim sayısı
            </caption>
            <thead>
              <tr>
                <th
                  scope="col"
                  className="w-48 px-1 text-left text-sm font-medium"
                >
                  Olay türü
                </th>
                {months.map((m, i) => (
                  <th
                    key={m}
                    scope="col"
                    className="px-1 text-center text-[13px] font-medium whitespace-nowrap text-muted"
                  >
                    {monthShort(m)}
                    {(i === 0 || m.endsWith("-01")) && (
                      <span className="block">{m.slice(2, 4)}</span>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {radar.families.map((fam) => (
                <tr key={fam.key}>
                  <th
                    scope="row"
                    className="px-1 text-left text-sm font-normal"
                  >
                    {fam.label}
                  </th>
                  {months.map((m) => {
                    const n = count(fam.key, m);
                    return (
                      <td
                        key={m}
                        className={`h-8 rounded text-center text-[13px] font-semibold tabular-nums ${n ? shade(n) : "bg-paper"}`}
                        title={n ? `${monthName(m)}: ${n}` : undefined}
                      >
                        {n || ""}
                      </td>
                    );
                  })}
                </tr>
              ))}
              <tr>
                <th
                  scope="row"
                  colSpan={months.length + 1}
                  className="px-1 pt-3 text-left text-[13px] font-normal text-muted"
                >
                  {UNUSUAL_SHORT}
                </th>
              </tr>
              {RECURRING.map((r) => (
                <tr key={r.type}>
                  <th
                    scope="row"
                    className="px-1 text-left text-sm font-normal"
                  >
                    {r.label}
                  </th>
                  {months.map((m) => {
                    const n = recurring(r.type, m);
                    const u = unusual.get(`${r.type}|${m}`);
                    return (
                      <td
                        key={m}
                        className={`h-8 rounded text-center text-[13px] font-semibold tabular-nums ${u ? "bg-risk-soft text-risk outline-2 -outline-offset-2 outline-risk" : "bg-paper"}`}
                        title={
                          u
                            ? `${monthName(m)}: ${n}. Olağan dışı. Diğer ${u.peer_count} şirkette tipik sayı ${Math.round(u.market_typical)}`
                            : n
                              ? `${monthName(m)}: ${n}`
                              : undefined
                        }
                      >
                        {n || ""}
                        {u && <span className="sr-only"> (olağan dışı)</span>}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>

      {recurringFiles.length > 0 && (
        <details className="mt-4 rounded-md border border-rule bg-surface">
          <summary className="cursor-pointer px-4 py-3 font-semibold">
            Tekrarlayan bildirimler
          </summary>
          <p className="px-4 text-sm text-muted">
            Her tür ve ay tek satır. Gelişme sayılmaz.
          </p>
          {unusualRows.length > 0 && (
            <ul className="grid gap-2 px-4 pt-2 text-[15px]">
              {unusualRows.map((u) => (
                <li key={`${u.type}|${u.month}`}>{unusualSentence(u)}</li>
              ))}
            </ul>
          )}
          <ul className="px-4 pb-3">
            {[...recurringFiles]
              .sort((a, b) => (a.month! < b.month! ? 1 : -1))
              .map((x) => (
                <li
                  key={x.file_id}
                  className="flex justify-between gap-3 border-b border-rule py-2 last:border-0"
                >
                  <span>
                    {monthName(x.month!)}: {x.recurring_label}
                  </span>
                  <span className="text-muted tabular-nums">
                    {x.count} bildirim
                  </span>
                </li>
              ))}
          </ul>
        </details>
      )}
    </>
  );
}
