import Link from "next/link";
import { notFound } from "next/navigation";
import { ApiUnavailable } from "@/components/ApiUnavailable";
import { CompanyTabs } from "@/components/company/Tabs";
import { HeaderNote } from "@/components/company/HeaderNote";
import { ApiError, api } from "@/lib/api";
import { NO_DATA_YET } from "@/lib/copy";

export async function CompanyHeader({ ticker }: { ticker: Promise<string> }) {
  const code = (await ticker).toUpperCase();
  let company;
  try {
    company = await api.company(code);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    if (error instanceof ApiError && error.status === 0)
      return <ApiUnavailable />;
    throw error;
  }
  return (
    <>
      <p className="hidden text-sm text-muted sm:block">
        <Link href="/" className="text-brand underline underline-offset-2">
          Piyasa
        </Link>
      </p>
      <h1 className="text-[32px] leading-none font-extrabold tracking-tight sm:mt-2 sm:text-[44px]">
        {company.ticker}
      </h1>
      <p className="mt-1.5 sm:text-lg">{company.name}</p>
      {!(company.first_disclosure_at && company.latest_disclosure_at) && (
        <HeaderNote>{NO_DATA_YET}</HeaderNote>
      )}
      <CompanyTabs ticker={company.ticker} />
    </>
  );
}
