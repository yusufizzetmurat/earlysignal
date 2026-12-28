import { tidyTitle } from "@/lib/story";

export const titleOf = (d: {
  summary: string | null;
  subject: string | null;
}) => tidyTitle((d.summary && d.summary.trim()) || d.subject || "Açıklama");
