"""Onay paneli: giriş, oturum, CSRF, onay iş akışı."""
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

import bcrypt
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from slowapi import Limiter
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app import olaylar, repo, toplu, webhooks, yil_tamamla
from app.analiz import VARSAYILAN_SIRA, analiz_yapilandirildi_mi, park_temizle, saglayici_tablosu
from app.dates import TZ, bugun
from app.db import get_session
from app.kaynaklar import haber
from app.models import Bildirim, Durum, Hassasiyet, Kategori, KaynakDurumu, Sehit, Webhook, WebhookDurumu, WebhookTuru
from app.toplayici import RESMI_KAYNAKLAR, SAYAC_KODU, toplayici_calisiyor_mu, toplayici_kodu
from app.schemas import SehitVeri
from app.statik import statik

GIRIS_ADRESI = "/panel/giris"
BCRYPT_EN_COK_BAYT = 72
GIRIS_SINIRI = "10/minute"
TOPLAYICI_ISI = "toplayici"
VARSAYILAN_SECRET = "degistir"
SECRET_EN_AZ_UZUNLUK = 32
KAYNAK_METIN_UZUNLUGU = 300
YAYINDA_SAYFA_ADEDI = 50
EKSIK_SAYFA_ADEDI = 100
LOG_SAYFA_ADEDI = 100
HEDEF_ID_EN_COK_HANE = 9
INT4_EN_COK = 2_147_483_647  # PostgreSQL int4 sınırı
SAYFA_EN_COK = 1_000_000
SAYISAL_ALANLAR = {"yil": "Yıl", "dogum_yili": "Doğum yılı"}
FORM_ALANLARI = (
    "ad", "soyad", "lakap", "tarih_hassasiyeti", "sehadet_tarihi", "yil", "gorev", "kategori",
    "kurum", "memleket", "baba_adi", "dogum_yili", "donem", "sehadet_yeri", "sehadet_olayi",
    "fotograf_url", "kaynak_kodu",
)

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))
templates.env.globals["statik"] = statik


def guvenli_url(url: str | None) -> str | None:
    """Yalnızca http(s) adresleri bağlantı olur (javascript: vb. elenir)."""
    if not url:
        return None
    url = url.strip()
    ayrik = urlparse(url)
    return url if ayrik.scheme in ("http", "https") and ayrik.netloc else None


def kisalt(metin: str | None) -> str:
    return (metin or "")[:KAYNAK_METIN_UZUNLUGU]


def istanbul_saati(an: datetime) -> str:
    """Saat dilimsiz (SQLite) değerler UTC sayılır; Türkiye saatiyle biçimlenir."""
    if an.tzinfo is None:
        an = an.replace(tzinfo=timezone.utc)
    return an.astimezone(TZ).strftime("%d.%m.%Y %H:%M")


templates.env.filters["istanbul_saati"] = istanbul_saati
templates.env.filters["guvenli_url"] = guvenli_url
templates.env.filters["kisalt"] = kisalt


def sifre_hashle(sifre: str) -> str:
    return bcrypt.hashpw(sifre.encode(), bcrypt.gensalt()).decode()


def sifre_dogru(sifre: str, hash_: str) -> bool:
    ham = sifre.encode()
    if not hash_ or len(ham) > BCRYPT_EN_COK_BAYT:
        return False
    try:
        return bcrypt.checkpw(ham, hash_.encode())  # sabit zamanlı karşılaştırma
    except ValueError:  # bozuk hash
        return False


class GirisGerekli(HTTPException):
    """Oturum yoksa `/panel/giris` adresine 303 yönlendirmesi."""

    def __init__(self) -> None:
        super().__init__(status_code=303, headers={"Location": GIRIS_ADRESI})


def giris_gerekli_isleyici(request: Request, istisna: GirisGerekli) -> RedirectResponse:
    return RedirectResponse(GIRIS_ADRESI, status_code=303)


def secret_zayif_mi(ayarlar) -> bool:
    """Varsayılan ya da kısa SECRET_KEY ile imzalanan oturum çerezi taklit edilebilir."""
    anahtar = ayarlar.secret_key
    return anahtar == VARSAYILAN_SECRET or len(anahtar) < SECRET_EN_AZ_UZUNLUK


def yonetici_gerekli(request: Request) -> str:
    if secret_zayif_mi(request.app.state.settings):
        raise GirisGerekli()  # kapalı durumda hiçbir oturum geçerli sayılmaz
    kullanici = request.session.get("kullanici")
    if not kullanici:
        raise GirisGerekli()
    return kullanici


def csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = request.session["csrf"] = secrets.token_urlsafe(32)
    return token


def csrf_dogrula(request: Request, token: str) -> None:
    beklenen = request.session.get("csrf")
    if not beklenen or not secrets.compare_digest(token.encode(), beklenen.encode()):
        raise HTTPException(status_code=403, detail="CSRF doğrulaması başarısız")


Yonetici = Annotated[str, Depends(yonetici_gerekli)]
Oturum = Annotated[Session, Depends(get_session)]


