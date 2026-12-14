from datetime import date

import pytest
from sqlalchemy import select

from app import yil_tamamla as yt
from app.analiz import SaglayiciGecici, SaglayiciTukendi
from app.kaynaklar import KaynakHatasi, arsiv
from app.kaynaklar.arsiv import ArsivOgesi
from app.models import Bildirim, Durum, Kaynak, KaynakDurumu, Sehit

SABAH_URL = "https://www.sabah.com.tr/gundem/2026/03/25/askeri-arac-devrildi-2-sehit"


def _makale_html(baslik, govde, yayin="2026-03-25T10:00:00+03:00"):
    return (f'<html><head><script type="application/ld+json">{{"@type":"NewsArticle","headline":"{baslik}",'
            f'"datePublished":"{yayin}","articleBody":"{govde}"}}</script></head><body><h1>{baslik}</h1>'
            f'<div class="newsBox"><p>{govde}</p></div></body></html>')


class SahteGetirici:
    def __init__(self, sayfalar: dict[str, str]):
        self.sayfalar = sayfalar
        self.istenen = []

    def metin(self, kod, url, **_):
        self.istenen.append(url)
        if url not in self.sayfalar:
            raise KaynakHatasi(f"{url} HTTP 404 döndü", durum_kodu=404)
        return self.sayfalar[url]


class SahteAnalizci:
    def __init__(self, *cevaplar):
        self.cevaplar = list(cevaplar)
        self.cagrilar = []

    def analiz_et(self, *, baslik, govde, yayin):
        self.cagrilar.append((baslik, govde))
        c = self.cevaplar.pop(0)
        if isinstance(c, Exception):
            raise c
        return c


def _kisi(**kw):
    taban = dict(ad="Ali", soyad="Kaya", gorev="Piyade Uzman Çavuş", kategori="asker",
                 kurum="Kara Kuvvetleri Komutanlığı", memleket="Sivas", sehadet_tarihi="2026-03-24",
                 sehadet_yeri="Hakkari Çukurca", sehadet_olayi="Askeri araç devrildi.")
    return yt.ArsivKisi(**{**taban, **kw})


def _analiz(*kisiler):
    return yt.ArsivAnalizi(sehit_haberi=True, kisiler=list(kisiler))


def _calistir(session, g, a, ogeler=None, **kw):
    mesajlar = []
    sayac = yt.calistir(session, yil=2026, g=g, analizci=a, ogeler=(lambda: ogeler) if ogeler is not None else None,
                        yaz=mesajlar.append, uyku=lambda _: None, **kw)
    return sayac, mesajlar


# --- eksik alanlar ------------------------------------------------------------------------------------

def test_eksik_alanlar_ve_sql_kosulu(session, sehit_ekle):
    tam = sehit_ekle(ad="Tam", gorev="Er", kurum="KKK", sehadet_yeri="Van", sehadet_olayi="x",
                     sehadet_tarihi=date(2026, 1, 2))
    eksik = sehit_ekle(ad="Eksik", gorev="  ", tarih_hassasiyeti="yil", sehadet_tarihi=None, yil=2026)
    assert yt.eksik_alanlar(tam) == []
    assert yt.eksik_alanlar(eksik) == ["sehadet_tarihi", "gorev", "kurum", "sehadet_yeri", "sehadet_olayi"]
    bulunan = session.scalars(select(Sehit.id).where(yt.eksik_kosulu())).all()
    assert bulunan == [eksik.id]


# --- arşiv listeleri -----------------------------------------------------------------------------------

