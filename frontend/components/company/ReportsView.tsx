import Link from "next/link";
import { AsOfLine } from "@/components/company/AsOfLine";
import { ReportPeriodLine } from "@/components/company/ReportPeriodLine";
import { FilterChips } from "@/components/ui/FilterChips";
import { ApiError, api, type ChangeItem, type PendingReport } from "@/lib/api";
import {
  MIN_COMPARABLE_SENTENCES,
  crossesYearEnd,
  previousNew,
  seriesOf,
} from "@/lib/changes";
import { CHANGE_NOTE, ERROR_LOAD, HIGHLIGHTS_INTRO } from "@/lib/copy";
import { shortDate } from "@/lib/format";
import { newSentences } from "@/lib/story";

const HISTORY = 6;

export async function ReportsView({
  ticker,
  search,
}: {
  ticker: Promise<string>;
  search: Promise<Record<string, string | string[] | undefined>>;
}) {
  const code = (await ticker).toUpperCase();
  const q = await search;
  let list;
  try {
    list = await api.changes(code);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    console.error("changes failed", error);
    return <p className="mt-10 text-muted">{ERROR_LOAD}</p>;
  }
  // reports are compared within their own series: financial or activity, consolidated or solo
  const bySeries = new Map<string, { label: string; items: ChangeItem[] }>();
  for (const c of list.items) {
    if (
      c.comparison !== "previous" ||
      c.prose_sentences < MIN_COMPARABLE_SENTENCES
    )
      continue;
    const s = seriesOf(c);
    const entry = bySeries.get(s.key) ?? { label: s.label, items: [] };
    entry.items.push(c);
    bySeries.set(s.key, entry);
  }
  for (const entry of bySeries.values())
    entry.items.sort((a, b) => (a.published_at < b.published_at ? 1 : -1));
  const keys = [...bySeries.keys()].sort((a, b) =>
    bySeries.get(a)!.items[0].published_at <
    bySeries.get(b)!.items[0].published_at
      ? 1
      : -1,
  );
  const pending = list.pending;

  if (keys.length === 0 && pending.length === 0) {
    return (
      <>
        <AsOfLine ticker={code} />
        <ReportPeriodLine ticker={code} />
        <section className="mt-6" aria-labelledby="reports-h">
          <h2 id="reports-h" className="text-[22px] font-bold tracking-tight">
            Rapor karşılaştırmaları
          </h2>
          <p className="mt-4 rounded-md border border-rule bg-surface p-6 text-center text-muted">
            Karşılaştırmak için aynı türden en az iki rapor gerek, henüz yok.
          </p>
        </section>
      </>
    );
  }

  const pick =
    typeof q.tur === "string" && bySeries.has(q.tur) ? q.tur : keys[0];
  const series = pick ? bySeries.get(pick) : undefined;
  const latest = series?.items[0];
  const before = series?.items[1];

  return (
    <>
      <AsOfLine ticker={code} />
      <ReportPeriodLine ticker={code} />
      <section className="mt-6" aria-labelledby="reports-h">
        <h2 id="reports-h" className="text-[22px] font-bold tracking-tight">
          Rapor karşılaştırmaları
        </h2>
        {keys.length > 1 && (
          <div className="mt-4">
            <FilterChips
              label="Rapor türü"
              options={keys.map((k) => ({
                href: `/${code}/raporlar?tur=${encodeURIComponent(k)}`,
                label: bySeries.get(k)!.label,
                count: bySeries.get(k)!.items.length,
                active: k === pick,
              }))}
            />
          </div>
        )}

        {latest && series && (
          <div className="mt-5 grid max-w-[68ch] gap-1.5">
            <p className="text-[19px] font-semibold">
              {latest.label ?? series.label}
            </p>
            <p className="text-sm text-muted">
              {shortDate(latest.published_at)}
            </p>
            <p>
              {"Karşılaştırıldığı rapor: "}
              {latest.compared_to_label ?? "bir önceki rapor"}
              <span className="text-muted">
                {`, ${shortDate(latest.compared_to_published_at)}.`}
              </span>
            </p>
            <p>{newSentences(latest)}</p>
            {latest.removed_count > 0 && (
              <p>{`Öncekinde olup bunda olmayan ${latest.removed_count} cümle var.`}</p>
            )}
            {before && <p className="text-muted">{previousNew(before)}</p>}
            {crossesYearEnd(latest.label, latest.compared_to_label) && (
              <p className="text-sm text-muted">
                Yıl sonu raporlarında ara dönem raporlarında olmayan bölümler
                var, bu yüzden yeni cümle sayısı yüksek çıkabilir.
              </p>
            )}
            {latest.highlights.length > 0 && (
              <>
                <p className="mt-2 text-sm text-muted">{HIGHLIGHTS_INTRO}</p>
                <ul className="grid gap-1.5">
                  {latest.highlights.map((h) => (
                    <li key={h}>
                      <blockquote className="border-l-[3px] border-brand pl-3 font-reading">
                        “{h}”
                      </blockquote>
                    </li>
                  ))}
                </ul>
              </>
            )}
            <p className="text-sm text-muted">
              Yalnız rakamı değişen cümle yeni sayılmaz.
            </p>
            <p>
              <Link
                href={`/${code}/aciklama/${latest.disclosure_id}`}
                className="text-brand underline underline-offset-2"
              >
                Raporu aç
              </Link>
            </p>
          </div>
        )}

        {series && series.items.length > 1 && (
          <div className="mt-8">
            <h3 className="mb-2 text-[17px] font-bold">Son dönemler</h3>
            <ol className="rounded-md border border-rule bg-surface px-4">
              {series.items.slice(0, HISTORY).map((c) => (
                <li
                  key={c.disclosure_id}
                  className="border-b border-rule last:border-b-0"
                >
                  <Link
                    href={`/${code}/aciklama/${c.disclosure_id}`}
                    className="grid gap-x-4 gap-y-0.5 py-3 hover:bg-brand-soft sm:grid-cols-[minmax(0,1.4fr)_5rem_minmax(0,1.4fr)_7rem]"
                  >
                    <span className="font-semibold">
                      {c.label ?? series.label}
                    </span>
                    <span className="text-sm text-muted">
                      {shortDate(c.published_at)}
                    </span>
                    <span className="text-sm text-muted">
                      {c.compared_to_label ?? "bir önceki rapor"}
                    </span>
                    <span className="text-sm tabular-nums sm:text-right">
                      {`${c.new_count} / ${c.prose_sentences} yeni`}
                    </span>
                  </Link>
                </li>
              ))}
            </ol>
          </div>
        )}

        {pending.length > 0 && (
          <div className="mt-8">
            <h3 className="mb-2 text-[17px] font-bold">
              Karşılaştırması olmayan raporlar
            </h3>
            <PendingList code={code} items={pending.slice(0, PENDING_OPEN)} />
            {pending.length > PENDING_OPEN && (
              <details className="mt-2">
                <summary className="cursor-pointer py-2 font-medium text-brand">
                  {`Diğer ${pending.length - PENDING_OPEN} rapor`}
                </summary>
                <PendingList code={code} items={pending.slice(PENDING_OPEN)} />
              </details>
            )}
          </div>
        )}
      </section>
    </>
  );
}

const PENDING_OPEN = 5;

function PendingList({
  code,
  items,
}: {
  code: string;
  items: PendingReport[];
}) {
  return (
    <ul className="rounded-md border border-rule bg-surface px-4">
      {items.map((p) => (
        <li
          key={p.disclosure_id}
          className="border-b border-rule py-3 last:border-b-0"
        >
          <Link
            href={`/${code}/aciklama/${p.disclosure_id}`}
            className="text-brand underline underline-offset-2"
          >
            {p.label ?? p.subject}
          </Link>
          <span className="text-sm text-muted">
            {`, ${shortDate(p.published_at)}`}
          </span>
          <span className="block text-sm text-muted">
            {CHANGE_NOTE[p.note]}
          </span>
        </li>
      ))}
    </ul>
  );
}
