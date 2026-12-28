export function ApiUnavailable() {
  return (
    <div
      role="alert"
      className="mt-8 max-w-xl border-l-4 border-risk bg-surface p-4"
    >
      <p className="font-medium">Veri sunucusu yanıt vermiyor.</p>
      <p className="mt-1 text-sm text-muted">
        Şu an veriye ulaşılamıyor. Biraz sonra yeniden deneyin.
      </p>
    </div>
  );
}
