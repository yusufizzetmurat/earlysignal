// Shorter filings are not compared: "2 of 3 new" says little.
export const MIN_COMPARABLE_SENTENCES = 10;

/** Reports are compared within a series: kind (financial or activity) and entity. */
export type Series = { key: string; label: string };

export function seriesOf(c: {
  subject: string;
  label: string | null;
  compared_to_label: string | null;
}): Series {
  const text = (c.label ?? c.compared_to_label ?? "").toLocaleLowerCase("tr");
  const subject = c.subject.toLocaleLowerCase("tr");
  const activity = subject.startsWith("faaliyet") || text.includes("faaliyet");
  const solo =
    text.includes("konsolide olmayan") || subject.includes("olmayan");
  return {
    key: `${activity ? "faaliyet" : "finansal"}-${solo ? "solo" : "konsolide"}`,
    label: `${activity ? "Faaliyet raporu" : "Finansal rapor"}, ${solo ? "konsolide olmayan" : "konsolide"}`,
  };
}

export function previousNew(c: {
  prose_sentences: number;
  new_count: number;
}): string {
  return c.new_count === 0
    ? "Bir önceki raporda yeni cümle yoktu."
    : `Bir önceki raporda ${c.prose_sentences} cümlenin ${c.new_count} tanesi yeniydi.`;
}

/** Year-end reports hold sections the interim ones do not. */
export const crossesYearEnd = (
  label: string | null,
  comparedTo: string | null,
) => /yıllık/i.test(label ?? "") !== /yıllık/i.test(comparedTo ?? "");
