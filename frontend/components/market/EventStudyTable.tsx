import { api, onApiError } from "@/lib/api";
import { monthName } from "@/lib/months";

const pct = (v: number) =>
  `${v >= 0 ? "+" : "−"}%${Math.abs(v * 100).toLocaleString("tr-TR", { maximumFractionDigits: 1 })}`;

const FEW = 30; // fewer events than this are marked as few

/** Returns against the BIST 100 in the five trading days after events of each kind. */
export async function EventStudyTable() {
  const rows = await api
    .eventStudy()
    .then((all) => all.filter((r) => r.window === "week"))
    .catch(onApiError(null));
  if (!rows || rows.length === 0)
    return (
      <p className="mt-3 text-muted">
        Bu tablo için henüz yeterli fiyat verisi yok.
      </p>
    );
  return (
    <div
      className="mt-4 overflow-x-auto"
      tabIndex={0}
      role="region"
      aria-label="Olaylardan sonraki fiyat hareketleri tablosu"
    >
      <table className="w-full min-w-[40rem] border-collapse text-left text-[15px]">
        <caption className="pb-2 text-left text-sm text-muted">
          Olay gününden sonraki 5 işlem günü, hissenin getirisi eksi BIST 100
          getirisi
        </caption>
        <thead>
          <tr className="text-[13px] text-muted">
            <th scope="col" className="border-b border-rule py-2 font-medium">
              Olay türü
            </th>
            <th scope="col" className="border-b border-rule py-2 font-medium">
              Olay / şirket
            </th>
            <th scope="col" className="border-b border-rule py-2 font-medium">
              Ortanca
            </th>
            <th scope="col" className="border-b border-rule py-2 font-medium">
              Olayların yarısı arasında
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.type}>
              <th
                scope="row"
                className="border-b border-rule py-2 pr-3 font-normal"
              >
                {r.label}
                <span className="block text-xs text-muted">
                  En sık ay {monthName(r.top_month)} (
                  {Math.round(r.month_share * r.events)} olay), en sık şirket{" "}
                  {r.top_company} ({Math.round(r.top_share * r.events)} olay)
                  {r.events < FEW && "; az olay"}
                </span>
              </th>
              <td className="border-b border-rule py-2">
                {r.events} / {r.companies}
              </td>
              <td className="border-b border-rule py-2">{pct(r.median)}</td>
              <td className="border-b border-rule py-2 text-muted">
                {pct(r.lower)} ile {pct(r.upper)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
