"""Paylaşım görselleri (Open Graph, 1200×630 JPEG): ana sayfa, şehit kayıtları ve diğer sayfalar için.

Görseller istek anında Pillow ile çizilir ve bellekte önbelleğe alınır. Şehit görsellerinde kaynak sitedeki fotoğraf
kullanılmaz (sunucunun başka sitelerden resim indirmesi yavaş ve güvensiz olurdu); yerine ay yıldız çizilir.
Yazı tipleri (Cormorant Garamond, Inter) app/fontlar/ altındadır, SIL Open Font License 1.1 ile dağıtılır.
"""
import io
import math
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from sqlalchemy.orm import Session

from app import repo
from app.dates import bugun
from app.db import get_session

Oturum = Annotated[Session, Depends(get_session)]

EN, BOY = 1200, 630
ZEMIN = (12, 12, 12)
METIN = (243, 239, 230)
SOLUK = (169, 165, 156)
ALTIN = (201, 164, 92)
KOK = Path(__file__).resolve().parent
FONT_DIZINI = KOK / "fontlar"
KAPAK = KOK / "static" / "kapak.jpg"
ONBELLEK_BOYU = 512
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]

# Ana sayfa dışındaki sayfalar: (üst etiket, başlık, alt yazı)
SAYFALAR = {
    "yil-donumleri": ("YIL DÖNÜMLERİ", "Yıl Dönümleri", "Her gün, o tarihte şehit düşen kahramanlarımızı anıyoruz."),
    "hakkinda": ("HAKKINDA", "Bir isim, bir hayat, bir vatan.", "Hiçbir isim bir rakama dönüşmesin diye."),
    "bannerlar": ("BANNERLAR", "Şehitlerimizi sitenizde de anın", "Güncel ve sabit anma bannerları; kodu kopyalayıp yapıştırın."),
    "webhooks": ("WEBHOOKS", "Yeni şehitlerimizden haberdar olun", "Discord kanalınıza ya da sunucunuza otomatik bildirim."),
}

# Türk bayrağı oranlarıyla ay yıldız (SVG'deki viewBox: x 225–790, y 200–600)
_DIS = (425, 400, 200)
_IC = (475, 400, 160)
# Yıldız: merkez (683.333, 400), dış yarıçap 100, iç yarıçap 100·0.382; 10 köşeli dolu çokgen
# (beş köşeli yıldızı tek çokgenle çizmek Pillow'da ortayı boş bırakır)
_YILDIZ = [
    (683.333 + (100 if i % 2 == 0 else 38.197) * math.cos(math.pi + i * math.pi / 5),
     400 + (100 if i % 2 == 0 else 38.197) * math.sin(math.pi + i * math.pi / 5))
    for i in range(10)
]


@lru_cache(maxsize=64)
def _font(ad: str, boyut: int, agirlik: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONT_DIZINI / f"{ad}.ttf"), boyut)
    eksenler = [agirlik] if ad == "CormorantGaramond" else [max(14, min(32, boyut)), agirlik]
    font.set_variation_by_axes(eksenler)
    return font


def _serif(boyut: int, agirlik: int = 600) -> ImageFont.FreeTypeFont:
    return _font("CormorantGaramond", boyut, agirlik)


def _sans(boyut: int, agirlik: int = 500) -> ImageFont.FreeTypeFont:
    return _font("Inter", boyut, agirlik)


