import type { Metadata } from "next";
import { Suspense } from "react";
import { TradesView } from "@/components/company/TradesView";

export async function generateMetadata({
  params,
}: PageProps<"/[ticker]/islemler">): Promise<Metadata> {
  return { title: `${(await params).ticker.toUpperCase()} pay işlemleri` };
}

export default function TradesPage({
  params,
}: PageProps<"/[ticker]/islemler">) {
  return (
    <Suspense
      fallback={<p className="mt-10 text-muted">Pay işlemleri yükleniyor…</p>}
    >
      <TradesView ticker={params.then((p) => p.ticker)} />
    </Suspense>
  );
}
