import type { Metadata } from "next";
import { Suspense } from "react";
import { DisclosureView } from "@/components/company/DisclosureView";

export async function generateMetadata({
  params,
}: PageProps<"/[ticker]/aciklama/[id]">): Promise<Metadata> {
  return { title: `${(await params).ticker.toUpperCase()} açıklama` };
}

export default function DisclosurePage({
  params,
}: PageProps<"/[ticker]/aciklama/[id]">) {
  return (
    <Suspense
      fallback={<p className="mt-10 text-muted">Açıklama yükleniyor…</p>}
    >
      <DisclosureView params={params} />
    </Suspense>
  );
}