def _ay_yildiz(resim: Image.Image, x: float, y: float, genislik: float, renk=(255, 255, 255), opaklik: float = 1.0) -> None:
    """(x, y) sol üst köşe; genişlik bayraktaki ay yıldız alanının genişliği."""
    s = genislik / 565
    nokta = lambda px, py: (x + (px - 225) * s, y + (py - 200) * s)  # noqa: E731
    maske = Image.new("L", resim.size, 0)
    ciz = ImageDraw.Draw(maske)
    deger = round(255 * opaklik)
    cx, cy, r = _DIS
    (x0, y0), (x1, y1) = nokta(cx - r, cy - r), nokta(cx + r, cy + r)
    ciz.ellipse((x0, y0, x1, y1), fill=deger)
    cx, cy, r = _IC
    (x0, y0), (x1, y1) = nokta(cx - r, cy - r), nokta(cx + r, cy + r)
    ciz.ellipse((x0, y0, x1, y1), fill=0)
    ciz.polygon([nokta(*p) for p in _YILDIZ], fill=deger)
    resim.paste(Image.new("RGB", resim.size, renk), (0, 0), maske)


def _isilti(resim: Image.Image, merkez: tuple[int, int], yaricap: int, renk, guc: float) -> None:
    """Yumuşak, bulanık renkli bir ışık lekesi (zemine derinlik verir)."""
    katman = Image.new("L", resim.size, 0)
    cx, cy = merkez
    ImageDraw.Draw(katman).ellipse((cx - yaricap, cy - yaricap, cx + yaricap, cy + yaricap), fill=round(255 * guc))
    katman = katman.filter(ImageFilter.GaussianBlur(yaricap // 2))
    resim.paste(Image.new("RGB", resim.size, renk), (0, 0), katman)


def _yaz(ciz: ImageDraw.ImageDraw, xy, metin: str, font: ImageFont.FreeTypeFont, renk) -> None:
    ciz.text(xy, metin, font=font, fill=renk)


def _sar(metin: str, font: ImageFont.FreeTypeFont, genislik: int) -> list[str]:
    satirlar, satir = [], ""
    for kelime in metin.split():
        deneme = f"{satir} {kelime}".strip()
        if font.getlength(deneme) <= genislik or not satir:
            satir = deneme
        else:
            satirlar.append(satir)
            satir = kelime
    if satir:
        satirlar.append(satir)
    return satirlar


def _sigdir(metin: str, font_al, boyutlar: list[int], genislik: int, en_cok_satir: int):
    """Metni en büyük boyutta en fazla `en_cok_satir` satıra sığdırır; sığmazsa son satır kısaltılır."""
    for boyut in boyutlar:
        font = font_al(boyut)
        satirlar = _sar(metin, font, genislik)
        if len(satirlar) <= en_cok_satir:
            return font, satirlar
    satirlar = satirlar[:en_cok_satir]
    son = satirlar[-1]
    while son and font.getlength(son + "…") > genislik:
        son = son[:-1]
    satirlar[-1] = son.rstrip() + "…"
    return font, satirlar


def _aralikli(ciz: ImageDraw.ImageDraw, xy, metin: str, font, renk, aralik: float) -> float:
    """Harf aralıklı yazı (Pillow'da letter-spacing yok); bitiş x'ini döndürür."""
    x, y = xy
    for harf in metin:
        _yaz(ciz, (x, y), harf, font, renk)
        x += font.getlength(harf) + aralik
    return x


def _marka(resim: Image.Image, ciz: ImageDraw.ImageDraw, alan_adi: str) -> None:
    """Alt şerit: solda ay yıldız + VATAN SAĞ OLSUN, sağda alan adı."""
    y = BOY - 92
    _ay_yildiz(resim, 72, y + 4, 62)
    ciz.line((150, y, 150, y + 48), fill=(70, 70, 70), width=2)
    _aralikli(ciz, (170, y - 2), "VATAN SAĞ OLSUN", _serif(30), METIN, 3.2)
    _aralikli(ciz, (171, y + 34), "ŞEHİTLERİMİZİ UNUTMADIK", _sans(13, 500), SOLUK, 2.2)
    if alan_adi:
        font = _sans(22, 500)
        _yaz(ciz, (EN - 72 - font.getlength(alan_adi), y + 14), alan_adi, font, SOLUK)


def _jpg(resim: Image.Image) -> bytes:
    tampon = io.BytesIO()
    resim.save(tampon, "JPEG", quality=88, optimize=True, progressive=True, subsampling=0)
    return tampon.getvalue()


def _koyu_zemin() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    resim = Image.new("RGB", (EN, BOY), ZEMIN)
    _isilti(resim, (120, 40), 420, ALTIN, 0.16)
    _isilti(resim, (EN - 80, BOY - 20), 360, (120, 20, 26), 0.18)
    _ay_yildiz(resim, EN - 520, 120, 600, opaklik=0.05)
    return resim, ImageDraw.Draw(resim)


def ana_sayfa_gorseli(toplam: int, alan_adi: str) -> bytes:
    resim = Image.new("RGB", (EN, BOY), ZEMIN)
    try:
        kapak = Image.open(KAPAK).convert("RGB")
        olcek = max(EN / kapak.width, BOY / kapak.height)
        kapak = kapak.resize((round(kapak.width * olcek), round(kapak.height * olcek)), Image.LANCZOS)
        x = (kapak.width - EN) // 2
        y = round((kapak.height - BOY) * 0.42)
        resim.paste(kapak.crop((x, y, x + EN, y + BOY)))
    except OSError:
        pass
    # okunabilirlik için soldan ve alttan koyulaştırma (iki gradyan toplanır, en çok %93)
    yatay = Image.new("L", (EN, 1))
    yatay.putdata([round(255 * (0.2 + 0.75 * max(0.0, 1 - px / (EN * 0.78)))) for px in range(EN)])
    dikey = Image.new("L", (1, BOY))
    dikey.putdata([round(255 * 0.6 * max(0.0, (py - BOY * 0.55) / (BOY * 0.45))) for py in range(BOY)])
    golge = ImageChops.add(yatay.resize((EN, BOY)), dikey.resize((EN, BOY))).point(lambda v: min(v, 237))
    resim.paste(Image.new("RGB", (EN, BOY), ZEMIN), (0, 0), golge)
    ciz = ImageDraw.Draw(resim)
    baslik = _serif(96)
    _yaz(ciz, (72, 120), "Unutmadık.", baslik, METIN)
    _yaz(ciz, (72, 222), "Unutturmayacağız.", baslik, METIN)
    alt = _sans(26, 400)
    for i, satir in enumerate(_sar("Görev başında hayatını kaybeden kahramanlarımızın hatırasını yaşatıyoruz.", alt, 640)):
        _yaz(ciz, (74, 352 + i * 38), satir, alt, (214, 209, 199))
    if toplam:
        sayi = f"{toplam:,}".replace(",", ".")
        etiket = f"{sayi} arşiv kaydı"
        font = _sans(20, 600)
        ciz.rounded_rectangle((72, 448, 72 + font.getlength(etiket) + 36, 492), radius=22, fill=(30, 26, 20))
        _yaz(ciz, (90, 458), etiket, font, ALTIN)
    _marka(resim, ciz, alan_adi)
    return _jpg(resim)


def sayfa_gorseli(ad: str, alan_adi: str) -> bytes:
    ust, baslik, alt = SAYFALAR[ad]
    resim, ciz = _koyu_zemin()
    _aralikli(ciz, (74, 120), ust, _sans(20, 600), ALTIN, 3.0)
    font, satirlar = _sigdir(baslik, _serif, [92, 84, 76, 68], 900, 2)
    y = 162
    for satir in satirlar:
        _yaz(ciz, (72, y), satir, font, METIN)
        y += round(font.size * 1.05)
    alt_font = _sans(28, 400)
    for satir in _sar(alt, alt_font, 820)[:2]:
        _yaz(ciz, (74, y + 24), satir, alt_font, SOLUK)
        y += 40
    _marka(resim, ciz, alan_adi)
    return _jpg(resim)


def sehit_gorseli(sehit, alan_adi: str, yil: int) -> bytes:
    resim, ciz = _koyu_zemin()
    ust = "ŞEHİDİMİZ"
    if sehit.yil and sehit.ay and sehit.gun and yil > sehit.yil:
        ust = f"ŞEHİDİMİZ · {yil - sehit.yil}. YIL DÖNÜMÜ" if (sehit.ay, sehit.gun) == (bugun().month, bugun().day) else ust
    _aralikli(ciz, (74, 96), ust, _sans(20, 600), ALTIN, 3.0)
    font, satirlar = _sigdir(sehit.gorunen_ad, _serif, [112, 100, 88, 78, 68, 60], 980, 2)
    y = 132
    for satir in satirlar:
        _yaz(ciz, (70, y), satir, font, METIN)
        y += round(font.size * 1.02)
    y += 14
    gorev = " · ".join(p for p in (sehit.gorev, sehit.kurum) if p)
    if gorev:
        gf, gs = _sigdir(gorev, lambda b: _sans(b, 500), [32, 28, 26], 980, 1)
        _yaz(ciz, (74, y), gs[0], gf, (214, 209, 199))
        y += 50
    if sehit.tarih_hassasiyeti == "tam" and sehit.sehadet_tarihi:
        t = sehit.sehadet_tarihi
        tarih = f"{t.day} {AYLAR[t.month - 1]} {t.year}"
    else:
        tarih = str(sehit.yil) if sehit.yil else ""
    bilgi = " · ".join(p for p in (tarih, sehit.sehadet_yeri or sehit.memleket) if p)
    if bilgi:
        bf, bs = _sigdir(bilgi, lambda b: _sans(b, 400), [26, 24, 22], 980, 1)
        _yaz(ciz, (74, y), bs[0], bf, SOLUK)
        y += 46
    _yaz(ciz, (72, min(y + 10, BOY - 160)), "Mekânı cennet olsun.", _serif(40, 500), (190, 160, 105))
    _marka(resim, ciz, alan_adi)
    return _jpg(resim)


# --- yönlendirici ---------------------------------------------------------------------------------

_onbellek: "OrderedDict[tuple, bytes]" = OrderedDict()
_kilit = Lock()


def _onbellekten(anahtar: tuple, uret) -> bytes:
    with _kilit:
        if anahtar in _onbellek:
            _onbellek.move_to_end(anahtar)
            return _onbellek[anahtar]
    veri = uret()
    with _kilit:
        _onbellek[anahtar] = veri
        while len(_onbellek) > ONBELLEK_BOYU:
            _onbellek.popitem(last=False)
    return veri


def _alan_adi(request: Request) -> str:
    return urlparse(request.app.state.settings.site_url).netloc


def _yanit(veri: bytes) -> Response:
    return Response(veri, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


router = APIRouter()


@router.get("/og/sayfa/{ad}.jpg")
def og_sayfa(request: Request, s: Oturum, ad: str):
    alan = _alan_adi(request)
    if ad == "ana":
        toplam = repo.istatistik(s, bugun()).toplam
        return _yanit(_onbellekten(("ana", toplam, alan), lambda: ana_sayfa_gorseli(toplam, alan)))
    if ad not in SAYFALAR:
        raise HTTPException(status_code=404)
    return _yanit(_onbellekten(("sayfa", ad, alan), lambda: sayfa_gorseli(ad, alan)))


@router.get("/og/sehit/{sehit_id}.jpg")
def og_sehit(request: Request, s: Oturum, sehit_id: str):
    no = int(sehit_id) if sehit_id.isascii() and sehit_id.isdigit() and len(sehit_id) <= 9 else None
    sehit = repo.getir(s, no) if no else None  # yalnızca yayındakiler
    if sehit is None:
        raise HTTPException(status_code=404)
    alan, gun = _alan_adi(request), bugun()
    anahtar = ("sehit", sehit.id, sehit.guncelleme.isoformat() if sehit.guncelleme else "", gun.isoformat(), alan)
    return _yanit(_onbellekten(anahtar, lambda: sehit_gorseli(sehit, alan, gun.year)))
