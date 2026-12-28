"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export const LINKS = [
  { href: "/", label: "Piyasa" },
  { href: "/tarayici", label: "Tarayıcı" },
  { href: "/rapor-sezonu", label: "Rapor sezonu" },
  { href: "/yontem", label: "Yöntem" },
];

export function NavLinks({ path }: { path?: string }) {
  return (
    <nav aria-label="Ana menü" className="hidden gap-1 sm:flex">
      {LINKS.map((l) => {
        const current =
          path !== undefined &&
          (l.href === "/" ? path === "/" : path.startsWith(l.href));
        return (
          <Link
            key={l.href}
            href={l.href}
            aria-current={current ? "page" : undefined}
            className={`rounded-md px-3 py-2 font-medium ${current ? "bg-brand-soft text-brand" : "hover:bg-brand-soft"}`}
          >
            {l.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function Nav() {
  return <NavLinks path={usePathname()} />;
}