def test_sabah_yili_aylik_arsiv_ve_slug_suzgeci():
    xml = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           f'<url><loc>{SABAH_URL}</loc></url>'
           '<url><loc>https://www.sabah.com.tr/ekonomi/dolar-yukseldi-7000001</loc></url>'
           '<url><loc>https://kotu.example/sehit-7000002</loc></url></urlset>')
    g = SahteGetirici({arsiv.SABAH_ARSIV.format(yil=2026, ay=3, ek=""): xml,
                       arsiv.SABAH_ARSIV.format(yil=2026, ay=3, ek="-1"): xml})
    ogeler = list(arsiv.sabah_yil(g, 2026))
    assert [o.url for o in ogeler] == [SABAH_URL]  # tekil, yalnızca şehit geçen ve siteye ait
    with pytest.raises(KaynakHatasi):
        arsiv.sitemap_adresleri('<!DOCTYPE x [<!ENTITY a "b">]><urlset/>')


def test_trt_etiket_sayfalari_yila_gore_durur():
    def sayfa(tarih, *kimlikler):
        return "".join(f'<a href="https://www.trthaber.com/haber/gundem/sehit-haberi-{k}.html">{tarih}</a>'
                       for k in kimlikler)
    g = SahteGetirici({
        arsiv.TRT_ETIKET: sayfa("05.01.2027", 900001),
        arsiv.TRT_ETIKET_SAYFA.format(n=2): sayfa("03.12.2026", 900002, 900003),
        arsiv.TRT_ETIKET_SAYFA.format(n=3): sayfa("20.12.2025", 900004),
        arsiv.TRT_ETIKET_SAYFA.format(n=4): sayfa("20.11.2025", 900005),
    })
    assert [o.kimlik for o in arsiv.trt_yil(g, 2026)] == ["900002", "900003"]
    assert arsiv.TRT_ETIKET_SAYFA.format(n=4) not in g.istenen


# --- haber taraması -------------------------------------------------------------------------------------

def test_haberden_yeni_kisi_eklenir_ve_var_olan_doldurulur(session, sehit_ekle):
    var = sehit_ekle(ad="Veli", soyad="Şahin", sehadet_tarihi=date(2026, 3, 24), gorev=None, kurum=None)
    g = SahteGetirici({SABAH_URL: _makale_html("Askeri araç devrildi: 2 şehit", "İki askerimiz şehit oldu.")})
    a = SahteAnalizci(_analiz(_kisi(), _kisi(ad="Veli", soyad="Şahin", gorev="Er")))
    oge = ArsivOgesi("sabah", "u:1", SABAH_URL)
    sayac, _ = _calistir(session, g, a, [oge], kayitlar=False)
    assert (sayac.haber, sayac.yeni, sayac.dolduruldu) == (1, 1, 1)
    yeni = session.scalar(select(Sehit).where(Sehit.ad == "Ali"))
    assert yeni.durum == Durum.onay_bekliyor and yeni.sehadet_yeri == "Hakkari Çukurca"
    assert yeni.kaynaklar[0].url == SABAH_URL and yeni.kaynaklar[0].kaynak_kodu == yt.KAYNAK_KODU
    session.refresh(var)
    assert var.gorev == "Er" and var.kurum == "Kara Kuvvetleri Komutanlığı"
    # ikinci çalışma: haber işlenmiş sayılır, model çağrılmaz
    sayac, _ = _calistir(session, g, SahteAnalizci(), [oge], kayitlar=False)
    assert sayac.haber == 0


def test_dolu_alan_ezilmez_tarih_celiskisi_not_olur(session, sehit_ekle):
    var = sehit_ekle(ad="Ali", soyad="Kaya", gorev="Jandarma Er", sehadet_tarihi=date(2026, 3, 20))
    g = SahteGetirici({SABAH_URL: _makale_html("Şehit Ali Kaya", "Ali Kaya şehit oldu.")})
    sayac, _ = _calistir(session, g, SahteAnalizci(_analiz(_kisi())), [ArsivOgesi("sabah", "u:1", SABAH_URL)],
                         kayitlar=False)
    session.refresh(var)
    assert var.gorev == "Jandarma Er"  # dolu alan korunur
    assert var.sehadet_tarihi == date(2026, 3, 20)
    assert "20.03.2026" in var.inceleme_notu and "24.03.2026" in var.inceleme_notu
    assert sayac.yeni == 0 and sayac.not_eklendi == 1
    assert session.scalar(select(Sehit).where(Sehit.yil == 2026).where(Sehit.id != var.id)) is None


