import Link from "next/link";
import { PriceChart } from "@/components/company/PriceChart";
import { StatusCard } from "@/components/company/StatusCard";
import { WhatHappened } from "@/components/company/WhatHappened";
import { EventTagChip } from "@/components/ui/EventTagChip";
import { FilingText } from "@/components/ui/FilingText";
import { ApiError, api, onApiError } from "@/lib/api";
import { formatDate, percent, shortDate, withEnding } from "@/lib/format";
import {
  COMPARED_COMPANIES,
  ERROR_LOAD,
  HIGHLIGHTS_INTRO,
  NO_DATA_YET,
} from "@/lib/copy";
import {
  coverageSentence,
  headlineOf,
  newSentences,
  titleOfFiling,
  unusualSentence,
  whatHappened,
} from "@/lib/story";

const LISTED = 6;

export async function SummaryView({ ticker }: { ticker: Promise<string> }) {
  const code = (await ticker).toUpperCase();
  let o;
  try {
    o = await api.overview(code);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      return (
        <p className="mt-10 max-w-xl text-muted">
          Bu şirket için gösterilecek açıklama yok. {NO_DATA_YET}
        </p>
      );
    }
    if (!(error instanceof ApiError)) throw error; // Next.js signals
    console.error("overview failed", error);
    return <p className="mt-10 text-muted">{ERROR_LOAD}</p>;
  }
  const [prices, status] = await Promise.all([
    api.prices(code).catch(onApiError(null)),
    api.status(code).catch(onApiError(null)),
  ]);
  const partial = o.covered_from > o.before_from;
  const rep = o.report;
  const main = o.main_event;
  const stories = whatHappened(
    o.latest_events,
    LISTED + 1,
    o.latest_files,
  ).filter((s) => !main || s.file || !s.ids.includes(main.disclosure_id));
  const head = main ? headlineOf(main) : null;
  const coverage = coverageSentence(o.list_from, o.text_from);
  const unusual = o.unusual.slice(-3).reverse();

  return (
    <div className="mt-6 sm:mt-10">
      <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div>
          <p id="as-of" className="text-sm text-muted">
            {formatDate(o.anchor)} itibarıyla.
          </p>
          <section aria-labelledby="main-h" className="mt-2">
            <h2
              id="main-h"
              className="max-w-[44ch] text-[clamp(20px,2.8vw,30px)] leading-snug font-semibold tracking-tight"
            >
              {main
                ? head?.kind === "title"
                  ? `“${head.text}”`
                  : head?.text
                : "Son 90 günde kayda değer bir açıklama yok."}
            </h2>
            {main && (
              <p className="mt-1.5 text-sm text-muted tabular-nums">
                {shortDate(main.published_at)}
              </p>
            )}
            {main && (
              <div className="mt-3 max-w-[62ch]">
                <FilingText
                  title={titleOfFiling(main)}
                  lead={main.lead}
                  explain={main.explain}
                  filing={main}
                  tags={main.events}
                  titleIn={head?.kind === "title" ? "none" : "meta"}
                  chips={main.events.map((t) => (
                    <EventTagChip
                      key={t.type}
                      label={t.label}
                      severity={t.severity}
                    />
                  ))}
                />
                <Link
                  href={`/${code}/aciklama/${main.disclosure_id}`}
                  className="mt-2 inline-block text-brand underline underline-offset-2"
                >
                  Açıklamayı oku
                </Link>
              </div>
            )}
          </section>

          <section className="mt-10" aria-labelledby="latest-h">
            <div className="mb-3 flex items-baseline justify-between gap-4">
              <h2
                id="latest-h"
                className="text-[22px] font-bold tracking-tight"
              >
                Son gelişmeler
              </h2>
              <Link
                href={`/${code}/olaylar`}
                className="text-brand underline underline-offset-2"
              >
                Tümünü gör
              </Link>
            </div>
            <WhatHappened code={code} stories={stories.slice(0, LISTED)} />
          </section>

          <p className="mt-6 max-w-[62ch] text-[15px]">
            Son 90 günde{" "}
            <b className="font-bold tabular-nums">{o.recent_files}</b> gelişme,{" "}
            <span className="tabular-nums">{o.recent_total}</span> açıklama.
            Önceki 12 ayda{" "}
            <span className="tabular-nums">{o.before_files}</span> gelişme
            vardı.
            {partial &&
              ` Kayıtlar ${formatDate(o.covered_from)} tarihinde başlıyor, 12 ayın tamamı yok.`}{" "}
            <span className="text-muted">
              Yalnızca kayda değer açıklamalar sayılır.{" "}
              <Link
                href="/yontem"
                className="text-brand underline underline-offset-2"
              >
                Yöntemi oku
              </Link>
            </span>
          </p>
        </div>

        <div className="grid gap-6">
          {status && <StatusCard code={code} status={status} />}
          {prices && <PriceChart prices={prices} />}
        </div>
      </div>

      <section className="mt-12" aria-labelledby="numbers-h">
        <h2 id="numbers-h" className="text-[22px] font-bold tracking-tight">
          Sayılar
        </h2>
        <div className="mt-4 grid items-start gap-4 md:grid-cols-2 lg:grid-cols-3">
          <section className="rounded-md border border-rule bg-surface p-4">
            <h3 className="mb-2 text-[15px] font-semibold text-muted">
              Olay türüne göre gelişme sayısı
            </h3>
            <table className="w-full border-collapse text-[15px]">
              <caption className="sr-only">
                Olay türüne göre son 90 günde ve önceki 12 ayda kayda değer
                açıklaması olan gelişme sayısı
              </caption>
              <thead>
                <tr className="text-[13px] text-muted">
                  <th
                    scope="col"
                    className="border-b border-rule py-2 text-left font-medium"
                  >
                    Tür
                  </th>
                  <th
                    scope="col"
                    className="border-b border-rule py-2 text-right font-medium"
                  >
                    Son 90 gün
                  </th>
                  <th
                    scope="col"
                    className="border-b border-rule py-2 text-right font-medium"
                  >
                    Önceki 12 ay
                  </th>
                </tr>
              </thead>
              <tbody>
                {o.families.map((f) => (
                  <tr key={f.key}>
                    <th
                      scope="row"
                      className="border-b border-rule py-2 text-left font-normal"
                    >
                      {f.label}
                    </th>
                    <td
                      className={`border-b border-rule py-2 text-right tabular-nums ${f.recent > f.before ? "font-bold text-risk" : ""}`}
                    >
                      {f.recent}
                      {f.recent > f.before && (
                        <span className="block text-xs font-normal">
                          önceki 12 ayın toplamını aştı
                        </span>
                      )}
                    </td>
                    <td className="border-b border-rule py-2 text-right text-muted tabular-nums">
                      {f.before}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2.5 text-sm text-muted">
              Sayılanlar: şirketin kendi açıklamaları ve başkalarının şirket
              hakkındaki açıklamaları. Onlarca hisseyi sıralayan duyurular ve
              rutin bildirimler (devre kesici, endeks, hak kullanımı) dışarıda.
            </p>
          </section>

          {unusual.length > 0 && (
            <section className="rounded-md border border-rule bg-surface p-4">
              <h3 className="mb-2 text-[15px] font-semibold text-muted">
                Olağan dışı aylar
              </h3>
              <ul className="grid gap-3">
                {unusual.map((u) => (
                  <li key={`${u.type}-${u.month}`}>
                    {unusualSentence(u)}
                    {u.meaning && (
                      <span className="mt-1 block text-sm text-muted">
                        {u.meaning}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
              <p className="mt-3 text-sm text-muted">{COMPARED_COMPANIES}</p>
            </section>
          )}

          {rep && (
            <section className="rounded-md border border-rule bg-surface p-4">
              <h3 className="mb-2 text-[15px] font-semibold text-muted">
                Son rapor, bir öncekiyle karşılaştırma
              </h3>
              <p>
                {shortDate(rep.published_at)} tarihli “{rep.subject}”,{" "}
                {rep.compared_to_label
                  ? `${rep.compared_to_label}${withEnding(rep.compared_to_label)}`
                  : "bir önceki raporla"}{" "}
                karşılaştırıldı. {newSentences(rep)}
                {rep.previous_new_share !== null &&
                  ` Bir önceki raporda oran ${percent(rep.previous_new_share)} idi.`}
              </p>
              {rep.highlights.length > 0 ? (
                <>
                  <p className="mt-3 text-sm text-muted">{HIGHLIGHTS_INTRO}</p>
                  <ul className="mt-1.5 grid gap-1.5">
                    {rep.highlights.slice(0, 2).map((h) => (
                      <li key={h}>
                        <blockquote className="border-l-[3px] border-brand pl-3 font-reading">
                          “{h}”
                        </blockquote>
                      </li>
                    ))}
                  </ul>
                </>
              ) : null}
              <Link
                href={`/${code}/raporlar`}
                className="mt-3 inline-block text-brand underline underline-offset-2"
              >
                Raporları karşılaştır
              </Link>
            </section>
          )}
        </div>
      </section>

      {coverage && (
        <p className="mt-8 max-w-[70ch] text-sm text-muted">{coverage}</p>
      )}
    </div>
  );
}
