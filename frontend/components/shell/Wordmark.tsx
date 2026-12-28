import Link from "next/link";
import { APP_NAME } from "@/lib/copy";

export function Wordmark() {
  return (
    <Link
      href="/"
      className="text-[19px] font-extrabold tracking-tight"
      aria-label={`${APP_NAME} ana sayfa`}
    >
      {APP_NAME}
    </Link>
  );
}