def test_baska_yil_ve_tarihsiz_yabanci_kisi_eklenmez(session):
    g = SahteGetirici({SABAH_URL: _makale_html("Şehit anması", "Şehitlerimizi andık.")})
    a = SahteAnalizci(_analiz(_kisi(sehadet_tarihi="2016-07-15"), _kisi(ad="Can", soyad="Er", sehadet_tarihi=None)))
    sayac, _ = _calistir(session, g, a, [ArsivOgesi("sabah", "u:1", SABAH_URL)], kayitlar=False)
    assert sayac.yeni == 0 and sayac.atlanan == 2
    assert session.scalar(select(Sehit)) is None


def test_baska_yilin_haberi_modele_gitmez(session):
    g = SahteGetirici({SABAH_URL: _makale_html("Şehit haberi", "şehit", yayin="2025-12-30T10:00:00+03:00")})
    a = SahteAnalizci()
    sayac, _ = _calistir(session, g, a, [ArsivOgesi("sabah", "u:1", SABAH_URL)], kayitlar=False)
    assert sayac.haber == 0 and a.cagrilar == []


def test_hiz_siniri_beklenip_yeniden_denenir_tukenince_durur(session):
    g = SahteGetirici({SABAH_URL: _makale_html("Şehit", "şehit oldu")})
    a = SahteAnalizci(SaglayiciGecici("429"), _analiz(_kisi()))
    sayac, _ = _calistir(session, g, a, [ArsivOgesi("sabah", "u:1", SABAH_URL)], kayitlar=False)
    assert sayac.yeni == 1 and len(a.cagrilar) == 2
    a = SahteAnalizci(SaglayiciTukendi("anahtar geçersiz"))
    g.sayfalar[SABAH_URL + "-2"] = g.sayfalar[SABAH_URL]
    sayac, _ = _calistir(session, g, a, [ArsivOgesi("sabah", "u:2", SABAH_URL + "-2")], kayitlar=False)
    assert any("Yapay zekâ kullanılamıyor" in m for m in sayac.mesajlar)
    assert session.get(KaynakDurumu, "yil_tamamla_2026").son_durum == "hata"


def test_en_cok_sinirinda_durur(session):
    g = SahteGetirici({SABAH_URL: _makale_html("Şehit", "şehit oldu"), SABAH_URL + "2": _makale_html("Şehit", "şehit")})
    a = SahteAnalizci(_analiz(), _analiz())
    sayac, _ = _calistir(session, g, a, [ArsivOgesi("sabah", "1", SABAH_URL), ArsivOgesi("sabah", "2", SABAH_URL + "2")],
                         kayitlar=False, en_cok=1)
    assert sayac.haber == 1 and any("çağrı sınırına" in m for m in sayac.mesajlar)


# --- kayıt tamamlama ---------------------------------------------------------------------------------

def test_eksik_kayit_kendi_kaynak_metninden_doldurulur(session, sehit_ekle):
    sehit = sehit_ekle(ad="Ali", soyad="Kaya", sehadet_tarihi=None, tarih_hassasiyeti="yil", yil=2026)
    session.add(Kaynak(sehit=sehit, kaynak_adi="EGM", metin="Ali Kaya 24.03.2026 tarihinde Çukurca'da şehit oldu."))
    session.commit()
    a = SahteAnalizci(_analiz(_kisi()))
    sayac, mesajlar = _calistir(session, SahteGetirici({}), a)
    session.refresh(sehit)
    assert sayac.kayit == 1 and sayac.dolduruldu == 1
    assert sehit.sehadet_tarihi == date(2026, 3, 24) and sehit.tarih_hassasiyeti == "tam"
    assert yt.eksik_alanlar(sehit) == []
    assert "EGM" in a.cagrilar[0][1] and any("dolduruldu" in m for m in mesajlar)


