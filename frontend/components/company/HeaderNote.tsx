"use client";

import { useSelectedLayoutSegment } from "next/navigation";

/** A line under the company name on every tab but the summary. */
export function HeaderNote({ children }: { children: React.ReactNode }) {
  const segment = useSelectedLayoutSegment();
  if (segment === null) return null;
  return <p className="mt-1.5 text-sm text-muted">{children}</p>;
}
