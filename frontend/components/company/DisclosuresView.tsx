import Link from "next/link";
import { AsOfLine } from "@/components/company/AsOfLine";
import { FilingText, seenMeanings } from "@/components/ui/FilingText";
import { EventTagChip } from "@/components/ui/EventTagChip";
import { FilterChips } from "@/components/ui/FilterChips";
import { Pager } from "@/components/ui/Pager";
import { ERROR_LOAD } from "@/lib/copy";
import { ApiError, api, type DisclosureRow, type Relevance } from "@/lib/api";
import { formatDate, shortDate, yearOf } from "@/lib/format";
import { titleOf } from "@/lib/labels";
import { istanbulMonth, monthName } from "@/lib/months";

const VIEWS: {
  key: string;
  label: string;
  relevance: Relevance[];
  note?: string;
}[] = [
  { key: "", label: "Şirketle ilgili", relevance: ["own", "about"] },
  { key: "sirket", label: "Şirketin açıklamaları", relevance: ["own"] },
  { key: "hakkinda", label: "Şirket hakkında", relevance: ["about"] },
  {
    key: "liste",
    label: "Listelerde",
    relevance: ["listed"],
    note: "Onlarca hisseyi birlikte sıralayan KAP, Borsa ya da SPK duyuruları.",
  },
  {
    key: "rutin",
    label: "Rutin",
    relevance: ["routine"],
    note: "Devre kesici, endeks, hak kullanımı, şube açılışı gibi bildirimler.",
  },
];

const timeFmt = new Intl.DateTimeFormat("tr-TR", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Istanbul",
});
const dayKey = (iso: string) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Istanbul" }).format(
    new Date(iso),
  );
const monthHeading = (m: string) =>
  m.startsWith(String(yearOf(new Date())))
    ? monthName(m).replace(/ \d{4}$/, "")
    : monthName(m);

/** Repeats of one notice by one filer on the same day become one group. */
function grouped(items: DisclosureRow[]): DisclosureRow[][] {
  const out: DisclosureRow[][] = [];
  for (const d of items) {
    const last = out[out.length - 1]?.[0];
    if (
      last &&
      dayKey(last.published_at) === dayKey(d.published_at) &&
      titleOf(last) === titleOf(d) &&
      last.filer_name === d.filer_name
    )
      out[out.length - 1].push(d);
    else out.push([d]);
  }
  return out;
}

