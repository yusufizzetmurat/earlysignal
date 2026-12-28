import { Suspense } from "react";
import { MarketView } from "@/components/market/MarketView";

export default function Home({ searchParams }: PageProps<"/">) {
  return (
    <Suspense fallback={<p className="text-muted">Son olaylar yükleniyor…</p>}>
      <MarketView search={searchParams} />
    </Suspense>
  );
}
