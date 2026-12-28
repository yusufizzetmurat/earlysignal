import Link from "next/link";
import { AsOfLine } from "@/components/company/AsOfLine";
import { ApiError, api, type Trade, type Trader } from "@/lib/api";
import { ERROR_LOAD } from "@/lib/copy";
import { shortDate } from "@/lib/format";
import { displayName } from "@/lib/story";

const FEW = 10;

const nominal = (n: number) =>
  n.toLocaleString("tr-TR", { maximumFractionDigits: 0 });
const stake = (n: number) =>
  `%${n.toLocaleString("tr-TR", { maximumFractionDigits: 2 })}`;

/** The trade's own day, or the notice's when it names none. */
const dayOf = (t: Trade) =>
  shortDate(t.day ? `${t.day}T12:00:00+03:00` : t.published_at);

function said(t: Trade): string {
  const name = t.trader ? displayName(t.trader) : "İşlem yapan okunamadı";
  const parts = [];
  if (t.bought) parts.push(`${nominal(t.bought)} adet pay için alış`);
  if (t.sold) parts.push(`${nominal(t.sold)} adet pay için satış`);
  return parts.length
    ? `${name}, ${parts.join(", ")} bildirimi yaptı.`
    : `${name}, pay işlemi bildirimi yaptı. Bildirimde tutar yok.`;
}

function after(t: Trade): string | null {
  if (t.stake_before != null && t.stake_after != null)
    return `Pay oranı ${stake(t.stake_before)} → ${stake(t.stake_after)}.`;
  if (t.stake_after != null)
    return `İşlemden sonra pay oranı ${stake(t.stake_after)}.`;
  return null;
}

function Totals({ t }: { t: Trader }) {
  if (t.notices_with_figures === 0)
    return <span className="text-muted">Bildirimde tutar yok.</span>;
  return (
    <span>
      {t.bought > 0 && <span className="block">alış {nominal(t.bought)}</span>}
      {t.sold > 0 && <span className="block">satış {nominal(t.sold)}</span>}
      {t.notices_with_figures < t.notices && (
        <span className="block text-xs text-muted">
          {t.notices} bildirimin {t.notices_with_figures} tanesinde tutar var
        </span>
      )}
    </span>
  );
}

export async function TradesView({ ticker }: { ticker: Promise<string> }) {
  const code = (await ticker).toUpperCase();
  let data;
  try {
    data = await api.trades(code);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    return <p className="mt-10 text-muted">{ERROR_LOAD}</p>;
  }
  const few = data.items.length <= FEW;
  const institutions = data.traders.some((t) => t.kind === "institution");
  const noticeList = (
    <ul className="divide-y divide-rule rounded-md border border-rule bg-surface px-4">
      {data.items.map((t) => (
        <li key={t.disclosure_id}>
          <Link
            href={`/${code}/aciklama/${t.disclosure_id}`}
            className="grid gap-x-4 py-3 hover:bg-brand-soft sm:grid-cols-[6.5rem_minmax(0,1fr)]"
          >
            <span className="text-sm text-muted">{dayOf(t)}</span>
            <span>
              <span className="block">{said(t)}</span>
              {after(t) && (
                <span className="block text-sm text-muted">{after(t)}</span>
              )}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );

  return (
    <>
      <AsOfLine ticker={code} />
      <div className="mt-6 grid max-w-[70ch] gap-3">
        <h2 id="trades-h" className="text-[22px] font-bold tracking-tight">
          Pay işlemleri
        </h2>
        <p className="text-muted">{data.meaning}</p>
        {data.items.length === 0 ? (
          <p className="rounded-md border border-rule bg-surface p-6 text-center text-muted">
            Son 12 ayda pay işlemi bildirimi yok.
          </p>
        ) : (
          <>
            <p>
              {`Son 12 ayda ${data.traders.length} kişi ya da kurumdan ${data.items.length} pay işlemi bildirimi var.`}
            </p>
            {institutions && (
              <p className="text-sm text-muted">
                Fon ve aracı kurum işlemleri çoğunlukla müşteri ya da fon
                hesabınadır.
              </p>
            )}
          </>
        )}
      </div>

      {data.items.length > 0 && few && <div className="mt-4">{noticeList}</div>}

      {data.items.length > FEW && (
        <section className="mt-6" aria-labelledby="traders-h">
          <h3 id="traders-h" className="mb-2 text-[17px] font-bold">
            Kim bildirdi
          </h3>
          <div
            className="overflow-x-auto"
            tabIndex={0}
            role="region"
            aria-label="Pay işlemi bildirenler"
          >
            <table className="w-full min-w-[36rem] border-collapse text-left">
              <thead>
                <tr className="text-[13px] text-muted">
                  {[
                    "İşlem yapan",
                    "Bildirim",
                    "Tutarlar, adet pay",
                    "Son pay oranı",
                    "Son işlem",
                  ].map((h) => (
                    <th
                      key={h}
                      scope="col"
                      className="border-b border-rule py-2 font-medium"
                    >
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.traders.map((t) => (
                  <tr key={t.trader}>
                    <th
                      scope="row"
                      className="border-b border-rule py-2 pr-3 font-semibold"
                    >
                      {displayName(t.trader)}
                    </th>
                    <td className="border-b border-rule py-2">{t.notices}</td>
                    <td className="border-b border-rule py-2">
                      <Totals t={t} />
                    </td>
                    <td className="border-b border-rule py-2">
                      {t.last_stake != null ? stake(t.last_stake) : "—"}
                    </td>
                    <td className="border-b border-rule py-2 text-muted">
                      {shortDate(`${t.last_day}T12:00:00+03:00`)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <details className="mt-6">
            <summary className="cursor-pointer font-semibold text-brand">
              {`Bildirimleri gör, ${data.items.length}`}
            </summary>
            <div className="mt-3">{noticeList}</div>
          </details>
        </section>
      )}
    </>
  );
}