def form_oku(
    ad: Annotated[str, Form()] = "",
    soyad: Annotated[str, Form()] = "",
    lakap: Annotated[str, Form()] = "",
    tarih_hassasiyeti: Annotated[str, Form()] = "tam",
    sehadet_tarihi: Annotated[str, Form()] = "",
    yil: Annotated[str, Form()] = "",
    gorev: Annotated[str, Form()] = "",
    kategori: Annotated[str, Form()] = "diger",
    kurum: Annotated[str, Form()] = "",
    memleket: Annotated[str, Form()] = "",
    baba_adi: Annotated[str, Form()] = "",
    dogum_yili: Annotated[str, Form()] = "",
    donem: Annotated[str, Form()] = "",
    sehadet_yeri: Annotated[str, Form()] = "",
    sehadet_olayi: Annotated[str, Form()] = "",
    fotograf_url: Annotated[str, Form()] = "",
    kaynak_kodu: Annotated[str, Form()] = "",
    resmi_teyit: Annotated[str | None, Form()] = None,
    isimsiz: Annotated[str | None, Form()] = None,
) -> dict:
    return dict(
        ad=ad, soyad=soyad, lakap=lakap, tarih_hassasiyeti=tarih_hassasiyeti,
        sehadet_tarihi=sehadet_tarihi, yil=yil, gorev=gorev, kategori=kategori, kurum=kurum,
        memleket=memleket, baba_adi=baba_adi, dogum_yili=dogum_yili, donem=donem,
        sehadet_yeri=sehadet_yeri, sehadet_olayi=sehadet_olayi, fotograf_url=fotograf_url,
        kaynak_kodu=kaynak_kodu, resmi_teyit=resmi_teyit is not None, isimsiz=isimsiz is not None,
    )


FormVerisi = Annotated[dict, Depends(form_oku)]


def _bos_none(deger: str | None) -> str | None:
    deger = (deger or "").strip()
    return deger or None


def _hata_metni(hata: ValidationError) -> str:
    mesajlar = []
    for e in hata.errors():
        if e["type"] == "value_error":
            mesajlar.append(str(e["ctx"]["error"]))
        else:
            alan = ".".join(str(k) for k in e["loc"]) or "form"
            mesajlar.append(f"'{alan}' alanı geçersiz veya eksik.")
    return " ".join(mesajlar)


