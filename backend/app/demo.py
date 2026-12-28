"""Write an invented market to import files. No company, person or filing in it is real."""

from __future__ import annotations

import csv
import json
import random
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from app.services.company_matcher import ISTANBUL
from app.services.report_periods import NOTICE_SUBJECT

SEED = 11
END = date(2026, 11, 30)  # fixed, so the same files are written every time
DAYS = 760
FIRST_INDEX = 900_000_001  # far above any number KAP has given out
GENERAL = "Özel Durum Açıklaması (Genel)"
EXCHANGE = "BORSA İSTANBUL A.Ş."
PLATFORM = "KAMUYU AYDINLATMA PLATFORMU"

_NAMES = (
    "Akçalı Gıda", "Bozkır Enerji", "Ceviz Teknoloji", "Doruk Çimento", "Ekin Tarım",
    "Fener Lojistik", "Gümüşdere Tekstil", "Hisar Yapı", "Ilgaz Orman", "İncir Kimya",
    "Jale Mobilya", "Kavak Otomotiv", "Lale Turizm", "Mercan Denizcilik", "Nar Sağlık",
    "Ova Makine", "Ödemiş Ambalaj", "Pınarbaşı Su", "Rüzgarlı Havacılık", "Selvi Perakende",
    "Şafak Metal", "Tepe Madencilik", "Uçurtma Yazılım", "Yakamoz Seramik",
)  # fmt: skip
_SECTORS = {
    "Gıda": "Gıda", "Enerji": "Enerji", "Teknoloji": "Teknoloji", "Yazılım": "Teknoloji",
    "Çimento": "İnşaat", "Yapı": "İnşaat", "Seramik": "İnşaat", "Lojistik": "Ulaştırma",
    "Havacılık": "Ulaştırma", "Denizcilik": "Ulaştırma",
}  # fmt: skip
_PEOPLE = ("Deniz Örnek", "Ekin Deneme", "Umut Varsayım", "Derya Kurgu", "Toprak Misal")

_REPORT_SENTENCES = (
    "Dönem içinde üretim hattındaki yenileme çalışmaları planlanan takvime uygun ilerlemiştir.",
    "Yurt içi satış miktarı bir önceki döneme göre sınırlı ölçüde artmıştır.",
    "Hammadde tedarikinde yaşanan gecikmeler nedeniyle stok seviyesi yükseltilmiştir.",
    "Döviz kurundaki dalgalanma finansman giderlerini artırmış ve kârlılıkta risk oluşturmuştur.",
    "Yeni depo yatırımının ilk aşaması tamamlanmış ve kullanıma alınmıştır.",
    "Şirket çalışanlarına yönelik iş güvenliği eğitimleri yıl boyunca sürdürülmüştür.",
    "İhracat yapılan ülke sayısında değişiklik olmamıştır.",
    "Enerji maliyetlerindeki belirsizlik gelecek dönem bütçesini olumsuz etkileyebilir.",
    "Müşteri sözleşmelerinin yenilenmesine ilişkin görüşmeler devam etmektedir.",
    "Yönetim kurulu dönem içinde olağan toplantılarını yapmış ve kararlarını almıştır.",
    "Vadesi gelen banka kredilerinin tamamı zamanında ödenmiştir.",
    "Bir tedarikçi ile yaşanan uyuşmazlık nedeniyle açılan dava sürmektedir.",
    "Araştırma ve geliştirme harcamaları yeni ürün ailesi için yoğunlaştırılmıştır.",
    "Kapasite kullanım oranı mevsimsel etkilerle bir miktar gerilemiştir.",
    "Bilgi sistemleri altyapısının yenilenmesi için hizmet sözleşmesi imzalanmıştır.",
    "Talepteki yavaşlamanın devam etmesi halinde yatırım takviminin ertelenmesi gündeme gelebilir.",
    "Bağlı ortaklığın genel kurulu yapılmış ve yeni yönetimi seçilmiştir.",
    "Tahsilat süresi sektördeki ortalamanın altında kalmaya devam etmiştir.",
    "Su tüketimini azaltmaya yönelik geri kazanım tesisi devreye alınmıştır.",
    "Kiralanan üretim alanının sözleşmesi beş yıl süreyle uzatılmıştır.",
    "Lojistik maliyetlerini düşürmek amacıyla iki dağıtım merkezi birleştirilmiştir.",
    "Kalite belgelendirme denetimi uygunsuzluk tespit edilmeden sonuçlanmıştır.",
)


