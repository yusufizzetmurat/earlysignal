"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import type { CompanySummary } from "@/lib/api";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";

export function SearchBox() {
  const router = useRouter();
  const listId = useId();
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<CompanySummary[]>([]);
  const [active, setActive] = useState(-1);
  const [open, setOpen] = useState(false);
  const [searched, setSearched] = useState(""); // the query that `items` answers
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const q = query.trim();
    if (!q) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      fetch(`${API}/companies?search=${encodeURIComponent(q)}&limit=8`, {
        signal: controller.signal,
      })
        .then((r) => (r.ok ? r.json() : { items: [] }))
        .then((body: { items: CompanySummary[] }) => {
          setItems(body.items);
          setSearched(q);
          setActive(-1);
          setOpen(true);
        })
        .catch(() => undefined); // aborted or offline: keep the last suggestions
    }, 150);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);

  const listOpen = open && query.trim().length > 0 && items.length > 0;
  const noMatch =
    open &&
    query.trim().length > 0 &&
    searched === query.trim() &&
    items.length === 0;
  const go = (ticker: string) => {
    setOpen(false);
    setQuery("");
    router.push(`/${ticker}`);
  };

  return (
    <div ref={box} className="relative w-full max-w-md" role="search">
      <svg
        className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted"
        width="16"
        height="16"
        viewBox="0 0 16 16"
        aria-hidden="true"
      >
        <circle
          cx="7"
          cy="7"
          r="5"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
        />
        <path
          d="M11 11l4 4"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
      </svg>
      <input
        type="search"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setItems([]);
          setActive(-1);
        }}
        onFocus={() => items.length && setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((a) => Math.min(a + 1, items.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => Math.max(a - 1, 0));
          } else if (e.key === "Enter" && listOpen && items.length) {
            e.preventDefault();
            go(items[Math.max(active, 0)].ticker);
          } else if (e.key === "Escape") {
            setOpen(false);
          }
        }}
        placeholder="Şirket ara: kod veya unvan"
        aria-label="Şirket ara"
        role="combobox"
        aria-expanded={listOpen}
        aria-controls={listOpen ? listId : undefined}
        aria-activedescendant={
          listOpen && active >= 0 ? `${listId}-${active}` : undefined
        }
        autoComplete="off"
        className="w-full rounded-md border border-rule bg-paper py-2 pr-3 pl-9 placeholder:text-muted focus:border-brand focus-visible:outline-2 focus-visible:outline-brand"
      />
      {listOpen && (
        <ul
          id={listId}
          role="listbox"
          className="absolute top-full right-0 left-0 z-20 mt-1 rounded-md border border-rule bg-surface p-1 shadow-lg"
        >
          {items.map((c, i) => (
            <li
              key={c.ticker}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => {
                e.preventDefault();
                go(c.ticker);
              }}
              className={`grid cursor-pointer grid-cols-[4.5rem_1fr] gap-2 rounded px-2 py-2 ${i === active ? "bg-brand-soft" : "hover:bg-brand-soft"}`}
            >
              <strong>{c.ticker}</strong>
              <span>{c.name}</span>
            </li>
          ))}
        </ul>
      )}
      {noMatch && (
        <p className="absolute top-full right-0 left-0 z-20 mt-1 rounded-md border border-rule bg-surface px-3 py-2 text-muted shadow-lg">
          “{query.trim()}” ile eşleşen şirket yok. Kod ya da unvanın bir kısmını
          deneyin.
        </p>
      )}
      <p aria-live="polite" className="sr-only">
        {listOpen
          ? `${items.length} şirket bulundu`
          : noMatch
            ? "Eşleşen şirket yok"
            : ""}
      </p>
    </div>
  );
}