def veri_olustur(ham: dict, varsayilan_kaynak: str | None) -> SehitVeri:
    """Form metinlerinden `SehitVeri` kurar; hatada ValueError (Türkçe mesaj) fırlatır."""
    alanlar: dict = {alan: _bos_none(ham[alan]) for alan in FORM_ALANLARI}
    for alan, etiket in SAYISAL_ALANLAR.items():
        deger = alanlar[alan]
        if deger is not None:
            if not (deger.isascii() and deger.isdigit()) or len(deger) > 4:
                raise ValueError(f"{etiket} dört haneye kadar bir sayı olmalıdır.")
            alanlar[alan] = int(deger)
    tarih = alanlar["sehadet_tarihi"]
    if tarih is not None:
        try:
            if not tarih.isascii():
                raise ValueError
            alanlar["sehadet_tarihi"] = datetime.strptime(tarih, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("Şehadet tarihi YYYY-AA-GG biçiminde olmalıdır.") from None
    alanlar["kaynak_kodu"] = alanlar["kaynak_kodu"] or varsayilan_kaynak
    alanlar["tarih_hassasiyeti"] = alanlar["tarih_hassasiyeti"] or Hassasiyet.tam
    alanlar["kategori"] = alanlar["kategori"] or Kategori.diger
    alanlar["resmi_teyit"] = ham["resmi_teyit"]
    alanlar["isimsiz"] = ham["isimsiz"]
    try:
        return SehitVeri(**alanlar)
    except ValidationError as hata:
        raise ValueError(_hata_metni(hata)) from None


def _form_degerleri(sehit: Sehit | None) -> dict:
    if sehit is None:
        return {"tarih_hassasiyeti": "tam", "kategori": "diger", "resmi_teyit": False,
                "isimsiz": False}
    deger = {a: getattr(sehit, a) for a in FORM_ALANLARI}
    deger["sehadet_tarihi"] = sehit.sehadet_tarihi.isoformat() if sehit.sehadet_tarihi else ""
    deger["tarih_hassasiyeti"] = Hassasiyet(sehit.tarih_hassasiyeti).value
    deger["kategori"] = Kategori(sehit.kategori).value
    deger = {a: ("" if v is None else v) for a, v in deger.items()}
    deger["resmi_teyit"] = sehit.resmi_teyit
    deger["isimsiz"] = sehit.isimsiz
    return deger


def _giris_sayfasi(request: Request, hata: str | None = None, status_code: int = 200):
    return templates.TemplateResponse(
        request, "panel/giris.html", {"hata": hata}, status_code=status_code
    )


def _sehit_getir(s: Session, sehit_id: int) -> Sehit:
    sehit = repo.getir(s, sehit_id, sadece_yayinda=False) if 0 < sehit_id <= INT4_EN_COK else None
    if sehit is None:
        raise HTTPException(status_code=404, detail="Kayıt bulunamadı")
    return sehit


def _toplayici_satir_kodlari(izinler: list[str]) -> list[tuple[str, str]]:
    """(kaynak adı, KaynakDurumu satırı) çiftleri: önce resmî kaynaklar, sonra haber siteleri.

    Yalnızca şu an izinli kaynaklar: kapatılmış bir kaynağın eski hatası uyarı üretmez.
    """
    return [(k, toplayici_kodu(k)) for k in (*RESMI_KAYNAKLAR, *haber.HABER_KAYNAKLARI) if k in izinler]


def _toplayici_hatasi_var_mi(s: Session, izinler: list[str]) -> bool:
    kodlar = [satir for _, satir in _toplayici_satir_kodlari(izinler)]
    return s.scalar(
        select(func.count()).select_from(KaynakDurumu)
        .where(KaynakDurumu.kaynak_kodu.in_(kodlar), KaynakDurumu.son_durum == "hata")
    ) > 0


def _liste_sayfasi(request: Request, kullanici: str, **baglam):
    return templates.TemplateResponse(
        request, "panel/liste.html",
        {"kullanici": kullanici, "csrf": csrf_token(request), **baglam},
    )


def _duzenle_sayfasi(
    request: Request, kullanici: str, sehit: Sehit | None, degerler: dict,
    hata: str | None = None, status_code: int = 200,
):
    return templates.TemplateResponse(
        request, "panel/duzenle.html",
        {
            "kullanici": kullanici, "csrf": csrf_token(request), "sehit": sehit, "mod": None if sehit else "yeni",
            "f": degerler, "hata": hata,
            "kategoriler": list(Kategori), "hassasiyetler": list(Hassasiyet),
        },
        status_code=status_code,
    )


def _geri_adresi(geri: str, varsayilan: str) -> str:
    """Yalnızca panel içi göreli adrese dönülür (açık yönlendirme olmasın)."""
    return geri if geri.startswith("/panel") and not geri.startswith("//") and "\\" not in geri else varsayilan


def _yayina_alindi(request: Request, arka: BackgroundTasks, s: Session, sehit: Sehit) -> None:
    """Yeni şehitse webhook duyurusunu yanıt döndükten sonra arka planda başlatır."""
    if webhooks.duyuru_hazirla(s, sehit, bugun()):
        arka.add_task(webhooks.duyur, request.app.state.session_factory, sehit.id)


_WEBHOOK_SIRASI = (WebhookDurumu.onay_bekliyor, WebhookDurumu.aktif, WebhookDurumu.kapali, WebhookDurumu.reddedildi)


def panel_router_olustur(limiter: Limiter) -> APIRouter:
    # Yönlendirici her uygulama için yeniden kurulur: sınırlayıcı sızmaz (R6).
    router = APIRouter(prefix="/panel")

    @router.get("/giris")
    def giris_formu(request: Request):
        if request.session.get("kullanici") and not secret_zayif_mi(request.app.state.settings):
            return RedirectResponse("/panel", status_code=303)
        return _giris_sayfasi(request)

    @router.post("/giris")
    @limiter.limit(GIRIS_SINIRI)
    def giris(
        request: Request,
        s: Oturum,
        kullanici: Annotated[str, Form()] = "",
        sifre: Annotated[str, Form()] = "",
    ):
        ayarlar = request.app.state.settings  # çağrı anında okunur
        if secret_zayif_mi(ayarlar):
            return _giris_sayfasi(
                request,
                f"Panel kapalı: SECRET_KEY ayarlanmalı (en az {SECRET_EN_AZ_UZUNLUK} karakter, varsayılan olmamalı).",
                401,
            )
        sifre_tamam = sifre_dogru(sifre, ayarlar.admin_sifre_hash)
        kullanici_tamam = secrets.compare_digest(
            kullanici.encode(), ayarlar.admin_kullanici.encode()
        )
        if not (sifre_tamam and kullanici_tamam):
            # şifre hiçbir zaman kaydedilmez; yalnızca denenen kullanıcı adı
            olaylar.kaydet(s, "oturum.basarisiz", "Başarısız giriş denemesi",
                           ayrinti=f"Denenen kullanıcı adı: {kullanici[:100] or '(boş)'}")
            return _giris_sayfasi(request, "Kullanıcı adı veya şifre hatalı", 401)
        request.session.clear()  # oturum sabitlemeye karşı yeni oturum
        request.session["kullanici"] = ayarlar.admin_kullanici
        olaylar.kaydet(s, "oturum.giris", "Panele giriş yapıldı", kullanici=ayarlar.admin_kullanici)
        return RedirectResponse("/panel", status_code=303)

    @router.post("/cikis")
    def cikis(request: Request, kullanici: Yonetici, s: Oturum, csrf: Annotated[str, Form()] = ""):
        csrf_dogrula(request, csrf)
        request.session.clear()
        olaylar.kaydet(s, "oturum.cikis", "Panelden çıkış yapıldı", kullanici=kullanici)
        return RedirectResponse(GIRIS_ADRESI, status_code=303)

    @router.get("")
    def panel(request: Request, kullanici: Yonetici, s: Oturum):
        bekleyenler = list(s.scalars(
            select(Sehit).where(Sehit.durum == Durum.onay_bekliyor)
            .order_by(Sehit.olusturma.desc(), Sehit.id.desc())
        ))
        yeni_bildirim = s.scalar(
            select(func.count(Bildirim.id)).where(Bildirim.kapandi.is_(False))
        )
        return _liste_sayfasi(
            request, kullanici, mod="bekleyen", kayitlar=bekleyenler,
            sonuc=request.session.pop("panel_sonuc", None),
            bekleyen_sayisi=len(bekleyenler), yeni_bildirim=yeni_bildirim, q="",
            toplayici_hatasi=_toplayici_hatasi_var_mi(s, request.app.state.settings.kaynak_izinleri),
        )

    @router.get("/yayinda")
    def yayinda(request: Request, kullanici: Yonetici, s: Oturum, q: str = "", sayfa: int = 1):
        sayfa = min(max(sayfa, 1), SAYFA_EN_COK)
        sonuc = repo.listele(s, q=q or None, sayfa=sayfa, adet=YAYINDA_SAYFA_ADEDI)
        return _liste_sayfasi(
            request, kullanici, mod="yayinda", kayitlar=sonuc.kayitlar, q=q,
            toplam=sonuc.toplam, sayfa=sayfa, adet=YAYINDA_SAYFA_ADEDI,
        )

    @router.get("/sehit/yeni")
    def yeni_formu(request: Request, kullanici: Yonetici):
        return _duzenle_sayfasi(request, kullanici, None, _form_degerleri(None))

    @router.post("/sehit/yeni")
    def yeni_kaydet(
        request: Request, kullanici: Yonetici, s: Oturum, ham: FormVerisi,
        csrf: Annotated[str, Form()] = "",
    ):
        csrf_dogrula(request, csrf)
        try:
            veri = veri_olustur(ham, "panel")
        except ValueError as hata:
            return _duzenle_sayfasi(request, kullanici, None, ham, str(hata), 400)
        sehit = repo.yeni_sehit(s, veri, durum=Durum.onay_bekliyor, elle=True)
        olaylar.kaydet(s, "kayit.ekle", f"Yeni kayıt eklendi: {sehit.gorunen_ad}", kullanici=kullanici,
                       ayrinti="Elle eklendi; onay bekliyor.", hedef=f"/panel/sehit/{sehit.id}")
        return RedirectResponse(f"/panel/sehit/{sehit.id}", status_code=303)

    @router.get("/sehit/{sehit_id:int}")
    def duzenle_formu(request: Request, kullanici: Yonetici, s: Oturum, sehit_id: int):
        sehit = _sehit_getir(s, sehit_id)
        return _duzenle_sayfasi(request, kullanici, sehit, _form_degerleri(sehit))

    @router.post("/sehit/{sehit_id:int}")
    def duzenle_kaydet(
        request: Request, kullanici: Yonetici, s: Oturum, sehit_id: int, ham: FormVerisi,
        arka: BackgroundTasks,
        csrf: Annotated[str, Form()] = "",
        islem: Annotated[str, Form()] = "",
        notu_kaldir: Annotated[str | None, Form()] = None,
    ):
        csrf_dogrula(request, csrf)
        sehit = _sehit_getir(s, sehit_id)
        try:
            veri = veri_olustur(ham, sehit.kaynak_kodu)
        except ValueError as hata:
            return _duzenle_sayfasi(request, kullanici, sehit, ham, str(hata), 400)
        onceki = _form_degerleri(sehit)
        not_vardi = bool(sehit.inceleme_notu)
        if notu_kaldir is not None:
            sehit.inceleme_notu = None
        repo.sehit_guncelle(s, sehit, veri, elle=True)
        farklar = olaylar.degisiklikler(onceki, _form_degerleri(sehit))
        if notu_kaldir is not None and not_vardi:
            farklar.append("İnceleme notu kaldırıldı")
        hedef = f"/panel/sehit/{sehit.id}"
        if farklar:
            olaylar.kaydet(s, "kayit.duzenle", f"Kayıt düzenlendi: {sehit.gorunen_ad}", kullanici=kullanici,
                           ayrinti="\n".join(farklar), hedef=hedef)
        if islem == "onayla":
            repo.durum_degistir(s, sehit, Durum.yayinda)
            olaylar.kaydet(s, "kayit.onay", f"Kayıt onaylandı, yayına alındı: {sehit.gorunen_ad}",
                           kullanici=kullanici, hedef=hedef)
            _yayina_alindi(request, arka, s, sehit)
            return RedirectResponse("/panel", status_code=303)
        return RedirectResponse(f"/panel/sehit/{sehit.id}", status_code=303)

    @router.post("/sehit/{sehit_id:int}/birlestir")
    def birlestir(
        request: Request, kullanici: Yonetici, s: Oturum, sehit_id: int,
        csrf: Annotated[str, Form()] = "",
        hedef_id: Annotated[str, Form()] = "",
    ):
        csrf_dogrula(request, csrf)
        fazla = _sehit_getir(s, sehit_id)
        hedef_id = hedef_id.strip()
        hedef = None
        if hedef_id.isascii() and hedef_id.isdigit() and len(hedef_id) <= HEDEF_ID_EN_COK_HANE:
            hedef = repo.getir(s, int(hedef_id), sadece_yayinda=False)  # 9 hane < int4
        hata = None
        if hedef is None:
            hata = "Hedef kayıt bulunamadı; geçerli bir kayıt numarası girin."
        elif hedef.id == fazla.id:
            hata = "Hedef kayıt, birleştirilen kaydın kendisi olamaz."
        if hata:
            return _duzenle_sayfasi(request, kullanici, fazla, _form_degerleri(fazla), hata, 400)
        fazla_ad, fazla_no = fazla.gorunen_ad, fazla.id
        repo.birlestir(s, hedef, fazla)
        olaylar.kaydet(s, "kayit.birlestir", f"Kayıt birleştirildi: {fazla_ad} → {hedef.gorunen_ad}",
                       kullanici=kullanici, ayrinti=f"#{fazla_no} numaralı kayıt #{hedef.id} numaralı kayda katılıp silindi.",
                       hedef=f"/panel/sehit/{hedef.id}")
        return RedirectResponse(f"/panel/sehit/{hedef.id}", status_code=303)

    @router.get("/eksikler")
    def eksikler(request: Request, kullanici: Yonetici, s: Oturum, yil: str = "", tur: str = "hepsi",
                 sayfa: int = 1):
        yillar = [y for y in s.scalars(select(Sehit.yil).where(Sehit.yil.is_not(None)).distinct()
                                       .order_by(Sehit.yil.desc()))]
        secili = int(yil) if yil.isascii() and yil.isdigit() and len(yil) <= 4 else bugun().year
        tur = tur if tur in ("hepsi", "eksik", "hatali") else "hepsi"
        sayfa = min(max(sayfa, 1), SAYFA_EN_COK)
        kosul = {"eksik": yil_tamamla.eksik_kosulu(), "hatali": Sehit.inceleme_notu.is_not(None),
                 "hepsi": or_(yil_tamamla.eksik_kosulu(), Sehit.inceleme_notu.is_not(None))}[tur]
        sorgu = select(Sehit).where(Sehit.yil == secili, Sehit.durum != Durum.reddedildi, kosul)
        toplam = s.scalar(select(func.count()).select_from(sorgu.subquery()))
        kayitlar = list(s.scalars(
            sorgu.order_by(Sehit.inceleme_notu.is_(None), Sehit.sehadet_tarihi.desc(), Sehit.id.desc())
            .offset((sayfa - 1) * EKSIK_SAYFA_ADEDI).limit(EKSIK_SAYFA_ADEDI)))
        satirlar = [(k, [yil_tamamla.ZORUNLU_ALANLAR[a] for a in yil_tamamla.eksik_alanlar(k)]) for k in kayitlar]
        return templates.TemplateResponse(
            request, "panel/eksikler.html",
            {"kullanici": kullanici, "csrf": csrf_token(request), "mod": "eksik", "satirlar": satirlar,
             "yillar": yillar, "secili_yil": secili, "tur": tur, "toplam": toplam, "sayfa": sayfa,
             "adet": EKSIK_SAYFA_ADEDI, "sonuc": request.session.pop("panel_sonuc", None),
             "geri": str(request.url.path) + (f"?{request.url.query}" if request.url.query else "")},
        )

    @router.post("/sehit/{sehit_id:int}/sil")
    def sehit_sil(request: Request, kullanici: Yonetici, s: Oturum, sehit_id: int,
                  csrf: Annotated[str, Form()] = "", geri: Annotated[str, Form()] = ""):
        csrf_dogrula(request, csrf)
        sehit = _sehit_getir(s, sehit_id)
        ad, no, tarih = sehit.gorunen_ad, sehit.id, sehit.sehadet_tarihi or sehit.yil
        s.execute(update(Bildirim).where(Bildirim.sehit_id == sehit.id).values(sehit_id=None))
        s.delete(sehit)
        s.commit()
        olaylar.kaydet(s, "kayit.sil", f"Kayıt kalıcı olarak silindi: {ad}", kullanici=kullanici,
                       ayrinti=f"Kayıt no: #{no}" + (f" · Tarih: {tarih}" if tarih else ""))
        request.session["panel_sonuc"] = f"{ad} kaydı silindi."
        return RedirectResponse(_geri_adresi(geri, "/panel/eksikler"), status_code=303)

    @router.post("/sehit/{sehit_id:int}/not-temizle")
    def not_temizle(request: Request, kullanici: Yonetici, s: Oturum, sehit_id: int,
                    csrf: Annotated[str, Form()] = "", geri: Annotated[str, Form()] = ""):
        csrf_dogrula(request, csrf)
        sehit = _sehit_getir(s, sehit_id)
        eski_not = sehit.inceleme_notu
        sehit.inceleme_notu = None
        s.commit()
        if eski_not:
            olaylar.kaydet(s, "kayit.not", f"İnceleme notu kaldırıldı (kayıt doğru): {sehit.gorunen_ad}",
                           kullanici=kullanici, ayrinti=f"Kaldırılan not: {eski_not}", hedef=f"/panel/sehit/{sehit.id}")
        return RedirectResponse(_geri_adresi(geri, "/panel/eksikler"), status_code=303)

    @router.get("/toplayici")
    def toplayici_durumu(request: Request, kullanici: Yonetici, s: Oturum, basladi: int = 0, calisiyor: int = 0):
        satirlar = {d.kaynak_kodu: d for d in s.scalars(select(KaynakDurumu))}
        ayarlar = request.app.state.settings
        sayac = satirlar.get(SAYAC_KODU)
        gun, _, sayi = ((sayac.imlec if sayac else None) or "").partition(":")
        zamanlayici = request.app.state.zamanlayici
        is_ = zamanlayici.get_job(TOPLAYICI_ISI) if zamanlayici is not None else None
        return templates.TemplateResponse(
            request, "panel/toplayici.html",
            {
                "kullanici": kullanici, "csrf": csrf_token(request), "mod": "toplayici",
                "kaynaklar": [(ad, satirlar.get(satir))
                              for ad, satir in _toplayici_satir_kodlari(ayarlar.kaynak_izinleri)],
                "analiz_sayisi": int(sayi) if gun == bugun().isoformat() and sayi.isdigit() else 0,
                "analiz_siniri": ayarlar.gunluk_analiz_siniri,
                # Anahtarın kendisi şablona hiç verilmez; yalnızca var/yok bilgisi.
                "saglayicilar": saglayici_tablosu(ayarlar, s),
                "api_yapilandirildi": analiz_yapilandirildi_mi(ayarlar),
                "zamanlayici_acik": zamanlayici is not None,
                "sonraki_calisma": getattr(is_, "next_run_time", None),
                "basladi": bool(basladi),
                "calisiyor": bool(calisiyor),
            },
        )

    @router.post("/toplayici/simdi")
    def toplayici_simdi(request: Request, kullanici: Yonetici, s: Oturum, csrf: Annotated[str, Form()] = ""):
        csrf_dogrula(request, csrf)
        zamanlayici = request.app.state.zamanlayici
        is_ = zamanlayici.get_job(TOPLAYICI_ISI) if zamanlayici is not None else None
        if is_ is None:
            return templates.TemplateResponse(
                request, "panel/toplayici_kapali.html",
                {"kullanici": kullanici, "csrf": csrf_token(request), "mod": "toplayici"},
                status_code=409,
            )
        if toplayici_calisiyor_mu(s):  # şimdi tetiklemek, max_instances=1 yüzünden boşa düşerdi
            return RedirectResponse("/panel/toplayici?calisiyor=1", status_code=303)
        is_.modify(next_run_time=datetime.now(zamanlayici.timezone))
        olaylar.kaydet(s, "toplayici.calistir", "Toplayıcı elle başlatıldı", kullanici=kullanici, hedef="/panel/toplayici")
        return RedirectResponse("/panel/toplayici?basladi=1", status_code=303)

    @router.post("/toplayici/saglayici/{ad}/sifirla")
    def saglayici_sifirla(request: Request, kullanici: Yonetici, s: Oturum, ad: str, csrf: Annotated[str, Form()] = ""):
        csrf_dogrula(request, csrf)
        if ad not in VARSAYILAN_SIRA:
            raise HTTPException(status_code=404)
        park_temizle(s, ad)
        olaylar.kaydet(s, "toplayici.saglayici", f"Analiz sağlayıcısı yeniden denemeye açıldı: {ad}",
                       kullanici=kullanici, hedef="/panel/toplayici")
        return RedirectResponse("/panel/toplayici", status_code=303)

    @router.get("/bildirimler")
    def bildirimler(request: Request, kullanici: Yonetici, s: Oturum):
        acik = list(s.scalars(
            select(Bildirim).where(Bildirim.kapandi.is_(False))
            .order_by(Bildirim.tarih.desc(), Bildirim.id.desc())
        ))
        return templates.TemplateResponse(
            request, "panel/bildirimler.html",
            {"kullanici": kullanici, "csrf": csrf_token(request), "bildirimler": acik,
             "mod": "bildirim"},
        )

    @router.post("/bildirimler/{bildirim_id:int}/kapat")
    def bildirim_kapat(
        request: Request, kullanici: Yonetici, s: Oturum, bildirim_id: int,
        csrf: Annotated[str, Form()] = "",
    ):
        csrf_dogrula(request, csrf)
        bildirim = s.get(Bildirim, bildirim_id) if 0 < bildirim_id <= INT4_EN_COK else None
        if bildirim is None:
            raise HTTPException(status_code=404, detail="Bildirim bulunamadı")
        bildirim.kapandi = True
        s.commit()
        olaylar.kaydet(s, "bildirim.kapat", "Hatalı kayıt bildirimi kapatıldı", kullanici=kullanici,
                       ayrinti=f"Bildirim: {bildirim.mesaj}",
                       hedef=f"/panel/sehit/{bildirim.sehit_id}" if bildirim.sehit_id else None)
        return RedirectResponse("/panel/bildirimler", status_code=303)

    @router.post("/toplu-islem")
    def toplu_islem(
        request: Request, kullanici: Yonetici, s: Oturum, arka: BackgroundTasks,
        csrf: Annotated[str, Form()] = "", islem: Annotated[str, Form()] = "",
        id: Annotated[list[int], Form()] = [],  # noqa: B006 - FastAPI form listesi
    ):
        csrf_dogrula(request, csrf)
        hedef = {"onayla": Durum.yayinda, "reddet": Durum.reddedildi}.get(islem)
        if hedef is None:
            raise HTTPException(status_code=400, detail="Geçersiz işlem")
        kimlikler = {i for i in id if 0 < i <= INT4_EN_COK}
        secilenler = list(s.scalars(
            select(Sehit).where(Sehit.id.in_(kimlikler), Sehit.durum == Durum.onay_bekliyor)
        )) if kimlikler else []
        for sehit in secilenler:  # yalnızca hâlâ onay bekleyenler: başka sekmede işlenmiş olan atlanır
            sehit.durum = hedef
            sehit.alanlari_yenile()
        s.commit()
        if hedef == Durum.yayinda:
            for sehit in secilenler:
                _yayina_alindi(request, arka, s, sehit)
        ad = "yayına alındı" if hedef == Durum.yayinda else "reddedildi"
        if secilenler:
            olaylar.kaydet(s, "kayit.toplu", f"Toplu işlem: {len(secilenler)} kayıt {ad}", kullanici=kullanici,
                           ayrinti="\n".join(f"#{k.id} {k.gorunen_ad}" for k in secilenler))
        request.session["panel_sonuc"] = f"{len(secilenler)} kayıt {ad}."
        return RedirectResponse("/panel", status_code=303)

    _DURUM_OLAYLARI = {
        "onayla": ("kayit.onay", "Kayıt onaylandı, yayına alındı"),
        "reddet": ("kayit.ret", "Kayıt reddedildi"),
        "kaldir": ("kayit.kaldir", "Kayıt yayından kaldırıldı"),
    }

    def _durum_rotasi(yol: str, durum: Durum) -> None:
        @router.post(f"/sehit/{{sehit_id:int}}/{yol}", name=yol)
        def _islem(
            request: Request, kullanici: Yonetici, s: Oturum, sehit_id: int, arka: BackgroundTasks,
            csrf: Annotated[str, Form()] = "",
        ):
            csrf_dogrula(request, csrf)
            sehit = _sehit_getir(s, sehit_id)
            repo.durum_degistir(s, sehit, durum)
            tur, baslik = _DURUM_OLAYLARI[yol]
            olaylar.kaydet(s, tur, f"{baslik}: {sehit.gorunen_ad}", kullanici=kullanici, hedef=f"/panel/sehit/{sehit.id}")
            if durum == Durum.yayinda:
                _yayina_alindi(request, arka, s, sehit)
            return RedirectResponse("/panel", status_code=303)

    def _toplu_sayfasi(request: Request, kullanici: str, status_code: int = 200, **baglam):
        return templates.TemplateResponse(
            request, "panel/toplu.html",
            {"kullanici": kullanici, "csrf": csrf_token(request), "mod": "toplu",
             "sutunlar": toplu.SUTUNLAR, "en_cok_mb": toplu.DOSYA_EN_COK_BAYT // (1024 * 1024),
             "en_cok_satir": toplu.SATIR_EN_COK, **baglam},
            status_code=status_code,
        )

    @router.get("/toplu")
    def toplu_formu(request: Request, kullanici: Yonetici):
        return _toplu_sayfasi(request, kullanici)

    @router.get("/toplu/sablon.xlsx")
    def toplu_sablon(_: Yonetici):
        return Response(
            toplu.sablon(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="toplu-sehit-sablonu.xlsx"'},
        )

    @router.post("/toplu")
    def toplu_yukle(
        request: Request, kullanici: Yonetici, s: Oturum, arka: BackgroundTasks,
        dosya: Annotated[UploadFile, File()], csrf: Annotated[str, Form()] = "",
        durum: Annotated[str, Form()] = Durum.onay_bekliyor.value,
    ):
        csrf_dogrula(request, csrf)
        hedef = Durum.yayinda if durum == Durum.yayinda.value else Durum.onay_bekliyor
        veri = dosya.file.read(toplu.DOSYA_EN_COK_BAYT + 1)  # eşzamanlı rota: DB işi olay döngüsünü tıkamaz
        try:
            satirlar = toplu.oku(veri)
        except toplu.DosyaHatasi as hata:
            return _toplu_sayfasi(request, kullanici, 400, hata=str(hata), durum=hedef.value)
        ozet = toplu.aktar(s, satirlar, durum=hedef)
        olaylar.kaydet(
            s, "kayit.excel", f"Excel'den toplu ekleme: {dosya.filename or 'dosya'}", kullanici=kullanici,
            ayrinti=(f"{ozet.toplam} satır işlendi · {ozet.eklenen} yeni kayıt "
                     f"({'yayına alındı' if hedef == Durum.yayinda else 'onay bekliyor'}) · {ozet.birlesen} birleşti · "
                     f"{ozet.tamamlanan} tamamlandı · {ozet.atlanan} atlandı · {ozet.hatali} hatalı"),
        )
        if hedef == Durum.yayinda:
            for sehit_id in ozet.yeni_kayitlar:
                _yayina_alindi(request, arka, s, s.get(Sehit, sehit_id))
        return _toplu_sayfasi(request, kullanici, ozet=ozet, dosya_adi=dosya.filename, durum=hedef.value)

    @router.get("/webhooklar")
    def webhooklar(request: Request, kullanici: Yonetici, s: Oturum):
        hepsi = list(s.scalars(select(Webhook).order_by(Webhook.olusturma.desc(), Webhook.id.desc())))
        gruplar = [(d, [w for w in hepsi if WebhookDurumu(w.durum) == d]) for d in _WEBHOOK_SIRASI]
        return templates.TemplateResponse(
            request, "panel/webhooklar.html",
            {"kullanici": kullanici, "csrf": csrf_token(request), "mod": "webhook", "gruplar": gruplar,
             "gizli_adres": webhooks.gizli_adres, "sonuc": request.session.pop("webhook_sonuc", None)},
        )

    def _webhook_getir(s: Session, webhook_id: int) -> Webhook:
        webhook = s.get(Webhook, webhook_id) if 0 < webhook_id <= INT4_EN_COK else None
        if webhook is None:
            raise HTTPException(status_code=404, detail="Webhook bulunamadı")
        return webhook

    @router.post("/webhooklar/{webhook_id:int}/onayla")
    def webhook_onayla(request: Request, kullanici: Yonetici, s: Oturum, webhook_id: int, csrf: Annotated[str, Form()] = ""):
        csrf_dogrula(request, csrf)
        webhook = _webhook_getir(s, webhook_id)
        basarili, mesaj = webhooks.onayla(s, webhook)
        metin = "Deneme mesajı gönderildi; webhook aktif." if basarili else f"Deneme mesajı gönderilemedi: {mesaj}"
        olaylar.kaydet(s, "webhook.onay", f"Webhook {'onaylandı, aktif' if basarili else 'onaylanamadı'}: {webhook.ad or 'Adsız'}",
                       kullanici=kullanici, ayrinti=metin, hedef=f"/panel/webhooklar#webhook-{webhook.id}")
        request.session["webhook_sonuc"] = {"metin": metin, "tamam": basarili}
        return RedirectResponse("/panel/webhooklar", status_code=303)

    @router.post("/webhooklar/{webhook_id:int}/ornek")
    def webhook_ornek(
        request: Request, kullanici: Yonetici, s: Oturum, webhook_id: int,
        csrf: Annotated[str, Form()] = "", sehit_id: Annotated[str, Form()] = "",
    ):
        csrf_dogrula(request, csrf)
        webhook = _webhook_getir(s, webhook_id)
        sehit = None
        ham = sehit_id.strip()
        if ham:
            if not (ham.isascii() and ham.isdigit()) or len(ham) > HEDEF_ID_EN_COK_HANE:
                metin, basarili = "Kayıt no bir sayı olmalı.", False
            elif (sehit := repo.getir(s, int(ham), sadece_yayinda=False)) is None:
                metin, basarili = f"{ham} numaralı kayıt bulunamadı.", False
        if not ham or sehit is not None:
            basarili, mesaj = webhooks.ornek_gonder(s, webhook, sehit)
            ad = sehit.gorunen_ad if sehit else "örnek kayıt (Ahmet YILMAZ)"
            metin = (f"Deneme şehit mesajı gönderildi: {ad}." if basarili
                     else f"Deneme şehit mesajı gönderilemedi: {mesaj}")
        olaylar.kaydet(s, "webhook.deneme", f"Webhook'a deneme mesajı: {webhook.ad or 'Adsız'}", kullanici=kullanici,
                       ayrinti=metin, hedef=f"/panel/webhooklar#webhook-{webhook.id}")
        request.session["webhook_sonuc"] = {"metin": metin, "tamam": basarili}
        return RedirectResponse("/panel/webhooklar", status_code=303)

    @router.post("/webhooklar/{webhook_id:int}/discord")
    def webhook_discord(request: Request, kullanici: Yonetici, s: Oturum, webhook_id: int, csrf: Annotated[str, Form()] = ""):
        csrf_dogrula(request, csrf)
        webhook = _webhook_getir(s, webhook_id)
        if webhook.tur != WebhookTuru.discord:
            raise HTTPException(status_code=400, detail="Bu webhook Discord webhook'u değil")
        webhooks.discord_bilgisi_guncelle(s, webhook)  # sonuç (ya da hata) kartta gösterilir
        hata = (webhook.discord_bilgisi or {}).get("hata")
        olaylar.kaydet(s, "webhook.discord", f"Discord sunucu bilgisi yenilendi: {webhook.ad or 'Adsız'}",
                       kullanici=kullanici, ayrinti=f"Hata: {hata}" if hata else None,
                       hedef=f"/panel/webhooklar#webhook-{webhook.id}")
        return RedirectResponse(f"/panel/webhooklar#webhook-{webhook.id}", status_code=303)

    @router.post("/webhooklar/{webhook_id:int}/reddet")
    def webhook_reddet(request: Request, kullanici: Yonetici, s: Oturum, webhook_id: int, csrf: Annotated[str, Form()] = ""):
        csrf_dogrula(request, csrf)
        webhook = _webhook_getir(s, webhook_id)
        aktifti = WebhookDurumu(webhook.durum) == WebhookDurumu.aktif
        webhook.durum = WebhookDurumu.reddedildi
        s.commit()
        olaylar.kaydet(s, "webhook.ret", f"Webhook {'durduruldu' if aktifti else 'reddedildi'}: {webhook.ad or 'Adsız'}",
                       kullanici=kullanici, hedef=f"/panel/webhooklar#webhook-{webhook.id}")
        return RedirectResponse("/panel/webhooklar", status_code=303)

    @router.post("/webhooklar/{webhook_id:int}/sil")
    def webhook_sil(request: Request, kullanici: Yonetici, s: Oturum, webhook_id: int, csrf: Annotated[str, Form()] = ""):
        csrf_dogrula(request, csrf)
        webhook = _webhook_getir(s, webhook_id)
        ad, tur = webhook.ad or "Adsız", "Discord" if webhook.tur == WebhookTuru.discord else "JSON"
        s.delete(webhook)
        s.commit()
        olaylar.kaydet(s, "webhook.sil", f"Webhook silindi: {ad}", kullanici=kullanici, ayrinti=f"Tür: {tur}")
        return RedirectResponse("/panel/webhooklar", status_code=303)

    @router.get("/loglar")
    def loglar(request: Request, kullanici: Yonetici, s: Oturum, grup: str = "", q: str = "", sayfa: int = 1):
        sayfa = min(max(sayfa, 1), SAYFA_EN_COK)
        grup = grup if grup in olaylar.GRUPLAR else ""
        q = q.strip()[:100]
        sonuc = olaylar.listele(s, grup_kodu=grup, q=q, sayfa=sayfa, adet=LOG_SAYFA_ADEDI)
        gunler: list[tuple[str, list]] = []
        for olay in sonuc.olaylar:
            an = olay.zaman if olay.zaman.tzinfo else olay.zaman.replace(tzinfo=timezone.utc)
            an = an.astimezone(TZ)
            gun = f"{an.day} {olaylar.AYLAR[an.month - 1]} {an.year}"
            if not gunler or gunler[-1][0] != gun:
                gunler.append((gun, []))
            gunler[-1][1].append((an.strftime("%H:%M"), olaylar.grup(olay.tur), olay))
        return templates.TemplateResponse(
            request, "panel/loglar.html",
            {"kullanici": kullanici, "csrf": csrf_token(request), "mod": "log", "gunler": gunler,
             "gruplar": olaylar.GRUPLAR, "grup": grup, "q": q, "toplam": sonuc.toplam, "sayfa": sayfa,
             "adet": LOG_SAYFA_ADEDI},
        )

    _durum_rotasi("onayla", Durum.yayinda)
    _durum_rotasi("reddet", Durum.reddedildi)
    _durum_rotasi("kaldir", Durum.reddedildi)

    return router
