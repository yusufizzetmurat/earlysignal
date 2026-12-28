// Query parameters of the screener pages. Unknown values fall back to the default.

export type Period = 30 | 90;
export type SortKey = "date" | "ticker";

export const periodFrom = (value: string | string[] | undefined): Period =>
  value === "90" ? 90 : 30;

export const sortFrom = (value: string | string[] | undefined): SortKey =>
  value === "kod" ? "ticker" : "date";

export const SHOW_STEP = 25;
const SHOW_MAX = 300;

/** Rows to show, in steps of the page size. */
export function showFrom(value: string | string[] | undefined): number {
  const n = Number(typeof value === "string" ? value : SHOW_STEP);
  if (!Number.isInteger(n) || n < SHOW_STEP) return SHOW_STEP;
  return Math.min(n, SHOW_MAX);
}

export const listHref = (
  key: string,
  days: Period,
  sort: SortKey,
  show: number = SHOW_STEP,
) =>
  `/tarayici/${key}?gun=${days}${sort === "ticker" ? "&sira=kod" : ""}${show > SHOW_STEP ? `&goster=${show}` : ""}`;
