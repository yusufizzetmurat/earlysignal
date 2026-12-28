/** Wording shared by several pages. */

import type { ChangeNote } from "@/lib/api";

export const APP_NAME = "KAP bildirimleri";

export const DISCLAIMER = "Bu araç bilgi amaçlıdır. Yatırım tavsiyesi vermez.";

export const ERROR_LOAD =
  "Şu an veriye ulaşılamıyor. Biraz sonra yeniden deneyin.";

export const NO_TEXT_YET =
  "Bu açıklamanın metni içe aktarılmamış, yalnızca liste kaydı var. Asıl belge KAP'ta.";
export const NO_READABLE_TEXT =
  "Okunabilir metin yok, yalnızca tablo ya da taranmış ek var. Asıl belge KAP'ta.";

export const UNUSUAL_RULE =
  "Bir ay iki koşulda olağan dışı sayılır. Şirketin o ayki bildirim sayısı en az 3 olmalı. Bu sayı, o ay verisi olan en az 20 başka şirketin sayılarının yüzde 90'lık dilimini de aşmalı: yani şirketlerin 10'da 9'u o ay daha az bildirim yapmış olmalı.";

export const UNUSUAL_SHORT =
  "Kırmızı çerçeveli aylar olağan dışı. Ölçüt Yöntem sayfasında.";

export const NO_DATA_YET = "Bu şirketin içe aktarılmış açıklaması yok.";

export const COMPARED_COMPANIES =
  "Karşılaştırma, o ay verisi olan diğer şirketlerle yapılır.";

export const CHANGE_NOTE: Record<ChangeNote, string> = {
  first: "İlk rapor olduğu için karşılaştırılacak önceki rapor yok.",
  waiting: "Önceki raporun metni içe aktarılmamış.",
  missing: "Önceki dönemin raporu elimizde yok, karşılaştırma yapılamadı.",
  unidentified: "Önceki dönemin raporu elimizde yok, karşılaştırma yapılamadı.",
  unread: "Önceki dönemin raporu elimizde yok, karşılaştırma yapılamadı.",
  superseded:
    "Aynı dönemin daha yeni bir raporu var, karşılaştırma onun için yapılır.",
  language: "Önceki rapor başka dilde yazılmış, karşılaştırılamadı.",
};

export const HIGHLIGHTS_INTRO =
  "Raporun yeni cümlelerinden risk, dava, süreklilik ya da yönetim değerlendirmesine değinenler:";

export const DEVELOPMENT_RULE =
  "Gelişme, bir şirketin aynı konudaki açıklamalarının toplamıdır. Yeni bir açıklama, aynı türden olan ve son açıklaması en çok 30 gün önce yapılmış bir gelişmeye eklenir. Bunun için üç koşuldan biri yeter: o gelişmedeki bir açıklamaya tarihiyle atıf yapması, aynı şirketi adıyla anması ya da aynı konuyu anlatması (yönetim kurulundaki ayrılıklar, paylara uygulanan önlemler, aynı sermaye işlemi, aynı dönemin raporu). Karşı taraf değişirse ya da 30 gün açıklama gelmezse yeni bir gelişme başlar ve öncekine bağlanır.";

export const COUNT_RULE =
  "Bir gelişme, kayda değer açıklaması olan her dönemde bir kez sayılır. Yanındaki açıklama sayısı yalnızca o dönemin açıklamalarıdır.";

export const developments = (files: number, disclosures: number) =>
  `${files} gelişme, ${disclosures} açıklama`;

export const TOP_RULE =
  "Her şirketin en yeni yüksek önemli gelişmesi, tarih sırasıyla. Toplu listeler ve rutin bildirimler yok. Bir sıralama değil.";

export const SCREENER_LEAD =
  "Bir soru seçin, son dönemde hangi şirketlerde olduğunu görün.";
export const SCREENER_INDEX_RULE =
  "Sayılar şirket sayısıdır. Bir sıralama değil.";
export const SCREENER_LOWER_BOUND =
  "“En az” yazan sayılar gerçeğinden düşük olabilir: bazı açıklamaların metni içe aktarılmamış.";
export const SCREENER_LIST_LOWER_BOUND =
  "Gerçek sayı bundan yüksek olabilir: bazı açıklamaların metni içe aktarılmamış.";
export const SCREENER_EMPTY = "Bu dönemde bu türde bir şey yok.";
export const SCREENER_EMPTY_STATE = "Listelenecek şirket yok.";
export const SCREENER_STATE_NOTE =
  "Tedbiri yürürlükte olan şirketlerin sayısı döneme bağlı değildir. Gösterilen günün durumudur.";
export const SCREENER_NOT_A_RANKING = "Bir sıralama değil.";

/** Must equal the keys in backend/app/content/screener.yaml. */
export const SCREENER_KEYS = [
  "borsa-tedbiri",
  "yakin-izleme",
  "tedbir-suruyor",
  "spk-islemi",
  "rapor-kap-isareti",
  "rapor-ek-sure",
  "odeme-yapilmadi",
  "sermaye-artirimi",
  "sermaye-vazgecme",
  "geri-alim",
  "yonetimden-ayrilik",
  "kontrol-ortaklik",
];

/** Titles that say nothing beyond the event type, matched in lowercase. Must equal
 * `generic_titles` in backend/event_rules/type_texts.yaml. */
export const GENERIC_TITLES = [
  "^özel durum açıklaması( \\(genel\\))?$",
  "^finansal rapor$",
  "^özel durumlar tebliği.{0,3}nin 12-\\(4\\)\\. maddesi gereğince yapılan açıklama$",
  "^(kamuyu aydınlatma platformu|borsa istanbul a\\.ş\\.|spk|birincil piyasa) duyurusu$",
  "^(açıklama|duyuru|bildirim)$",
];
