import type { Season } from "@/lib/api";
import {
  SEASON_DAY_TABLE,
  dailyBars,
  dayText,
  drawWindow,
  laterLine,
  shortDay,
} from "@/lib/season";

const H = 96;

/** Reports per calendar day. The table below the bars holds the same numbers. */
export function DayBars({
  byDay,
  busiest,
  periodEnd,
  year,
}: {
  byDay: Season["by_day"];
  busiest: Season["busiest"];
  periodEnd: string;
  year: number;
}) {
  const { drawn, later } = drawWindow(byDay, periodEnd);
  const bars = dailyBars(drawn);
  if (bars.length === 0 && !later) return null;
  const max = Math.max(1, ...bars.map((b) => b.companies));
  const first = bars[0]?.day;
  const last = bars[bars.length - 1]?.day;
  return (
    <figure className="mt-4 max-w-full overflow-hidden">
      {bars.length > 0 && (
        <>
          <div
            className="flex h-24 items-end"
            role="img"
            aria-label={`${dayText(first, year)} ile ${dayText(last, year)} arasında günlük rapor sayısı. En çok ${busiest ? `${dayText(busiest.day, year)}, ${busiest.companies} şirket` : "yok"}.`}
          >
            {bars.map((b) => (
              <span
                key={b.day}
                className="flex min-w-0 flex-1 items-end px-[0.25px]"
                style={{ height: H }}
              >
                <span
                  className={`w-full rounded-t-[1px] ${busiest?.day === b.day ? "bg-brand" : "bg-shade-2"}`}
                  style={{
                    height: b.companies
                      ? `${Math.max(2, (b.companies / max) * H)}px`
                      : "0px",
                  }}
                />
              </span>
            ))}
          </div>
          <figcaption className="mt-1.5 flex justify-between text-xs text-muted">
            <span>{shortDay(first)}</span>
            <span>{shortDay(last)}</span>
          </figcaption>
        </>
      )}
      {later && (
        <p id="season-later" className="mt-2 text-sm text-muted">
          {laterLine(later.companies, later.last)}
        </p>
      )}
      <details className="mt-3 text-sm">
        <summary className="inline-block cursor-pointer rounded text-brand underline underline-offset-2">
          {SEASON_DAY_TABLE}
        </summary>
        <table className="mt-2 w-full max-w-sm border-collapse tabular-nums">
          <thead>
            <tr className="border-b border-rule text-left text-muted">
              <th scope="col" className="py-1 pr-4 font-normal">
                Gün
              </th>
              <th scope="col" className="py-1 text-right font-normal">
                Şirket
              </th>
            </tr>
          </thead>
          <tbody>
            {byDay.map((d) => (
              <tr key={d.day} className="border-b border-rule last:border-b-0">
                <td className="py-1 pr-4">{dayText(d.day, year)}</td>
                <td className="py-1 text-right">{d.companies}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
