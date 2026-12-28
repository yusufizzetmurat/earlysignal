import { type NextRequest, NextResponse } from "next/server";
import { APP_NAME, DISCLAIMER, SCREENER_KEYS } from "@/lib/copy";

const NOT_FOUND_PAGE = `<!doctype html>
<html lang="tr">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Sayfa bulunamadı | ${APP_NAME}</title></head>
<body style="font-family: system-ui, sans-serif; margin: 2rem; max-width: 40rem">
<p>${DISCLAIMER}</p>
<main>
<h1>Sayfa bulunamadı</h1>
<p>Bu adreste bir soru yok. <a href="/tarayici">Tarayıcı&#39;daki sorulara dönün</a>.</p>
</main>
</body>
</html>`;

function isQuestion(segment: string): boolean {
  try {
    return SCREENER_KEYS.includes(decodeURIComponent(segment));
  } catch {
    return false; // malformed escape
  }
}

/** Streamed pages are sent with status 200 before their content is known, so an unknown
 * question gets its 404 here. */
export function proxy(request: NextRequest) {
  const [, , question] = request.nextUrl.pathname.split("/");
  if (!question || isQuestion(question)) return NextResponse.next();
  return new NextResponse(NOT_FOUND_PAGE, {
    status: 404,
    headers: { "content-type": "text/html; charset=utf-8" },
  });
}

export const config = { matcher: "/tarayici/:question" };
