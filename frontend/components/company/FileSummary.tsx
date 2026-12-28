import { EventTagChip } from "@/components/ui/EventTagChip";
import type { EventFile } from "@/lib/api";
import { dateRange, displayName, tidyTitle } from "@/lib/story";

/** One development: title, filer, kind, severity, dates and the last step. */
export function FileSummary({
  f,
  last,
  meaning,
}: {
  f: EventFile;
  last?: { date: string; text: string } | null;
  meaning?: string | null;
}) {
  return (
    <span className="block">
      <span className="flex flex-wrap items-center gap-1.5">
        <EventTagChip label={f.family_label} severity={f.severity} />
        <span className="text-sm text-muted tabular-nums">
          {f.count} açıklama
        </span>
      </span>
      <span className="mt-1 block font-semibold">
        {f.title ? tidyTitle(f.title) : "Başlıksız açıklama"}
      </span>
      <span className="block text-sm text-muted">
        <span className="sr-only">Açıklamayı yapan: </span>
        {displayName(f.filer_name)}
        <span aria-hidden> · </span>
        <span className="sr-only">Tarih: </span>
        <span className="tabular-nums">
          {dateRange(f.first_at, f.latest_at)}
        </span>
      </span>
      {last && (
        <span className="mt-1.5 block text-sm">
          {`Son adım, ${last.date}: ${last.text}`}
        </span>
      )}
      {meaning && (
        <span className="mt-1.5 block border-l-2 border-rule pl-2.5 text-sm text-muted">
          <span className="sr-only">Ne demek: </span>
          {meaning}
        </span>
      )}
    </span>
  );
}
