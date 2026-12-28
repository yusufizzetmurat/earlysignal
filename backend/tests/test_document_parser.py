from app.services.document_parser import PARSER_VERSION, parse_kap_body


def _cell(text: str) -> str:
    return f'<td><div class="gwt-Label multi-language-content content-tr">{text}</div></td>'


GENERAL = (
    "<table><tr>" + _cell("İlgili Şirketler") + "<td>[AKCAL]</td></tr>"
    "<tr>" + _cell("Yapılan Açıklama Güncelleme mi ?") + _cell("Hayır (No)") + "</tr></table>"
    '<div class="text-block-value"><p>Pay devri için gerekli izin başvurusu yapılmıştır.</p>'
    "<p>Kamuoyunun bilgisine saygıyla duyurulur.</p></div>"
)


def test_parser_version_is_pinned() -> None:
    assert PARSER_VERSION == "KAP_HTML_v1"


def test_free_text_is_kept_line_by_line_and_the_form_around_it_dropped() -> None:
    assert parse_kap_body([GENERAL]).split("\n") == [
        "Pay devri için gerekli izin başvurusu yapılmıştır.",
        "Kamuoyunun bilgisine saygıyla duyurulur.",
    ]


def test_empty_or_chrome_only_bodies_give_empty_text() -> None:
    assert parse_kap_body([]) == ""
    chrome_only = (
        '<table><tr><td class="content-tr">Yapılan Açıklama Güncelleme mi ?</td>'
        '<td class="content-tr">Hayır</td></tr></table>'
    )
    assert parse_kap_body([chrome_only]) == ""


def test_english_and_hidden_cells_are_ignored() -> None:
    html = (
        '<div class="text-block-value"><p class="content-en">Loss was announced in the period.</p>'
        '<p style="display:none">Gizli metin burada yer alıyor ve okunmamalı.</p>'
        "<p>Dönem zararı açıklandı ve yönetim kurulu toplandı.</p></div>"
    )
    assert parse_kap_body([html]) == "Dönem zararı açıklandı ve yönetim kurulu toplandı."


def test_older_form_template_labels_are_dropped() -> None:
    html = (
        '<table><tr class="bgLightgray"><td><div class="bold font14">Mevcut Kayıtlı Sermaye '
        'Tavanı Tutarı Türk Lirası Olarak</div></td><td><div class="gwt-HTML control-label">'
        '7.500.000.000</div></td></tr><tr><td><div class="bgGreen"><div class="txtWhite '
        'font14">Ek Açıklamalar ve Diğer Hususlar Burada</div></div></td></tr><tr><td><div '
        'class="gwt-HTML control-label"><p>Şirketimizin Yönetim Kurulu kayıtlı sermaye '
        "tavanının yükseltilmesine karar vermiştir.</p></div></td></tr></table>"
    )
    assert parse_kap_body([html]) == (
        "Şirketimizin Yönetim Kurulu kayıtlı sermaye tavanının yükseltilmesine karar vermiştir."
    )


def test_inline_tags_do_not_break_sentences() -> None:
    html = (
        '<div class="gwt-HTML control-label">Şirketimizin <b>500.000 TL</b> tutarındaki '
        "<span>alacağı</span> tahsil edilememiştir.</div>"
    )
    assert (
        parse_kap_body([html])
        == "Şirketimizin 500.000 TL tutarındaki alacağı tahsil edilememiştir."
    )


def test_label_class_on_a_wrapper_does_not_remove_its_values() -> None:
    html = (
        '<div class="bold font14"><table><tr><td><div class="gwt-HTML control-label">'
        "Yönetim kurulu sermaye artırımının iptaline oybirliği ile karar vermiştir."
        "</div></td></tr></table></div>"
    )
    assert "iptaline oybirliği" in parse_kap_body([html])
