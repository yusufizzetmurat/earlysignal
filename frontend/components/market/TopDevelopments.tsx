import Link from "next/link";
import { EventTagChip } from "@/components/ui/EventTagChip";
import { FilingText, seenMeanings } from "@/components/ui/FilingText";
import {
  dayLabel,
  developmentLine,
  sentenceHeadline,
  titleOfFiling,
  type TopStory,
} from "@/lib/story";

/** One row per company: its newest high-severity development. */
export function TopDevelopments({
  stories,
  year,
}: {
  stories: TopStory[];
  year: string;
}) {
  const seen = seenMeanings();
  return (
    <ol className="divide-y divide-rule rounded-md border border-rule bg-surface px-4">
      {stories.map((s) => {
        const e = s.item;
        const sentence = sentenceHeadline(e);
        const line = developmentLine(s, year);
        const code = s.company.ticker;
        return (
          <li
            key={s.key}
            className="grid gap-x-5 gap-y-1.5 py-3.5 sm:grid-cols-[9rem_minmax(0,1fr)]"
          >
            <Link href={`/${code}`} className="self-start hover:underline">
              <span className="block font-bold">{code}</span>
              <span className="block text-sm leading-snug text-muted">
                {s.company.name}
              </span>
              <span className="mt-1 block text-sm text-muted tabular-nums">
                {dayLabel(e.published_at, year)}
              </span>
            </Link>
            <div>
              <Link
                href={`/${code}/aciklama/${e.disclosure_id}`}
                className="block rounded hover:bg-brand-soft"
              >
                <FilingText
                  title={titleOfFiling(e)}
                  lead={null}
                  explain={e.explain}
                  filing={e}
                  tags={e.events}
                  headline={sentence}
                  plain
                  titleIn={sentence ? "meta" : "top"}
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
              {line && (
                <p className="mt-1.5 text-sm text-muted">
                  {line}
                  {" · "}
                  <Link
                    href={`/${code}/olaylar?dosya=${s.fileId}#dosya-${s.fileId}`}
                    className="text-brand underline underline-offset-2"
                  >
                    Adımları aç
                  </Link>
                </p>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
