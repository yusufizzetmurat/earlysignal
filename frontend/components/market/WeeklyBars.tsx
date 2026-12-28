import type { MarketWeekly } from "@/lib/api";

const dayMonth = new Intl.DateTimeFormat("tr-TR", {
  day: "numeric",
  month: "short",
  timeZone: "Europe/Istanbul",
});

/** Developments per week, with the median of the earlier weeks as a dashed line. */
export function WeeklyBars({ weekly }: { weekly: MarketWeekly }) {
  const baseline = weekly.files_baseline;
  const max = Math.max(1, baseline, ...weekly.weeks.map((w) => w.files));
  const H = 96;
  const last = weekly.weeks.length - 1;
  return (
    <figure>
      <div
        className="relative flex h-24 items-end gap-1"
        role="img"
        aria-label={`Son ${weekly.weeks.length} haftada 7 günlük kayda değer gelişme sayısı; son 7 gün ${weekly.weeks[last].files}, tipik ${Math.round(baseline)}`}
      >
        <span
          aria-hidden
          className="pointer-events-none absolute right-0 left-0 border-t border-dashed border-muted"
          style={{ bottom: `${(baseline / max) * H}px` }}
        />
        {weekly.weeks.map((w, i) => (
          <span
            key={w.start}
            className="group relative flex flex-1 flex-col items-center justify-end"
            style={{ height: H }}
          >
            <span
              className={`w-full rounded-t ${i === last ? "bg-brand" : "bg-shade-2"}`}
              style={{
                height: `${Math.max(2, (w.files / max) * H)}px`,
              }}
              title={`${dayMonth.format(new Date(w.start))} haftası: ${w.files} gelişme (${w.links} açıklama)`}
            />
          </span>
        ))}
      </div>
      <figcaption className="mt-1.5 flex justify-between text-xs text-muted">
        <span>{dayMonth.format(new Date(weekly.weeks[0].start))}</span>
        <span>Kesikli çizgi: tipik hafta, {Math.round(baseline)}</span>
        <span>Son dönem</span>
      </figcaption>
    </figure>
  );
}
