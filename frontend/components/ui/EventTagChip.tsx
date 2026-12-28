import type { EventSeverity } from "@/lib/api";

/** High severity is marked in words as well as colour. */
export function EventTagChip({
  label,
  severity,
}: {
  label: string;
  severity: EventSeverity;
}) {
  const high = severity === "high";
  return (
    <span
      data-chip
      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[13px] font-medium whitespace-nowrap ${high ? "bg-risk-soft text-risk" : "bg-brand-soft text-brand"}`}
    >
      {high && (
        <span aria-hidden className="size-1.5 rounded-full bg-current" />
      )}
      {high && <span className="sr-only">Yüksek önem: </span>}
      {label}
    </span>
  );
}
