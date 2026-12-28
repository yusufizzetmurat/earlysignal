"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { LINKS } from "@/components/shell/Nav";

/** The navigation under 640 px. */
export function MobileMenuView({ path }: { path?: string }) {
  const here = path ?? "";
  const [open, setOpen] = useState(false);
  // the menu outlives page changes, so it is reset while rendering when the path changes
  const [seen, setSeen] = useState(here);
  if (seen !== here) {
    setSeen(here);
    setOpen(false);
  }
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!open) return;
    panel.current?.querySelector("a")?.focus();
    const close = (e: MouseEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (root.current?.contains(document.activeElement))
        button.current?.focus();
      setOpen(false);
    };
    document.addEventListener("click", close);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("click", close);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div ref={root} className="shrink-0 sm:hidden">
      <button
        ref={button}
        type="button"
        aria-label="Menü"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
        className="flex size-[42px] items-center justify-center rounded-md border border-rule bg-paper hover:border-ink"
      >
        <svg width="18" height="14" viewBox="0 0 18 14" aria-hidden="true">
          <path
            d="M1 1.5h16M1 7h16M1 12.5h16"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
          />
        </svg>
      </button>
      <nav
        ref={panel}
        id={id}
        aria-label="Ana menü"
        hidden={!open}
        className="absolute inset-x-0 top-full border-b border-rule bg-surface shadow-md"
      >
        <ul className="mx-auto grid max-w-[1180px] px-2 py-1">
          {LINKS.map((l) => {
            const current =
              l.href === "/" ? here === "/" : here.startsWith(l.href);
            return (
              <li key={l.href}>
                <Link
                  href={l.href}
                  aria-current={current ? "page" : undefined}
                  onClick={() => setOpen(false)}
                  className={`block rounded-md px-3 py-3 font-medium ${current ? "bg-brand-soft text-brand" : "hover:bg-brand-soft"}`}
                >
                  {l.label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
    </div>
  );
}

export function MobileMenu() {
  return <MobileMenuView path={usePathname()} />;
}
