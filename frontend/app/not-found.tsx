import Link from "next/link";

export default function NotFound() {
  return (
    <div className="max-w-xl">
      <h1 className="text-[clamp(26px,3.4vw,34px)] font-extrabold tracking-tight">
        Sayfa bulunamadı
      </h1>
      <p className="mt-3 text-muted">
        Adres yanlış yazılmış ya da sayfa kaldırılmış olabilir. Şirket kodunu
        yazdıysanız kontrol edin. Üstteki aramaya şirketin adını da
        yazabilirsiniz ya da{" "}
        <Link href="/" className="text-brand underline underline-offset-2">
          piyasa sayfasına dönün
        </Link>
        .
      </p>
    </div>
  );
}
