import Link from "next/link";
import type { Prices } from "@/lib/api";
import { formatDate } from "@/lib/format";

const W = 640;
const H = 180;
const PAD = { top: 12, right: 64, bottom: 22, left: 8 };

const pct = (v: number) =>
  `${v >= 0 ? "+" : "−"}%${Math.abs(v).toLocaleString("tr-TR", { maximumFractionDigits: 1 })}`;

type Mark = Prices["markers"][number] & { i: number };
type Band = {
  first: Mark;
  last: Mark;
  labels: string[];
  days: number;
  disclosures: number;
};
const WEEK = 7 * 86_400_000;

/** Event days within a week that share a kind of event become one numbered period. */
export function bands(marks: Mark[]): Band[] {
  const out: Band[] = [];
  for (const m of marks) {
    const b = out.at(-1);
    const gap = b ? Date.parse(m.day) - Date.parse(b.last.day) : Infinity;
    if (b && gap <= WEEK && m.labels.some((l) => b.labels.includes(l))) {
      b.last = m;
      b.days += 1;
      b.disclosures += m.disclosure_ids.length;
      for (const l of m.labels) if (!b.labels.includes(l)) b.labels.push(l);
    } else {
      out.push({
        first: m,
        last: m,
        labels: [...m.labels],
        days: 1,
        disclosures: m.disclosure_ids.length,
      });
    }
  }
  return out;
}

const bandDates = (b: Band) =>
  b.first.day === b.last.day
    ? formatDate(`${b.first.day}T12:00:00+03:00`)
    : `${formatDate(`${b.first.day}T12:00:00+03:00`)} – ${formatDate(`${b.last.day}T12:00:00+03:00`)}`;

/** The share and the BIST 100, both set to 100 on the first day, with high-severity event days. */
export function PriceChart({ prices }: { prices: Prices }) {
  const pts = prices.points.filter((p) => p.index != null);
  if (pts.length < 20)
    return (
      <p className="rounded-md border border-rule bg-surface p-4 text-sm text-muted">
        Bu pay için fiyat verisi yok.
      </p>
    );
  const s0 = pts[0].close;
  const i0 = pts[0].index as number;
  const share = pts.map((p) => (p.close / s0) * 100);
  const index = pts.map((p) => ((p.index as number) / i0) * 100);
  const lo = Math.min(...share, ...index);
  const hi = Math.max(...share, ...index);
  const x = (i: number) =>
    PAD.left + (i / (pts.length - 1)) * (W - PAD.left - PAD.right);
  const y = (v: number) =>
    PAD.top + (1 - (v - lo) / (hi - lo || 1)) * (H - PAD.top - PAD.bottom);
  const line = (vals: number[]) =>
    vals
      .map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`)
      .join("");
  const at = new Map(pts.map((p, i) => [p.day, i]));
  const marks = prices.markers
    .map((m) => ({ ...m, i: at.get(m.day) }))
    .filter((m): m is typeof m & { i: number } => m.i !== undefined);
  const spans = bands(marks);
  // keep the end labels at least a line apart
  let shareY = y(share.at(-1)!) + 4;
  let indexY = y(index.at(-1)!) + 4;
  if (Math.abs(shareY - indexY) < 18) {
    const mid = (shareY + indexY) / 2;
    const up = share.at(-1)! >= index.at(-1)!;
    shareY = mid + (up ? -9 : 9);
    indexY = mid + (up ? 9 : -9);
  }
  const shareChange = share.at(-1)! - 100;
  const indexChange = index.at(-1)! - 100;
  const first = formatDate(`${pts[0].day}T12:00:00+03:00`);
  const last = formatDate(`${pts.at(-1)!.day}T12:00:00+03:00`);
  const summary = `Son 12 ayda ${prices.ticker} ${pct(shareChange)}, BIST 100 ${pct(indexChange)} değişti. İlk gün 100 kabul edildi.`;

  return (
    <figure className="rounded-md border border-rule bg-surface p-4">
      <figcaption
        id={`${prices.ticker}-price-summary`}
        className="mb-2 text-[15px] font-semibold"
      >
        {summary}
      </figcaption>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="h-auto w-full"
        role="img"
        aria-label={`${prices.ticker} ve BIST 100 fiyat grafiği; ${spans.length} olay dönemi numaralandı`}
        aria-describedby={`${prices.ticker}-price-summary`}
      >
        <line
          x1={PAD.left}
          x2={W - PAD.right}
          y1={y(100)}
          y2={y(100)}
          className="stroke-rule"
          strokeWidth={1}
        />
        <path
          d={line(index)}
          fill="none"
          className="stroke-muted"
          strokeWidth={2}
          strokeDasharray="4 3"
        />
        <path
          d={line(share)}
          fill="none"
          className="stroke-brand"
          strokeWidth={2}
        />
        {marks.map((m) => (
          <circle
            key={m.day}
            cx={x(m.i)}
            cy={y(share[m.i])}
            r={4.5}
            className="fill-risk stroke-surface"
            strokeWidth={2}
          >
            <title>{`${formatDate(`${m.day}T12:00:00+03:00`)}: ${m.labels.join(", ")}`}</title>
          </circle>
        ))}
        {spans.map((b, n) => (
          <text
            key={b.first.day}
            x={x(b.first.i)}
            y={Math.max(10, y(share[b.first.i]) - 9)}
            textAnchor="middle"
            aria-hidden
            className="fill-ink text-[11px] font-bold"
          >
            {n + 1}
          </text>
        ))}
        <text
          x={W - PAD.right + 6}
          y={shareY}
          className="fill-ink text-[12px] font-semibold"
        >
          {prices.ticker}
        </text>
        <text
          x={W - PAD.right + 6}
          y={indexY}
          className="fill-muted text-[12px]"
        >
          BIST 100
        </text>
        <text x={PAD.left} y={H - 4} className="fill-muted text-[11px]">
          {first}
        </text>
        <text
          x={W - PAD.right}
          y={H - 4}
          textAnchor="end"
          className="fill-muted text-[11px]"
        >
          {last}
        </text>
      </svg>
      {spans.length > 0 && (
        <>
          <p className="mt-3 text-sm text-muted">
            Kırmızı noktalar yüksek önemli açıklamaların çıktığı günler.
            Numaralar aşağıdaki listeyle eşleşir.
          </p>
          <ol className="mt-1.5 grid gap-1.5 text-sm">
            {spans.map((b, n) => (
              <li key={b.first.day} className="grid grid-cols-[1.5rem_1fr]">
                <span className="font-bold tabular-nums">{n + 1}</span>
                <span>
                  <Link
                    href={`/${prices.ticker}/aciklama/${b.first.disclosure_ids[0]}`}
                    className="text-brand underline underline-offset-2"
                  >
                    {bandDates(b)}
                  </Link>
                  : {b.labels.join(", ")}
                  {b.disclosures > 1 && `, ${b.disclosures} açıklama`}
                </span>
              </li>
            ))}
          </ol>
        </>
      )}
      <p className="mt-2 text-xs text-muted">
        {marks.length > 0 && (
          <>
            <Link
              href={`/${prices.ticker}/olaylar?onem=yuksek`}
              className="text-brand underline underline-offset-2"
            >
              Olayları gör
            </Link>
            {". "}
          </>
        )}
        {prices.source}. Geçmiş fiyat hareketi bir beklenti değildir.
      </p>
    </figure>
  );
}
