import type { ReactNode } from "react";
import type { EventTag } from "@/lib/api";
import { filerLine, leadTag, quoteOf } from "@/lib/story";

/** Explanations already shown on the page: each is shown once, at its first row. */
export const seenMeanings = () => new Set<string>();

/** One filing in a list: title, event type, filer, a quote and what this kind of notice is. */
export function FilingText({
  title,
  lead,
  explain,
  filing,
  tags = [],
  chips,
  headline,
  titleIn = "top",
  quoted = true,
  plain = false,
  seen,
  showQuote = true,
  foldCut = false,
}: {
  title: string;
  lead: string | null;
  explain: string | null;
  filing: { filer_name: string; own_filing: boolean };
  tags?: EventTag[];
  chips?: ReactNode;
  /** Heads the row instead of the title, which then goes in a line below. */
  headline?: string | null;
  /** "top": the title heads the row; "meta": it follows the filer; "none": not shown. */
  titleIn?: "top" | "meta" | "none";
  /** false: the title is the page's wording, not the filer's */
  quoted?: boolean;
  /** Without quotes and labels, for the home page. */
  plain?: boolean;
  seen?: Set<string>;
  showQuote?: boolean;
  /** fold a quote that is cut mid-sentence */
  foldCut?: boolean;
}) {
  const quote = !showQuote ? null : quoteOf(lead, title);
  const meaning = explain ?? leadTag(tags)?.meaning ?? null;
  const showMeaning = meaning && !seen?.has(meaning);
  if (meaning) seen?.add(meaning);
  const top = headline
    ? headline
    : titleIn === "top"
      ? quoted
        ? `“${title}”`
        : title
      : null;
  const titleBelow = titleIn === "meta" || (headline && titleIn !== "none");
  if (plain)
    return (
      <span className="grid gap-1.5">
        {top && <span className="font-semibold">{top}</span>}
        {chips && (
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            {chips}
          </span>
        )}
        {headline && titleIn !== "none" && (
          <span>
            <q className="text-ink">{title}</q>
          </span>
        )}
        <span className="text-sm text-muted">{filerLine(filing)}</span>
        {showMeaning && (
          <span className="border-l-2 border-rule pl-2.5 text-sm text-muted">
            {meaning}
          </span>
        )}
      </span>
    );
  return (
    <span className="grid gap-1.5">
      {top && <span className="font-semibold">{top}</span>}
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted">
        {chips}
        <span>
          <span className="sr-only">Açıklamayı yapan: </span>
          <cite className="text-ink not-italic">{filerLine(filing)}</cite>
        </span>
      </span>
      {titleBelow && (
        <span className="text-sm">
          <span className="sr-only">Başlık: </span>
          <q className="text-ink">{title}</q>
        </span>
      )}
      {quote && foldCut && quote.cut && (
        <details>
          <summary className="cursor-pointer text-sm text-brand">
            Metni göster
          </summary>
          <span className="sr-only">Açıklamayı yapan: {filerLine(filing)}</span>
          <blockquote className="border-l-2 border-rule pl-2.5 font-reading text-[16px] leading-relaxed">
            “{quote.text}”<span className="text-muted"> […]</span>
          </blockquote>
        </details>
      )}
      {quote && !(foldCut && quote.cut) && (
        <blockquote className="border-l-2 border-rule pl-2.5 font-reading text-[16px] leading-relaxed">
          “{quote.text}”{quote.cut && <span className="text-muted"> […]</span>}
        </blockquote>
      )}
      {showMeaning && (
        <span className="border-l-2 border-rule pl-2.5 text-sm text-muted">
          <span className="sr-only">Ne demek: </span>
          {meaning}
        </span>
      )}
    </span>
  );
}
