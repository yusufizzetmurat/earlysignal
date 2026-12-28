import type { Metadata } from "next";
import { Suspense } from "react";
import { ScreenerListView } from "@/components/screener/ScreenerList";
import { api } from "@/lib/api";

export async function generateMetadata({
  params,
}: PageProps<"/tarayici/[soru]">): Promise<Metadata> {
  const key = (await params).soru;
  const question = await api
    .screenerQuestions()
    .then((i) => i.items.find((q) => q.key === key))
    .catch(() => undefined);
  return { title: question ? `${question.title} | Tarayıcı` : "Tarayıcı" };
}

export default function ScreenerListPage({
  params,
  searchParams,
}: PageProps<"/tarayici/[soru]">) {
  return (
    <Suspense fallback={<p className="mt-10 text-muted">Liste yükleniyor…</p>}>
      <ScreenerListView
        question={params.then((p) => p.soru)}
        search={searchParams}
      />
    </Suspense>
  );
}