def test_kaynak_metni_olmayan_kayit_modele_gitmez(session, sehit_ekle):
    sehit_ekle(ad="Ali", soyad="Kaya", sehadet_tarihi=date(2026, 1, 1))
    a = SahteAnalizci()
    sayac, _ = _calistir(session, SahteGetirici({}), a)
    assert sayac.kayit == 0 and a.cagrilar == []


# --- panel -------------------------------------------------------------------------------------------

def test_panel_eksikler_listesi_sil_ve_not_temizle(panel_client, csrf, session, sehit_ekle):
    eksik = sehit_ekle(ad="Eksik", soyad="Kayıt", sehadet_tarihi=date(2026, 2, 2))
    notlu = sehit_ekle(ad="Notlu", soyad="Kayıt", gorev="Er", kurum="KKK", sehadet_yeri="Van", sehadet_olayi="x",
                       sehadet_tarihi=date(2026, 2, 3), inceleme_notu="Şehadet tarihi kayıtta 03.02.2026, haberde 04.02.2026.")
    sehit_ekle(ad="Eski", soyad="Yıl", sehadet_tarihi=date(2016, 2, 2))
    session.add(Bildirim(sehit_id=eksik.id, mesaj="hata var"))
    session.commit()
    t = panel_client.get("/panel/eksikler?yil=2026").text
    assert "Eksik KAYIT" in t and "Notlu KAYIT" in t and "Eski YIL" not in t
    assert "Rütbe / görev" in t and "haberde 04.02.2026" in t
    assert "Notlu KAYIT" not in panel_client.get("/panel/eksikler?yil=2026&tur=eksik").text
    assert "Eksik KAYIT" not in panel_client.get("/panel/eksikler?yil=2026&tur=hatali").text

    token = csrf(panel_client)
    y = panel_client.post(f"/panel/sehit/{notlu.id}/not-temizle", data={"csrf": token, "geri": "/panel/eksikler?yil=2026"},
                          follow_redirects=False)
    assert y.status_code == 303 and y.headers["location"] == "/panel/eksikler?yil=2026"
    session.refresh(notlu)
    assert notlu.inceleme_notu is None

    y = panel_client.post(f"/panel/sehit/{eksik.id}/sil", data={"csrf": token, "geri": "https://kotu.example"},
                          follow_redirects=False)
    assert y.headers["location"] == "/panel/eksikler"  # dış adrese dönülmez
    session.expire_all()
    assert session.get(Sehit, eksik.id) is None
    assert session.scalar(select(Bildirim)).sehit_id is None
    assert panel_client.post(f"/panel/sehit/{notlu.id}/sil", data={"csrf": "sahte"}).status_code == 403


def test_duzenlemede_inceleme_notu_kaldirilir(panel_client, csrf, session, sehit_ekle):
    sehit = sehit_ekle(ad="Ali", soyad="Kaya", sehadet_tarihi=date(2026, 2, 3), inceleme_notu="çelişki")
    sayfa = panel_client.get(f"/panel/sehit/{sehit.id}").text
    assert "İnceleme notu" in sayfa and 'name="notu_kaldir" checked' in sayfa
    panel_client.post(f"/panel/sehit/{sehit.id}", data={
        "csrf": csrf(panel_client), "ad": "Ali", "soyad": "Kaya", "tarih_hassasiyeti": "tam",
        "sehadet_tarihi": "2026-02-04", "kategori": "asker", "notu_kaldir": "on"})
    session.refresh(sehit)
    assert sehit.inceleme_notu is None and sehit.sehadet_tarihi == date(2026, 2, 4)


# --- komut satırı -----------------------------------------------------------------------------------

