"use client";

import Link from "next/link";
import { useSelectedLayoutSegment } from "next/navigation";

const TABS = [
  { segment: null, path: "", label: "Özet" },
  { segment: "olaylar", path: "/olaylar", label: "Olaylar" },
  { segment: "raporlar", path: "/raporlar", label: "Raporlar" },
  { segment: "islemler", path: "/islemler", label: "Pay işlemleri" },
  { segment: "aciklamalar", path: "/aciklamalar", label: "Tüm açıklamalar" },
];

export function CompanyTabs({ ticker }: { ticker: string }) {
  const segment = useSelectedLayoutSegment();
  if (segment === "aciklama") return null;
  return (
    <nav
      aria-label={`${ticker} bölümleri`}
      className="mt-3 flex gap-1 sm:mt-6 overflow-x-auto border-b border-rule"
    >
      {TABS.map((t) => {
        const current = t.segment === segment;
        return (
          <Link
            key={t.label}
            href={`/${ticker}${t.path}`}
            aria-current={current ? "page" : undefined}
            className={`-mb-px border-b-[3px] px-3 py-2.5 font-semibold sm:px-4 whitespace-nowrap ${current ? "border-brand text-ink" : "border-transparent text-muted hover:text-ink"}`}
          >
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}
