import Link from "next/link";
import type { CompanyStatus, StatusLine } from "@/lib/api";

const SOURCE_LABEL = {
  measure: "Duyuru",
  report: "Rapor",
  extension: "Ek süre duyurusu",
} as const;

function Sources({ line, code }: { line: StatusLine; code: string }) {
  if (line.key === "developments" && line.state === "counted") {
    return (
      <Link className="text-sm text-brand underline" href={`/${code}/olaylar`}>
        Olaylar
      </Link>
    );
  }
  return line.sources.map((s) => (
    <Link
      key={s.disclosure_id}
      className="text-sm text-brand underline"
      href={`/${code}/aciklama/${s.disclosure_id}`}
    >
      {SOURCE_LABEL[s.role]}
    </Link>
  ));
}

export function StatusCard({
  code,
  status,
}: {
  code: string;
  status: CompanyStatus;
}) {
  return (
    <section
      aria-label="Durum özeti"
      className="rounded-lg border border-rule p-4"
    >
      <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-[9rem_minmax(0,1fr)]">
        {status.lines.map((line) => (
          <div key={line.key} className="contents" data-line={line.key}>
            <dt className="text-sm font-semibold">{line.label}</dt>
            <dd className="text-[16px]">
              <span className={line.state === "no_data" ? "text-muted" : ""}>
                {line.text}
              </span>
              <span className="ml-2 inline-flex flex-wrap gap-x-3">
                <Sources line={line} code={code} />
              </span>
              {line.notes.map((n) => (
                <span key={n} className="block text-sm text-muted">
                  {n}
                </span>
              ))}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
