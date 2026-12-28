"use client";

// Rendered inside the root layout.
export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div
      role="alert"
      className="mt-10 max-w-xl border-l-4 border-risk bg-surface p-4"
    >
      <p className="font-medium">Sayfa yüklenemedi.</p>
      <p className="mt-1 text-sm text-muted">
        Veri sunucusu beklenmedik bir yanıt verdi. Biraz sonra yeniden deneyin.
        {error.digest && ` Hata kodu: ${error.digest}.`}
      </p>
      <button
        type="button"
        onClick={reset}
        className="mt-3 rounded-md border border-rule px-3 py-1.5 text-sm hover:bg-paper"
      >
        Yeniden dene
      </button>
    </div>
  );
}
