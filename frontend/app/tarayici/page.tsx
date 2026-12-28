import type { Metadata } from "next";
import { Suspense } from "react";
import { ScreenerIndexView } from "@/components/screener/ScreenerIndex";

export const metadata: Metadata = { title: "Tarayıcı" };

export default function ScreenerPage({ searchParams }: PageProps<"/tarayici">) {
  return (
    <Suspense
      fallback={<p className="mt-10 text-muted">Sorular yükleniyor…</p>}
    >
      <ScreenerIndexView search={searchParams} />
    </Suspense>
  );
}
