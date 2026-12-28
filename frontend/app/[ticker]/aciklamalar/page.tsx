import type { Metadata } from "next";
import { Suspense } from "react";
import { DisclosuresView } from "@/components/company/DisclosuresView";

export async function generateMetadata({
  params,
}: PageProps<"/[ticker]/aciklamalar">): Promise<Metadata> {
  return { title: `${(await params).ticker.toUpperCase()} açıklamalar` };
}

export default function DisclosuresPage({
  params,
  searchParams,
}: PageProps<"/[ticker]/aciklamalar">) {
  return (
    <Suspense
      fallback={<p className="mt-10 text-muted">Açıklamalar yükleniyor…</p>}
    >
      <DisclosuresView
        ticker={params.then((p) => p.ticker)}
        search={searchParams}
      />
    </Suspense>
  );
}
