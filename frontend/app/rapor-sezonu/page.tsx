import type { Metadata } from "next";
import { Suspense } from "react";
import { SeasonView } from "@/components/season/SeasonView";

export const metadata: Metadata = { title: "Rapor sezonu" };

export default function SeasonPage() {
  return (
    <Suspense fallback={<p className="mt-10 text-muted">Sezon yükleniyor…</p>}>
      <SeasonView period={null} />
    </Suspense>
  );
}
