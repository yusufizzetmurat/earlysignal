import type { Metadata } from "next";
import { Schibsted_Grotesk, Source_Serif_4 } from "next/font/google";
import { Suspense } from "react";
import { MobileMenu, MobileMenuView } from "@/components/shell/MobileMenu";
import { Nav, NavLinks } from "@/components/shell/Nav";
import { SearchBox } from "@/components/shell/SearchBox";
import { Wordmark } from "@/components/shell/Wordmark";
import { APP_NAME, DISCLAIMER } from "@/lib/copy";
import "./globals.css";

const ui = Schibsted_Grotesk({
  variable: "--font-ui",
  subsets: ["latin", "latin-ext"],
});
const read = Source_Serif_4({
  variable: "--font-read",
  subsets: ["latin", "latin-ext"],
});

export const metadata: Metadata = {
  title: { default: APP_NAME, template: `%s | ${APP_NAME}` },
  description:
    "KAP'taki şirket açıklamalarını türüne göre ayrılmış halde okuyun, önceki açıklamalarla karşılaştırın. Yatırım tavsiyesi değildir.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="tr" className={`${ui.variable} ${read.variable} antialiased`}>
      <body className="flex min-h-dvh flex-col font-sans">
        <p
          role="note"
          className="bg-brand px-4 py-1.5 text-center text-xs text-surface"
        >
          {DISCLAIMER}
        </p>
        <header className="relative z-10 border-b border-rule bg-surface sm:sticky sm:top-0">
          <div className="mx-auto flex max-w-[1180px] flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2 sm:gap-x-6 sm:py-2.5">
            <Wordmark />
            <div className="order-last flex w-full items-center gap-2 sm:order-none sm:w-auto sm:flex-1">
              <SearchBox />
              <Suspense fallback={<MobileMenuView />}>
                <MobileMenu />
              </Suspense>
            </div>
            <div className="ml-auto flex items-center gap-1">
              <Suspense fallback={<NavLinks />}>
                <Nav />
              </Suspense>
            </div>
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1180px] flex-1 px-4 pt-5 pb-20 sm:pt-8">
          {children}
        </main>
        <footer className="border-t border-rule bg-surface">
          <p className="mx-auto max-w-[1180px] px-4 py-7 text-sm text-muted">
            KAP açıklamalarını türlerine ayırır ve birbiriyle karşılaştırır.
            Alım satımla ilgili yorum yapmaz.
          </p>
        </footer>
      </body>
    </html>
  );
}