export async function DisclosuresView({
  ticker,
  search,
}: {
  ticker: Promise<string>;
  search: Promise<Record<string, string | string[] | undefined>>;
}) {
  const code = (await ticker).toUpperCase();
  const q = await search;
  const view =
    VIEWS.find((v) => v.key === (typeof q.ilgi === "string" ? q.ilgi : "")) ??
    VIEWS[0];
  const page = Math.max(1, Number(q.sayfa) || 1);
  let result, company;
  try {
    [result, company] = await Promise.all([
      api.disclosures(code, { relevance: view.relevance, page }),
      api.company(code),
    ]);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    console.error("disclosures failed", error);
    return <p className="mt-10 text-muted">{ERROR_LOAD}</p>;
  }
  const href = (key: string, p = 1) => {
    const s = new URLSearchParams();
    if (key) s.set("ilgi", key);
    if (p > 1) s.set("sayfa", String(p));
    const qs = s.toString();
    return `/${code}/aciklamalar${qs ? `?${qs}` : ""}`;
  };
  const count = (v: (typeof VIEWS)[number]) =>
    v.relevance.reduce((n, r) => n + result.counts[r], 0);

  const seen = seenMeanings();
  const sections: { month: string; groups: DisclosureRow[][] }[] = [];
  for (const g of grouped(result.items)) {
    const month = istanbulMonth(g[0].published_at);
    const last = sections[sections.length - 1];
    if (last?.month === month) last.groups.push(g);
    else sections.push({ month, groups: [g] });
  }
  const row = (d: DisclosureRow) => {
    const title = titleOf(d);
    const body = (
      <FilingText
        title={title}
        lead={d.lead}
        explain={d.explain}
        filing={d}
        tags={d.events}
        chips={
          <>
            {d.events
              .filter((t) => t.severity !== "recurring")
              .map((t) => (
                <EventTagChip
                  key={t.type}
                  label={t.label}
                  severity={t.severity}
                />
              ))}
            {view.key === "" && d.relevance === "about" && (
              <span>Şirket hakkında</span>
            )}
          </>
        }
        seen={seen}
      />
    );
    return { body };
  };

  return (
    <>
      <AsOfLine ticker={code} />
      <section className="mt-6" aria-labelledby="disclosures-h">
        <h2
          id="disclosures-h"
          className="mb-3 text-[22px] font-bold tracking-tight"
        >
          Tüm açıklamalar
        </h2>
        <FilterChips
          label="Açıklamanın şirketle ilişkisi"
          options={VIEWS.map((v) => ({
            href: href(v.key),
            label: v.label,
            count: count(v),
            active: v === view,
          }))}
        />
        {view.note && <p className="mt-2 text-sm text-muted">{view.note}</p>}
        {result.items.length === 0 ? (
          <p className="mt-4 rounded-md border border-rule bg-surface p-6 text-center text-muted">
            {page > 1 ? (
              <>
                Bu sayfada açıklama yok.{" "}
                <Link
                  href={href(view.key)}
                  className="text-brand underline underline-offset-2"
                >
                  İlk sayfaya dön
                </Link>
              </>
            ) : (
              "Bu türde açıklama yok."
            )}
          </p>
        ) : (
          sections.map((sec) => (
            <div key={sec.month}>
              <h3 className="mt-6 text-[17px] font-bold">
                {monthHeading(sec.month)}
              </h3>
              <ul className="mt-2 divide-y divide-rule rounded-md border border-rule bg-surface px-4">
                {sec.groups.map((g) => {
                  const first = row(g[0]);
                  if (g.length === 1)
                    return (
                      <li key={g[0].disclosure_id}>
                        <Link
                          href={`/${code}/aciklama/${g[0].disclosure_id}`}
                          className="grid gap-x-5 gap-y-1 py-3.5 hover:bg-brand-soft sm:grid-cols-[6rem_minmax(0,1fr)]"
                        >
                          <span className="text-sm text-muted tabular-nums">
                            {shortDate(g[0].published_at)}
                          </span>
                          {first.body}
                        </Link>
                      </li>
                    );
                  return (
                    <li key={g[0].disclosure_id}>
                      <details>
                        <summary className="grid cursor-pointer list-none gap-x-5 gap-y-1 py-3.5 hover:bg-brand-soft sm:grid-cols-[6rem_minmax(0,1fr)]">
                          <span className="text-sm text-muted tabular-nums">
                            {shortDate(g[0].published_at)}
                          </span>
                          <span className="grid gap-1.5">
                            {first.body}
                            <span className="text-sm text-brand underline underline-offset-2">
                              {`${g.length} kez, aynı gün`}
                            </span>
                          </span>
                        </summary>
                        <ol className="pb-3 pl-[calc(6rem+1.25rem)] text-sm">
                          {g.map((d) => (
                            <li key={d.disclosure_id}>
                              <Link
                                href={`/${code}/aciklama/${d.disclosure_id}`}
                                className="inline-block py-1 text-brand underline underline-offset-2"
                              >
                                {timeFmt.format(new Date(d.published_at))}
                              </Link>
                            </li>
                          ))}
                        </ol>
                      </details>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))
        )}
        <Pager
          page={result.page}
          pages={Math.max(1, Math.ceil(result.total / result.page_size))}
          total={result.total}
          href={(p) => href(view.key, p)}
        />
        {company.first_disclosure_at && (
          <p className="mt-6 text-sm text-muted">
            {`Liste başlangıcı: ${formatDate(company.first_disclosure_at)}.`}
          </p>
        )}
      </section>
    </>
  );
}
