import Link from "next/link";
import { FilingText, seenMeanings } from "@/components/ui/FilingText";
import { EventTagChip } from "@/components/ui/EventTagChip";
import { shortDate } from "@/lib/format";
import {
  displayName,
  sentenceHeadline,
  tidyTitle,
  storyDates,
  titleOfFiling,
  type Story,
} from "@/lib/story";

/** Notable filings, newest first; a development of several filings is one row. */
export function WhatHappened({
  code,
  stories,
}: {
  code: string;
  stories: Story[];
}) {
  if (stories.length === 0)
    return (
      <p className="rounded-md border border-rule bg-surface p-6 text-center text-muted">
        Bu dönemde kayda değer bir şey yok.
      </p>
    );
  const seen = seenMeanings();
  return (
    <ul className="divide-y divide-rule rounded-md border border-rule bg-surface px-4">
      {stories.map((s) => {
        const e = s.newest;
        const f = s.file;
        if (f && f.count > 1)
          return (
            <li
              key={f.file_id}
              className="grid gap-x-5 gap-y-1 py-3.5 sm:grid-cols-[9rem_minmax(0,1fr)]"
            >
              <span className="text-sm text-muted tabular-nums">
                {storyDates(s)}
                <span className="block font-semibold text-ink">
                  {f.count} açıklama
                </span>
              </span>
              <div>
                <p className="font-semibold">
                  “{f.title ? tidyTitle(f.title) : "Açıklama"}”
                </p>
                <p className="mt-0.5 text-sm text-muted">
                  <span className="sr-only">Açıklamayı yapan: </span>
                  {displayName(f.filer_name)}
                </p>
                <p className="mt-3 text-sm font-semibold text-muted">
                  Son adım, {shortDate(e.published_at)}
                </p>
                <Link
                  href={`/${code}/aciklama/${e.disclosure_id}`}
                  className="mt-1 block rounded hover:bg-brand-soft"
                >
                  <FilingText
                    title={titleOfFiling(e)}
                    lead={e.lead}
                    explain={e.explain}
                    filing={e}
                    tags={e.events}
                    headline={sentenceHeadline(e)}
                    chips={e.events.map((t) => (
                      <EventTagChip
                        key={t.type}
                        label={t.label}
                        severity={t.severity}
                      />
                    ))}
                    seen={seen}
                  />
                </Link>
                <Link
                  href={`/${code}/olaylar?dosya=${f.file_id}#dosya-${f.file_id}`}
                  className="mt-2 inline-block text-brand underline underline-offset-2"
                >
                  Tüm adımlar ({f.count})
                </Link>
              </div>
            </li>
          );
        return (
          <li key={e.disclosure_id}>
            <Link
              href={`/${code}/aciklama/${e.disclosure_id}`}
              className="grid gap-x-5 gap-y-1 py-3.5 hover:bg-brand-soft sm:grid-cols-[9rem_minmax(0,1fr)]"
            >
              <span className="text-sm text-muted tabular-nums">
                {storyDates(s)}
                {s.count > 1 && (
                  <span className="block font-semibold text-ink">
                    {s.count} kez yayımlandı
                  </span>
                )}
              </span>
              <FilingText
                title={titleOfFiling(e)}
                lead={e.lead}
                explain={e.explain}
                filing={e}
                tags={e.events}
                headline={sentenceHeadline(e)}
                chips={e.events.map((t) => (
                  <EventTagChip
                    key={t.type}
                    label={t.label}
                    severity={t.severity}
                  />
                ))}
                seen={seen}
              />
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
