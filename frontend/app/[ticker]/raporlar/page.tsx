import type { Metadata } from "next";
import { Suspense } from "react";
import { ReportsView } from "@/components/company/ReportsView";

export async function generateMetadata({
  params,
}: PageProps<"/[ticker]/raporlar">): Promise<Metadata> {
  return { title: `${(await params).ticker.toUpperCase()} raporlar` };
}

export default function ReportsPage({
  params,
  searchParams,
}: PageProps<"/[ticker]/raporlar">) {
  return (
    <Suspense
      fallback={<p className="mt-10 text-muted">Raporlar yükleniyor…</p>}
    >
      <ReportsView
        ticker={params.then((p) => p.ticker)}
        search={searchParams}
      />
    </Suspense>
  );
}