def _anahtarsiz(monkeypatch):
    from app.config import get_settings

    for k in ("NVIDIA_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY",
              "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    for k in ("nvidia_api_key", "openai_api_key", "gemini_api_key", "anthropic_api_key"):
        monkeypatch.setattr(get_settings(), k, "")
    return get_settings()


def test_cli_anahtar_yoksa_ve_gecersiz_secimde_hata(monkeypatch, capsys):
    from app import cli

    _anahtarsiz(monkeypatch)
    assert cli.main(["yil-tamamla", "2026"]) == 1
    assert "en az birini" in capsys.readouterr().err
    assert cli.main(["yil-tamamla", "2026", "--saglayici", "openai"]) == 1
    assert "OPENAI_API_KEY" in capsys.readouterr().err
    assert cli.main(["yil-tamamla", "2026", "--model", "x"]) == 2
    assert cli.main(["yil-tamamla", "1500"]) == 2


def test_saglayici_secimi_ve_otomatik_sira(monkeypatch):
    ayar = _anahtarsiz(monkeypatch)
    monkeypatch.setattr(ayar, "openai_api_key", "sk-o")
    monkeypatch.setattr(ayar, "nvidia_api_key", "nvapi-x")
    monkeypatch.setattr(ayar, "analiz_sirasi", ["nvidia", "openai", "gemini", "claude"])
    assert [a.ad for a in yt.saglayicilari_kur(ayar)] == ["nvidia", "openai"]
    (o,) = yt.saglayicilari_kur(ayar, "openai", "gpt-5-mini")
    assert o.model == "gpt-5-mini" and o.sema is yt.ArsivAnalizi and o.sistem_istemi == yt.ARSIV_ISTEMI
    (n,) = yt.saglayicilari_kur(ayar, "nvidia", "z-ai/glm-5.3-flash")
    assert n.modeller == ["z-ai/glm-5.3-flash"]
    assert yt.saglayicilari_kur(ayar, "gemini") == []


class _Saglayici:
    def __init__(self, ad, *cevaplar):
        self.ad, self.model, self.cevaplar, self.cagri = ad, "m", list(cevaplar), 0

    def analiz_et(self, **_):
        self.cagri += 1
        c = self.cevaplar.pop(0)
        if isinstance(c, Exception):
            raise c
        return c


def test_sirali_analizci_kalici_hatada_siradakine_gecer_ve_birakir():
    from app.analiz import SaglayiciHizSiniri

    nvidia = _Saglayici("nvidia", SaglayiciTukendi("model yok"))
    openai_ = _Saglayici("openai", _analiz(), SaglayiciGecici("503"), _analiz())
    mesajlar = []
    z = yt.SiraliAnalizci([nvidia, openai_], yaz=mesajlar.append)
    kw = dict(baslik="b", govde="g", yayin=None)
    assert z.analiz_et(**kw) == _analiz() and z.son_kullanilan == "openai"
    assert [a.ad for a in z.etkin] == ["openai"] and "NVIDIA kullanılamıyor" in mesajlar[0]
    with pytest.raises(SaglayiciGecici):
        z.analiz_et(**kw)
    assert z.analiz_et(**kw) == _analiz() and nvidia.cagri == 1  # bırakılan sağlayıcı bir daha denenmez
    z = yt.SiraliAnalizci([_Saglayici("a", SaglayiciGecici("x")), _Saglayici("b", SaglayiciHizSiniri("429"))])
    with pytest.raises(SaglayiciHizSiniri):  # hız sınırı varsa o yükseltilir (uzun bekleme)
        z.analiz_et(**kw)
    with pytest.raises(SaglayiciTukendi):
        yt.SiraliAnalizci([_Saglayici("a", SaglayiciTukendi("x"))]).analiz_et(**kw)


def test_hiz_sinirinda_uzun_beklenir_retry_after_uyulur_ve_cagrilar_aralikli(session):
    from app.analiz import SaglayiciHizSiniri

    g = SahteGetirici({SABAH_URL: _makale_html("Şehit", "şehit oldu"), SABAH_URL + "2": _makale_html("Şehit", "şehit")})
    a = SahteAnalizci(SaglayiciHizSiniri("429"), SaglayiciHizSiniri("429", bekle=90), _analiz(_kisi()), _analiz())
    beklemeler, mesajlar = [], []
    sayac = yt.calistir(session, yil=2026, g=g, analizci=a, kayitlar=False, uyku=beklemeler.append,
                        yaz=mesajlar.append, aralik=3.0,
                        ogeler=lambda: [ArsivOgesi("sabah", "1", SABAH_URL), ArsivOgesi("sabah", "2", SABAH_URL + "2")])
    assert sayac.yeni == 1 and sayac.haber == 2 and not sayac.mesajlar
    hiz = [b for b in beklemeler if b >= 30]
    assert hiz == [30, 90]  # ilk 30 sn, sonra Retry-After (90) uygulanır
    assert all(0 < b <= 3.0 for b in beklemeler if b < 30)  # çağrılar arası aralık
    assert any("istek sınırı" in m for m in mesajlar)


def test_nvidia_istemcisi_sdk_tekrari_kapali():
    from app.analiz_saglayicilari import NvidiaAnalizci

    assert NvidiaAnalizci(["m"], api_anahtari="x").istemci.max_retries == 0


# --- internette kişi araması (1. adım) ------------------------------------------------------------------
from urllib.parse import quote_plus  # noqa: E402

from app.kaynaklar import arama  # noqa: E402

AA_URL = "https://www.aa.com.tr/tr/gundem/sehit-ali-kaya/4100001"


def _bing(sorgu, *ogeler):
    items = "".join(
        f"<item><title>{b}</title><link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;url={quote_plus(u)}"
        f"&amp;mkt=tr-tr</link><description>{o}</description><pubDate>{t}</pubDate>"
        f"<News:Source>AA</News:Source></item>" for b, u, o, t in ogeler)
    xml = f'<?xml version="1.0"?><rss xmlns:News="https://www.bing.com/news/search?q=x" version="2.0"><channel>{items}</channel></rss>'
    return {arama.BING_RSS.format(q=quote_plus(sorgu)): xml}


def _web_makale(baslik, metin, yayin="2026-03-25T10:00:00+03:00"):
    return (f'<html><head><script type="application/ld+json">{{"@type":"NewsArticle","headline":"{baslik}",'
            f'"datePublished":"{yayin}","articleBody":"{metin}"}}</script></head><body></body></html>')


def test_bing_adresi_cozulur_ve_dogrudan_adres_kabul_edilir():
    assert arama.bing_adresi("http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fa.com%2fx&c=1") == "https://a.com/x"
    assert arama.bing_adresi("http://www.bing.com/news/apiclick.aspx?url=javascript%3aalert(1)") is None
    assert arama.bing_adresi("https://b.com/y") == "https://b.com/y"


def test_eksik_kayit_internette_aranir_tum_bos_alanlar_dolar_kaynak_eklenir(session, sehit_ekle):
    sehit = sehit_ekle(ad="Ali", soyad="Kaya", sehadet_tarihi=None, tarih_hassasiyeti="yil", yil=2026,
                       gorev=None, kurum=None, memleket=None)
    sayfalar = {**_bing('"Ali KAYA" şehit',
                        ("Şehit Ali Kaya toprağa verildi", AA_URL, "Ali Kaya şehit oldu", "Wed, 25 Mar 2026 10:00:00 GMT"),
                        ("Başka haber", "https://x.com/y", "Veli Demir", "Wed, 25 Mar 2026 10:00:00 GMT")),
                AA_URL: _web_makale("Şehit Ali Kaya", "Piyade Uzman Çavuş Ali Kaya Çukurca'da şehit oldu.")}
    a = SahteAnalizci(_analiz(_kisi(baba_adi="Hasan", dogum_yili=1999)))
    g = SahteGetirici(sayfalar)
    sayac, mesajlar = _calistir(session, g, a)
    session.refresh(sehit)
    assert sayac.aranan == 1 and sayac.dolduruldu == 1
    assert yt.eksik_alanlar(sehit) == []
    assert (sehit.baba_adi, sehit.dogum_yili, sehit.memleket) == ("Hasan", 1999, "Sivas")
    assert "https://x.com/y" not in g.istenen  # soyadı geçmeyen sonuç okunmaz
    assert "Piyade Uzman Çavuş Ali Kaya" in a.cagrilar[0][1]
    web = [k for k in sehit.kaynaklar if k.kaynak_kodu == yt.WEB_KAYNAK_KODU]
    assert [k.url for k in web] == [AA_URL]
    assert any("dolduruldu" in m for m in mesajlar)


def test_ad_soyadi_tutmayan_kisi_ve_adas_doldurmaz(session, sehit_ekle):
    sehit = sehit_ekle(ad="Ali", soyad="Kaya", sehadet_tarihi=None, tarih_hassasiyeti="yil", yil=2026)
    sayfalar = {**_bing('"Ali KAYA" şehit', ("Şehit Ali Kaya", AA_URL, "Ali Kaya", "Wed, 25 Mar 2026 10:00:00 GMT")),
                AA_URL: _web_makale("Şehit", "Ali Kaya şehit oldu.")}
    # model başka birini döndürdü: hiçbir şey yazılmaz
    sayac, _ = _calistir(session, SahteGetirici(sayfalar), SahteAnalizci(_analiz(_kisi(ad="Veli"))))
    session.refresh(sehit)
    assert sayac.dolduruldu == 0 and sehit.gorev is None and sayac.bulunamadi == 1
    # adaş: aynı ad soyad, başka yılda şehit
    sayac, _ = _calistir(session, SahteGetirici(sayfalar), SahteAnalizci(_analiz(_kisi(sehadet_tarihi="2016-07-15"))),
                         bastan=True)
    session.refresh(sehit)
    assert sehit.gorev is None and "2016 yılında şehit olan biri" in sehit.inceleme_notu


def test_soyadsiz_kayit_aranmaz_isim_eksik_notu_alir(session, sehit_ekle):
    sehit = sehit_ekle(ad="Mehmet", soyad=None, sehadet_tarihi=date(2026, 5, 5))
    a = SahteAnalizci()
    g = SahteGetirici({})
    sayac, _ = _calistir(session, g, a)
    session.refresh(sehit)
    assert sehit.inceleme_notu == yt.ISIM_EKSIK_NOTU and a.cagrilar == [] and g.istenen == []


def test_once_kayitlar_sonra_haberler(session, sehit_ekle):
    sehit_ekle(ad="Ali", soyad="Kaya", sehadet_tarihi=None, tarih_hassasiyeti="yil", yil=2026)
    sayfalar = {**_bing('"Ali KAYA" şehit', ("Şehit Ali Kaya", AA_URL, "Ali Kaya", "Wed, 25 Mar 2026 10:00:00 GMT")),
                AA_URL: _web_makale("Şehit", "Ali Kaya şehit oldu."),
                SABAH_URL: _makale_html("Askeri araç devrildi", "Veli Şahin şehit oldu.")}
    a = SahteAnalizci(_analiz(_kisi()), _analiz(_kisi(ad="Veli", soyad="Şahin")))
    sayac, mesajlar = _calistir(session, SahteGetirici(sayfalar), a, [ArsivOgesi("sabah", "u:1", SABAH_URL)])
    assert "hakkında bulunan haberler" in a.cagrilar[0][0] and a.cagrilar[1][0] == "Askeri araç devrildi"
    assert mesajlar[0].startswith("1/2") and any(m.startswith("2/2") for m in mesajlar)
    assert sayac.yeni == 1 and sayac.dolduruldu == 1
