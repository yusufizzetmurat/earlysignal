import type { Metadata } from "next";
import { Suspense } from "react";
import { EventsView } from "@/components/company/EventsView";

export async function generateMetadata({
  params,
}: PageProps<"/[ticker]/olaylar">): Promise<Metadata> {
  return { title: `${(await params).ticker.toUpperCase()} olaylar` };
}

export default function EventsPage({
  params,
  searchParams,
}: PageProps<"/[ticker]/olaylar">) {
  return (
    <Suspense
      fallback={<p className="mt-10 text-muted">Olaylar yükleniyor…</p>}
    >
      <EventsView ticker={params.then((p) => p.ticker)} search={searchParams} />
    </Suspense>
  );
}
