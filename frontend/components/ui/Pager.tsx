import Link from "next/link";

export function Pager({
  page,
  pages,
  total,
  href,
}: {
  page: number;
  pages: number;
  total: number;
  href: (page: number) => string;
}) {
  const link =
    "rounded-full border border-rule bg-surface px-3 py-1.5 text-sm hover:border-ink";
  return (
    <nav
      aria-label="Sayfalar"
      className="mt-4 flex flex-wrap items-center justify-between gap-3"
    >
      <span className="text-sm text-muted tabular-nums">
        {total} açıklama, sayfa {page}/{pages}
      </span>
      <span className="flex gap-2">
        {page > 1 && (
          <Link href={href(page - 1)} className={link}>
            Önceki
          </Link>
        )}
        {page < pages && (
          <Link href={href(page + 1)} className={link}>
            Sonraki
          </Link>
        )}
      </span>
    </nav>
  );
}
