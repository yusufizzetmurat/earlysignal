import type { Metadata } from "next";
import { Suspense } from "react";
import { SummaryView } from "@/components/company/SummaryView";

export async function generateMetadata({
  params,
}: PageProps<"/[ticker]">): Promise<Metadata> {
  return { title: (await params).ticker.toUpperCase() };
}

export default function CompanySummaryPage({ params }: PageProps<"/[ticker]">) {
  return (
    <Suspense fallback={<p className="mt-10 text-muted">Özet hazırlanıyor…</p>}>
      <SummaryView ticker={params.then((p) => p.ticker)} />
    </Suspense>
  );
}
