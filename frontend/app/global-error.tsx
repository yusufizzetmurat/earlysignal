"use client";

import { DISCLAIMER } from "@/lib/copy";

// Replaces the root layout when it fails, so it needs its own html and body.
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="tr">
      <body style={{ fontFamily: "system-ui, sans-serif", margin: "2rem" }}>
        <p>{DISCLAIMER}</p>
        <h1>Sayfa yüklenemedi</h1>
        <p>
          Biraz sonra yeniden deneyin.
          {error.digest && ` Hata kodu: ${error.digest}.`}
        </p>
        <button type="button" onClick={reset}>
          Yeniden dene
        </button>
      </body>
    </html>
  );
}