@dataclass(frozen=True)
class Files:
    companies: Path
    filings: Path
    prices: Path


@dataclass(frozen=True)
class _Company:
    ticker: str
    name: str
    sector: str


def write(folder: Path) -> Files:
    folder.mkdir(parents=True, exist_ok=True)
    files = Files(folder / "companies.csv", folder / "filings.jsonl", folder / "prices.csv")
    companies = _companies()
    _write_csv(
        files.companies,
        ("ticker", "name", "sector"),
        ((c.ticker, c.name, c.sector) for c in companies),
    )
    with files.filings.open("w", encoding="utf-8") as out:
        for index, filing in enumerate(_filings(companies), start=FIRST_INDEX):
            out.write(json.dumps({"index": index, **filing}, ensure_ascii=False) + "\n")
    _write_csv(files.prices, ("ticker", "day", "close", "volume", "adj_close"), _prices(companies))
    return files


def _write_csv(path: Path, header: tuple[str, ...], rows: Iterable[tuple[object, ...]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(header)
        writer.writerows(rows)


def _companies() -> list[_Company]:
    return [
        _Company(
            ticker=f"DM{n:02d}",
            name=f"{_turkish_upper(name)} SANAYİ A.Ş.",
            sector=_SECTORS.get(name.split()[-1], name.split()[-1]),
        )
        for n, name in enumerate(_NAMES, start=1)
    ]


def _turkish_upper(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def _filings(companies: list[_Company]) -> list[dict[str, object]]:
    rng = random.Random(SEED)
    found: list[dict[str, object]] = []
    for n, company in enumerate(companies):
        for _ in range(rng.randint(14, 30)):
            day = END - timedelta(days=rng.randint(0, DAYS - 1))
            found.extend(_event(rng, company, day, companies))
        found.extend(_reports(rng, n, company))
    found.extend(_extension_notices(companies))
    return sorted(found, key=lambda f: str(f["published_at"]))


def _at(rng: random.Random, day: date) -> str:
    moment = datetime.combine(day, time(rng.randint(9, 20), rng.randint(0, 59)), ISTANBUL)
    return moment.isoformat()


def _event(
    rng: random.Random, c: _Company, day: date, companies: list[_Company]
) -> list[dict[str, object]]:
    """One story of the company: a filing, sometimes with a follow-up."""
    kind = rng.choices(
        ("exit", "buyback", "contract", "capital", "measure", "trade", "breaker", "deal", "visit"),
        (3, 4, 5, 2, 2, 4, 3, 2, 3),
    )[0]
    own: dict[str, object] = {"company": c.name, "kap_class": "ODA", "subject": GENERAL}
    person = rng.choice(_PEOPLE)
    stories: list[tuple[int, dict[str, object]]] = []
    if kind == "exit":
        stories = [
            (0, {**own, "summary": "Genel Müdürün İstifası Hakkında",
                 "text": f"Genel Müdürümüz {person} görevinden istifa etmiştir. İstifa yönetim "
                         "kurulumuzca kabul edilmiştir."}),
            (rng.randint(6, 20), {**own, "summary": "Genel Müdür Atanması Hakkında",
                 "text": f"Boşalan genel müdürlük görevine {rng.choice(_PEOPLE)} atanmıştır."}),
        ]  # fmt: skip
    elif kind == "buyback":
        stories = [
            (step * 3, {**own, "subject": "Payların Geri Alınmasına İlişkin Bildirim",
                 "text": f"Pay geri alım programı kapsamında {rng.randint(5, 90)}.000 adet pay "
                         "geri alınmıştır."})
            for step in range(rng.randint(1, 3))
        ]  # fmt: skip
    elif kind == "contract":
        stories = [
            (0, {**own, "summary": "Yeni İş İlişkisi",
                 "text": f"Şirketimiz yurt dışında yerleşik bir müşteri ile {rng.randint(2, 40)} "
                         "milyon TL tutarında satış sözleşmesi imzalamıştır. Teslimatların "
                         "gelecek yıl içinde tamamlanması beklenmektedir."}),
        ]  # fmt: skip
    elif kind == "capital":
        stories = [
            (0, {**own, "subject": "Sermaye Artırımı - Azaltımı İşlemlerine İlişkin Bildirim",
                 "summary": "Bedelli Sermaye Artırımı Hakkında",
                 "text": "Yönetim kurulumuz çıkarılmış sermayenin nakden artırılmasına karar "
                         "vermiştir. Süreç SPK onayına tabidir."}),
        ]  # fmt: skip
    elif kind == "measure":
        last = day + timedelta(days=28)
        stories = [
            (0, {"company": EXCHANGE, "related": [c.ticker], "kap_class": "DUY",
                 "subject": "Borsa Duyurusu",
                 "summary": "Pay Piyasasında Volatilite Bazlı Tedbir Sistemi",
                 "text": "Sermaye Piyasası Kurulu kararı uyarınca devreye alınan Volatilite Bazlı "
                         f"Tedbir Sistemi (VBTS) kapsamında {c.ticker}.E payları {day:%d/%m/%Y} "
                         f"tarihli işlemlerden (seans başından) {last:%d/%m/%Y} tarihli işlemlere "
                         "(seans sonuna) kadar brüt takas uygulanacaktır."}),
        ]  # fmt: skip
    elif kind == "trade":
        side = rng.choice(("alış", "satış"))
        stories = [
            (0, {"company": PLATFORM, "related": [c.ticker], "kap_class": "ODA",
                 "subject": "Pay Alım Satım Bildirimi",
                 "text": f"{day:%d.%m.%Y} tarihinde {c.name} payları ile ilgili olarak "
                         f"{rng.randint(8, 60)},50 TL fiyat ile {rng.randint(1, 9)}00.000 TL "
                         f"toplam nominal tutarlı {side} işlemi tarafımca gerçekleştirilmiştir. Bu "
                         f"işlemle birlikte {c.name} sermayesindeki paylarım/oy haklarım "
                         f"{day:%d.%m.%Y} tarihi itibariyle %{rng.randint(5, 30)},10 sınırına "
                         f"ulaşmıştır. Ad Soyad / Ticaret Ünvanı : {person}"}),
        ]  # fmt: skip
    elif kind == "breaker":
        stories = [
            (step, {"company": EXCHANGE, "related": [c.ticker], "kap_class": "DUY",
                    "subject": "Pay Bazında Devre Kesici Bildirimi"})
            for step in range(rng.randint(1, 4))
        ]  # fmt: skip
    elif kind == "deal":
        target = rng.choice([x for x in companies if x != c])
        deal = {**own, "related": [target.ticker],
                "summary": f"{target.name} Paylarının Satın Alınması Hakkında"}  # fmt: skip
        stories = [
            (0, {**deal, "text": f"Şirketimiz tarafından {target.name} sermayesinin %60'ını "
                 "temsil eden payların satın alınmasına ilişkin pay alım satım sözleşmesi "
                 "imzalanmıştır."}),
            (rng.randint(8, 25), {**deal, "text": f"{day:%d.%m.%Y} tarihli özel durum açıklamamız "
                 f"ile duyurulan, {target.name} paylarının satın alınmasına ilişkin işlemde "
                 "gerekli izinler alınmıştır."}),
        ]  # fmt: skip
    else:
        text = "Yatırımcı sunumu şirketimizin internet sitesinde yayımlanmıştır."
        stories = [(0, {**own, "summary": "Yatırımcı Sunumu Hk.", "text": text})]
    return [
        {"published_at": _at(rng, day + timedelta(days=after)), **filing}
        for after, filing in stories
        if day + timedelta(days=after) <= END
    ]


_TERMS = {3: "3 Aylık", 6: "6 Aylık", 9: "9 Aylık", 12: "Yıllık"}


def _quarter_ends() -> list[date]:
    ends = [
        date(year, month, 31 if month in (3, 12) else 30)
        for year in range(END.year - 2, END.year + 1)
        for month in _TERMS
    ]
    return [e for e in ends if END - timedelta(days=DAYS) <= e < END]


def _reports(rng: random.Random, n: int, c: _Company) -> list[dict[str, object]]:
    """A financial report per quarter; each repeats most of the previous one's sentences. A
    few companies have not filed the last quarter or filed it late."""
    out: list[dict[str, object]] = []
    sentences = rng.sample(_REPORT_SENTENCES, 14)
    ends = _quarter_ends()
    for end in ends:
        latest = end == ends[-1]
        if latest and n % 8 == 7:
            continue
        sentences = sentences[rng.randint(0, 3) :]
        spare = [s for s in _REPORT_SENTENCES if s not in sentences]
        sentences += rng.sample(spare, 14 - len(sentences))
        late = latest and n % 8 == 3
        day = min(end + timedelta(days=58 if late else rng.randint(28, 45)), END)
        opinion = "Görüşün Dayanağı" if n % 6 else "Sınırlı Olumlu Görüşün Dayanağı"
        audit = f"{opinion} Denetim, denetim standartlarına uygun olarak yürütülmüştür."
        body = " ".join([*sentences, *([audit] if end.month == 12 else [])])
        out.append(
            {
                "published_at": _at(rng, day),
                "company": c.name,
                "kap_class": "FR",
                "subject": "Finansal Rapor",
                "year": end.year,
                "term": _TERMS[end.month],
                "is_late": late,
                "text": body,
                "html": f'<div class="content-tr">Cari Dönem<br/>{end:%d.%m.%Y}</div>'
                "<table><tr><td>Finansal Tablo Niteliği</td><td>Konsolide</td></tr></table>",
            }
        )
    return out


def _extension_notices(companies: list[_Company]) -> list[dict[str, object]]:
    end = _quarter_ends()[-1]
    named = [c for n, c in enumerate(companies) if n % 8 in (3, 7)]
    text = (
        f"{end:%d.%m.%Y} tarihli finansal raporların KAP'a bildirimi ile ilgili olarak ek süre "
        "verilmesi Sermaye Piyasası Kurulu tarafından uygun görülen şirketler aşağıda yer "
        "almaktadır."
    )
    for n, c in enumerate(named):
        text += f"\n-{c.name} ({end + timedelta(days=60 + 5 * n):%d.%m.%Y} (dahil) tarihine kadar.)"
    return [
        {
            "published_at": datetime.combine(
                end + timedelta(days=40), time(18), ISTANBUL
            ).isoformat(),
            "company": PLATFORM,
            "related": [c.ticker for c in named],
            "kap_class": "DUY",
            "subject": NOTICE_SUBJECT,
            "text": text,
        }
    ]


def _prices(companies: list[_Company]) -> list[tuple[object, ...]]:
    """Random walks for each share and the index, with one yearly dividend in half of them."""
    rng = random.Random(SEED + 1)
    days = [END - timedelta(days=n) for n in range(DAYS, -1, -1)]
    days = [d for d in days if d.weekday() < 5]
    rows: list[tuple[object, ...]] = []
    for n, ticker in enumerate(["XU100", *(c.ticker for c in companies)]):
        close = 9_500.0 if ticker == "XU100" else rng.uniform(8, 120)
        paid = None if n % 2 == 0 else days[-150 - n]
        for day in days:
            close *= 1 + rng.gauss(0.0004, 0.011 if ticker == "XU100" else 0.021)
            if day == paid:
                close *= 0.96
            adjusted = close * 0.96 if paid and day < paid else close
            volume = rng.randint(200, 9_000) * 1_000
            rows.append((ticker, day, round(close, 2), volume, round(adjusted, 4)))
    return rows
