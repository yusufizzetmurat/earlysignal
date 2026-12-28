import { ApiError, api } from "@/lib/api";
import { formatDate } from "@/lib/format";

/** The date the tab is judged as of; nothing when the status cannot be read. */
export async function AsOfLine({ ticker }: { ticker: string }) {
  let status;
  try {
    status = await api.status(ticker);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    console.error("status failed", error);
    return null;
  }
  return (
    <p className="mt-4 text-sm text-muted sm:mt-6">
      {formatDate(status.as_of)} itibarıyla.
    </p>
  );
}
