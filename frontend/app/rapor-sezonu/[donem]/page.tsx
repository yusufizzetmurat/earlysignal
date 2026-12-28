import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { SeasonView } from "@/components/season/SeasonView";

export const metadata: Metadata = { title: "Rapor sezonu" };

const DAY = /^\d{4}-\d{2}-\d{2}$/;

export default function SeasonPeriodPage({
  params,
}: PageProps<"/rapor-sezonu/[donem]">) {
  return (
    <Suspense fallback={<p className="mt-10 text-muted">Sezon yükleniyor…</p>}>
      <Period period={params.then((p) => p.donem)} />
    </Suspense>
  );
}

async function Period({ period }: { period: Promise<string> }) {
  const day = await period;
  if (!DAY.test(day)) notFound();
  return <SeasonView period={day} />;
}
