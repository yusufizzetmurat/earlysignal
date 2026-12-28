import Link from "next/link";
import { EventTagChip } from "@/components/ui/EventTagChip";
import {
  CHANGE_NOTE,
  HIGHLIGHTS_INTRO,
  NO_READABLE_TEXT,
  NO_TEXT_YET,
} from "@/lib/copy";
import { ApiError, api } from "@/lib/api";
import { MIN_COMPARABLE_SENTENCES } from "@/lib/changes";
import { AsOfLine } from "@/components/company/AsOfLine";
import {
  dateRange,
  filerLine,
  isGenericTitle,
  leadTag,
  newSentences,
  stepPlace,
  tidyTitle,
} from "@/lib/story";
import { shortDate } from "@/lib/format";
import { titleOf } from "@/lib/labels";

// notices up to SHORT sentences are shown in full, longer ones after PREVIEW sentences are folded,
// and anything over REPORT sentences is folded whole
const SHORT = 12;
const PREVIEW = 4;
const REPORT = 100;

export async function DisclosureView({
  params,
}: {
  params: Promise<{ ticker: string; id: string }>;
}) {
  const { ticker, id } = await params;
  const code = ticker.toUpperCase();
  let d;
  try {
    d = await api.disclosureFor(code, id);
  } catch (error) {
    if (
      error instanceof ApiError &&
      (error.status === 404 || error.status === 422)
    )
      return (
        <div className="mt-6 max-w-xl">
          <h2 className="text-[22px] font-bold tracking-tight">
            Bu açıklama bulunamadı
          </h2>
          <p className="mt-2 text-muted">
            Bağlantı eksik olabilir ya da açıklama henüz görünür değil.{" "}
            <Link
              href={`/${code}/aciklamalar`}
              className="text-brand underline underline-offset-2"
            >
              {code} açıklamalarına dön
            </Link>
          </p>
        </div>
      );
    throw error;
  }
  const title = titleOf(d);
  const change = d.changes.find(
    (c) =>
      c.comparison === "previous" &&
      c.prose_sentences >= MIN_COMPARABLE_SENTENCES,
  );
  const yearAgo = d.changes.find(
    (c) =>
      c.comparison === "year_ago" &&
      c.prose_sentences >= MIN_COMPARABLE_SENTENCES,
  );
  const meaning = d.explain ?? leadTag(d.events)?.meaning ?? null;
  const file = d.file && d.file.steps.length > 1 ? d.file : null;
  const at = file ? file.position - 1 : 0;
  const stepLink = (
    lead: string,
    step: { disclosure_id: string; title: string | null } | undefined,
  ) =>
    step && (
      <p className="text-[15px]">
        {lead}{" "}
        <Link
          href={`/${code}/aciklama/${step.disclosure_id}`}
          className="text-brand underline underline-offset-2"
        >
          {step.title ? `“${tidyTitle(step.title)}”` : "Başlıksız açıklama"}
        </Link>
      </p>
    );
  const kap = (
    <a
      href={d.source_url}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-block rounded-md border border-brand px-4 py-2 font-semibold text-brand hover:bg-brand-soft"
    >
      KAP&apos;ta oku
    </a>
  );
  const text = (list: typeof d.sentences) =>
    list.map((s) => <span key={s.index}>{s.text} </span>);
  const n = d.sentences.length;
  const report = n > REPORT;

  return (
    <>
      <AsOfLine ticker={code} />
      <p className="mt-6 text-sm">
        <Link
          href={`/${code}/aciklamalar`}
          className="text-brand underline underline-offset-2"
        >
          ← {code} açıklamaları
        </Link>
      </p>
      <article className="mt-4 max-w-[68ch]">
        <div className="flex flex-wrap items-center gap-1.5">
          {d.events
            .filter((t) => t.severity !== "recurring")
            .map((t) => (
              <EventTagChip
                key={t.type}
                label={t.label}
                severity={t.severity}
              />
            ))}
        </div>
        <h2 className="mt-3 max-w-[30ch] text-[clamp(24px,3vw,32px)] leading-tight font-bold tracking-tight">
          {title}
        </h2>
        {d.subject &&
          d.subject !== title &&
          !isGenericTitle(d.subject, d.events) && (
            <p className="mt-1.5 text-muted">{d.subject}</p>
          )}
        <p className="mt-2 text-sm text-muted">
          <span className="sr-only">Açıklamayı yapan: </span>
          <cite className="text-ink not-italic">{filerLine(d)}</cite>
          <span aria-hidden> · </span>
          <span className="sr-only">Tarih: </span>
          {shortDate(d.published_at)}
          <span aria-hidden> · </span>
          KAP {d.kap_disclosure_index}
        </p>
        <div className="mt-3">{kap}</div>
        {d.lead && n === 0 && !d.lead.startsWith(title) && (
          <blockquote className="mt-4 max-w-[62ch] border-l-2 border-rule pl-2.5 font-reading text-[19px] leading-relaxed">
            “{d.lead}”
          </blockquote>
        )}
        {meaning && (
          <p className="mt-4 max-w-[62ch] border-l-2 border-rule pl-2.5 text-sm text-muted">
            <span className="sr-only">Ne demek: </span>
            {meaning}
          </p>
        )}

        {file && (
          <section
            className="mt-6 grid gap-1.5 rounded-md border border-rule bg-surface p-4"
            aria-labelledby="step-h"
          >
            <h2 id="step-h" className="sr-only">
              Gelişmedeki yeri
            </h2>
            <p>
              {`${stepPlace(file.position, file.steps.length)}, ${dateRange(file.first_at, file.latest_at)}.`}
            </p>
            <p className="text-sm">
              <Link
                href={`/${code}/olaylar?dosya=${file.file_id}#dosya-${file.file_id}`}
                className="font-semibold text-brand underline underline-offset-2"
              >
                {file.title
                  ? `“${tidyTitle(file.title)}”`
                  : "Başlıksız açıklama"}
              </Link>
            </p>
            {stepLink("Önceki adım:", file.steps[at - 1])}
            {stepLink("Sonraki adım:", file.steps[at + 1])}
            <details className="mt-1">
              <summary className="cursor-pointer text-sm text-brand">
                Gelişmenin adımları
              </summary>
              <ol className="mt-2 grid gap-1 text-[15px]">
                {file.steps.map((st, i) => (
                  <li
                    key={st.disclosure_id}
                    className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3"
                    aria-current={i === at ? "step" : undefined}
                  >
                    <span className="text-muted">
                      {`${i + 1}. ${shortDate(st.published_at)}`}
                    </span>
                    {i === at ? (
                      <span className="font-semibold">
                        {st.title ? tidyTitle(st.title) : "Başlıksız açıklama"}
                      </span>
                    ) : (
                      <Link
                        href={`/${code}/aciklama/${st.disclosure_id}`}
                        className="text-brand underline underline-offset-2"
                      >
                        {st.title ? tidyTitle(st.title) : "Başlıksız açıklama"}
                      </Link>
                    )}
                  </li>
                ))}
              </ol>
            </details>
          </section>
        )}

        {change && (
          <section
            className="mt-6 grid gap-1.5 rounded-md border border-rule bg-surface p-4"
            aria-labelledby="change-h"
          >
            <h2 id="change-h" className="sr-only">
              Önceki raporla karşılaştırma
            </h2>
            <p>
              {"Karşılaştırıldığı rapor: "}
              <Link
                href={`/${code}/aciklama/${change.compared_to_id}`}
                className="text-brand underline underline-offset-2"
              >
                {change.compared_to_label ?? "önceki açıklama"}
              </Link>
              <span className="text-muted">
                {`, ${shortDate(change.compared_to_published_at)}.`}
              </span>
            </p>
            <p>{newSentences(change)}</p>
            {change.removed_count > 0 && (
              <p>
                {`Öncekinde olup bunda olmayan ${change.removed_count} cümle var.`}
              </p>
            )}
            {yearAgo && (
              <p className="text-muted">
                {`Bir yıl önceki rapora göre: ${newSentences(yearAgo)}`}
              </p>
            )}
            <p className="text-sm text-muted">
              Yalnız rakamı değişen cümle yeni sayılmaz.
            </p>
            {change.highlights.length > 0 && (
              <>
                <p className="mt-2 text-sm text-muted">{HIGHLIGHTS_INTRO}</p>
                <ul className="grid gap-1.5">
                  {change.highlights.map((h) => (
                    <li key={h}>
                      <blockquote className="border-l-[3px] border-brand pl-3 font-reading">
                        “{h}”
                      </blockquote>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        )}

        {!change && d.change_note && (
          <p className="mt-6 max-w-[62ch] rounded-md border border-rule bg-surface p-4 text-muted">
            {CHANGE_NOTE[d.change_note]}
          </p>
        )}

        {n > 0 ? (
          <section className="mt-8" aria-labelledby="text-h">
            <h2
              id="text-h"
              className="mb-3 text-[22px] font-bold tracking-tight"
            >
              Açıklamanın metni
            </h2>
            <p className="sr-only">
              Açıklamayı yapan: <cite>{filerLine(d)}</cite>
            </p>
            {n <= SHORT ? (
              <div className="font-reading text-lg leading-[1.7]">
                {text(d.sentences)}
              </div>
            ) : report ? (
              <details>
                <summary className="cursor-pointer text-base text-brand">
                  {`Metni göster, ${n} cümle`}
                </summary>
                <div className="mt-3 font-reading text-lg leading-[1.7]">
                  {text(d.sentences)}
                </div>
              </details>
            ) : (
              <div className="font-reading text-lg leading-[1.7]">
                {text(d.sentences.slice(0, PREVIEW))}
                <details className="mt-3">
                  <summary className="cursor-pointer font-sans text-base text-brand">
                    {`Devamını göster, ${n - PREVIEW} cümle`}
                  </summary>
                  <div className="mt-3">{text(d.sentences.slice(PREVIEW))}</div>
                </details>
              </div>
            )}
            <div className="mt-5">{kap}</div>
          </section>
        ) : (
          <>
            <p className="mt-8 rounded-md border border-rule bg-surface p-6 text-muted">
              {d.has_text ? NO_READABLE_TEXT : NO_TEXT_YET}
            </p>
            <div className="mt-5">{kap}</div>
          </>
        )}
      </article>
    </>
  );
}
