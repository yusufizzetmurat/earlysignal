import Link from "next/link";
import { ApiError, api } from "@/lib/api";
import { SEASON_LINK, companyReportLine, yearOfDay } from "@/lib/season";

/** The company's latest report period; nothing when it has none. */
export async function ReportPeriodLine({ ticker }: { ticker: string }) {
  let found;
  try {
    found = await api.companyReportPeriods(ticker);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    console.error("report periods failed", error);
    return null;
  }
  const latest = found.items[0];
  if (!latest) return null;
  const sentences = companyReportLine(latest, yearOfDay(found.as_of));
  return (
    <p id="report-period" className="mt-2 max-w-[68ch] text-sm text-muted">
      {sentences.join(" ")}{" "}
      <Link
        href="/rapor-sezonu"
        className="text-brand underline underline-offset-2"
      >
        {SEASON_LINK}
      </Link>
    </p>
  );
}
