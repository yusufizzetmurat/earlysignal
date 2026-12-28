import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { EventStudyTable } from "@/components/market/EventStudyTable";
import { COUNT_RULE, DEVELOPMENT_RULE, UNUSUAL_RULE } from "@/lib/copy";

export const metadata: Metadata = { title: "Yöntem" };

const H2 = "mt-10 text-[22px] font-bold tracking-tight";

export default function MethodPage() {
  return (
    <article className="max-w-[72ch] text-[17px] leading-relaxed">
      <h1 className="text-[32px] font-extrabold tracking-tight">Yöntem</h1>
      <p className="mt-3 text-lg text-muted">
        KAP&apos;ta yayımlanan açıklamalar türlerine ayrılır ve birbiriyle
        karşılaştırılır. Yorum ya da tavsiye yoktur. Sayfalar ne olduğunu ve
        öncekinden neyin farklı olduğunu gösterir.
      </p>

      <h2 className={H2}>Olaylar nasıl ayrılıyor?</h2>
      <p className="mt-3">
        Her açıklama, KAP&apos;ın kendi konu başlığına ve özet satırına
        bakılarak bir ya da birkaç olay türüyle etiketlenir. Türler beş ailede
        toplanır: sahiplik ve kontrol, yönetim, Borsa ve SPK, sermaye ve
        finansman, açıklama düzeni. Yönetici ayrılığı, kontrol değişikliği,
        Borsa ve SPK tedbirleri, sermaye artırımı iptali gibi olaylar yüksek
        önemli sayılır. Kurallar depodaki event_rules klasöründedir.
      </p>

      <h2 className={H2}>Bir açıklama hangi şirketin sayfasında görünür?</h2>
      <p className="mt-3">
        Varsayılan olarak şirketin kendi açıklamaları ile başkalarının şirket
        hakkındaki açıklamaları (devralan şirket, Borsa, SPK) gösterilir.
        Onlarca hisseyi birlikte sıralayan KAP, Borsa ya da SPK duyuruları
        “Listelerde” altında durur. Devre kesici, endeks, hak kullanımı, şube
        açılışı gibi bildirimler “Rutin” altındadır. İkisi de sayılara girmez.
      </p>
      <p className="mt-3">
        Bir pay işlemi, her şirketin sayfasında o şirketin işlemdeki yerine göre
        adlandırılır: alan şirkette iştirak edinimi, satan şirkette iştirak
        satışı, payları el değiştiren şirkette kontrol değişikliği. Ana ortağın
        ya da bir grup şirketinin işlemi “Ana ortak veya grup şirketi işlemi”
        olarak, kontrolü elinde tutan ortağın pay alıp satması “Büyük ortağın
        pay işlemi” olarak görünür. Metin şirketin işlemdeki yerini söylemiyorsa
        açıklama sayfada kalır ama pay işlemi diye etiketlenmez.
      </p>

      <h2 className={H2}>Satırların altındaki yazılar</h2>
      <p className="mt-3">
        Bir satırda iki şey olabilir: açıklamanın kendi ilk anlamlı cümlesi
        (şirketin ya da duyuruyu yapan kurumun kendi sözleri) ve duyuru türünün
        ne olduğunu anlatan sabit bir not. Not, satırın altında sessiz bir
        yazıyla durur. Üstteki tek cümle de türe göre hazır şablonlardan
        seçilir. Hepsi kurallarla gelir.
      </p>

      <h2 className={H2}>Gelişmeler: aynı konudaki açıklamalar bir arada</h2>
      <p className="mt-3">
        Bir şirketi ilgilendiren tek bir gelişme çoğu zaman birçok açıklamayla
        duyurulur: alıcının, şirketin, Borsa&apos;nın ve SPK&apos;nın
        açıklamaları. Bunlar tek gelişmede toplanır. {DEVELOPMENT_RULE}
      </p>
      <p className="mt-3">
        Sayılar ikisini birlikte verir: “Son 90 günde 3 gelişme, 14 açıklama.”{" "}
        {COUNT_RULE} Gelişmenin başlığı ilk açıklamanın kendi başlığıdır,
        altında onu yayımlayanın adı durur. Bir gelişmenin bittiği söylenmez,
        yalnızca ilk ve son açıklamanın tarihi gösterilir.
      </p>
      <p className="mt-3">
        Ana sayfada gelişmeler de açıklamalar da şirket sayfası başına sayılır.
        İki şirketi ilgilendiren bir açıklama, her ikisinin sayfasında ayrı
        sayılır.
      </p>
      <p className="mt-3">
        Devre kesici ve pay işlem bildirimleri gibi tekrarlayan bildirimler her
        tür ve ay için tek satırda toplanır. Gelişme sayılmazlar.
      </p>

      <h2 id="kapsam" className={H2}>
        Ana sayfadaki kapsam ve sayılar
      </h2>
      <p className="mt-3">
        Kapsam, son 90 günde en az bir açıklaması yüklenen şirketleri sayar,
        kayıtlı şirket sayısıyla birlikte verilir. Bir açıklama metni olmadan,
        yalnızca liste kaydıyla da içe aktarılabilir: başlık, tür ve tarih
        vardır, metin yoktur. Bunlarda yalnızca başlıktan anlaşılan olay türleri
        görünür. Yönetim değişikliği ve pay devri gibi metinden anlaşılan türler
        dışarıda kalır.
      </p>

      <h2 id="olagan-disi" className={H2}>
        “Olağan dışı ay” ne demek?
      </h2>
      <p className="mt-3">
        Devre kesici, içeriden ya da büyük ortak pay işlemi ve takas temerrüdü
        bildirimleri tek tek olay sayılmaz, aylık sayılır. {UNUSUAL_RULE}{" "}
        Karşılaştıracak yeterli şirket yoksa o ay hakkında bir şey söylenmez.
        Satırlardaki “benzer şirketler”, o ay verisi olan diğer tüm
        şirketlerdir; “en az yarısında” da bunların yarısı ya da fazlası
        demektir.
      </p>

      <h2 className={H2}>Metin yorumlamadan görülen işaretler</h2>
      <p className="mt-3">
        Bazı işaretler bildirimin kendisinde açıkça yazar. Bunları görmek için
        metni yorumlamak gerekmez.
      </p>
      <ul className="mt-3 list-disc space-y-2 pl-6">
        <li>
          <strong>Denetçi görüşü.</strong> Finansal rapordaki denetim bölümünde
          olumsuz görüş, görüş bildirmekten kaçınma, sınırlı olumlu görüş ve
          işletmenin sürekliliğiyle ilgili önemli belirsizlik ayrı birer olay
          olarak gösterilir. Bu işaret tek başına bir sonucu haber vermez.
        </li>
        <li>
          <strong>Raporun geç yayımlanması.</strong> KAP&apos;ın kendi
          “süresinden sonra” işareti ve finansal rapor için ek süre duyuruları.
        </li>
        <li>
          <strong>Borsa tedbirleri.</strong> Volatilite tedbirleri dört
          basamaklıdır: açığa satış ve kredili işlem yasağı, brüt takas, emir
          paketi tedbiri, tek fiyat yöntemi. Her duyuru hangi basamakta
          olunduğunu yazar.
        </li>
      </ul>
      <p className="mt-3">
        Bu işaretler bir şirketin geleceği hakkında hüküm değildir.
      </p>

      <h2 className={H2}>Olaylardan sonra fiyatlar nasıl hareket etti?</h2>
      <p className="mt-3">
        Aşağıdaki tablo geçmişi anlatır: bir türdeki olayların ardından
        hisselerin BIST 100&apos;e göre nasıl hareket ettiğini, kaç olaya ve kaç
        şirkete dayandığını gösterir. Fiyatlar gün sonu ve gecikmelidir. Olay
        sayısı azsa ya da olayların çoğu tek bir gelişmeden geliyorsa rakam o
        gelişmeyi anlatır, olay türünü değil. Hiçbir hisse için beklenti
        değildir.
      </p>
      <Suspense fallback={<p className="mt-3 text-muted">Tablo yükleniyor…</p>}>
        <EventStudyTable />
      </Suspense>

      <h2 className={H2}>Rapor karşılaştırması</h2>
      <p className="mt-3">
        Faaliyet raporları ve finansal raporlar, şirketin aynı türdeki bir
        önceki raporuyla, varsa bir yıl önceki aynı raporla cümle cümle
        karşılaştırılır. Tablolar ve başlıklar dışarıda kalır. Yalnızca rakamı
        değişen cümle yeni sayılmaz. Taranmış (resim) PDF&apos;ler okunamaz. Yıl
        sonu raporlarında ara dönem raporlarında olmayan bölümler var, oran bu
        yüzden yüksek çıkabilir.
      </p>

      <h2 className={H2}>Sınırlar</h2>
      <p className="mt-3">
        Yalnızca KAP&apos;ta yayımlanan ve içe aktarılan açıklamalar görünür.
        Basın, sosyal medya ya da bakanlık açıklamaları kapsam dışındadır.
        Olayların etiketlenmesinde fiyat verisi kullanılmaz. Etiketler kurallara
        dayanır ve yanılabilir, asıl metin her zaman KAP&apos;tadır.
      </p>
      <p className="mt-6">
        <Link href="/" className="text-brand underline underline-offset-2">
          Piyasaya dön
        </Link>
      </p>
    </article>
  );
}
