import { Suspense } from "react";
import { CompanyHeader } from "@/components/company/CompanyHeader";

export default function CompanyLayout({
  children,
  params,
}: LayoutProps<"/[ticker]">) {
  return (
    <>
      <Suspense fallback={<div className="h-[123px] sm:h-40" aria-hidden />}>
        <CompanyHeader ticker={params.then((p) => p.ticker)} />
      </Suspense>
      {children}
    </>
  );
}
