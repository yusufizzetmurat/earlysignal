import Link from "next/link";

export type ChipOption = {
  href: string;
  label: string;
  count?: number;
  active: boolean;
};

/** Filters as links, so a filtered view has its own URL. */
export function FilterChips({
  label,
  options,
  scrollOnPhone = false,
}: {
  label: string;
  options: ChipOption[];
  /** Under 640 px the chips scroll sideways instead of wrapping. */
  scrollOnPhone?: boolean;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={
        scrollOnPhone
          ? "-my-1 flex min-w-0 gap-1.5 overflow-x-auto py-1 sm:flex-wrap sm:overflow-visible"
          : "flex flex-wrap gap-1.5"
      }
    >
      {options.map((o) => (
        <Link
          key={o.href}
          href={o.href}
          scroll={false}
          aria-current={o.active ? "true" : undefined}
          className={`rounded-full border px-3 py-1.5 text-sm ${scrollOnPhone ? "shrink-0 whitespace-nowrap sm:shrink sm:whitespace-normal" : ""} ${o.active ? "border-ink bg-ink text-surface" : "border-rule bg-surface hover:border-ink"}`}
        >
          {o.label}
          {o.count !== undefined && (
            <span className="tabular-nums opacity-70">
              <span aria-hidden> · </span>
              {o.count}
            </span>
          )}
        </Link>
      ))}
    </div>
  );
}
