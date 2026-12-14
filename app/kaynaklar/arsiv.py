"""Haber sitelerinin geçmiş arşivi: bir yılın şehitlik haberlerinin adresleri.

RSS yalnızca son haberleri verir; geçmiş bir yıl için:
- Sabah: aylık site haritası arşivi (`/sitemaparchives/post/YYYY-M.xml` ve devamı `YYYY-M-1.xml`).
  Adreste haberin başlığı (slug) bulunduğu için yalnızca "sehit/sehid/sehadet" geçenler alınır.
- TRT Haber: "şehit" etiketi sayfaları (`/etiket/sehit/sayfa-N/`), yeniden eskiye; sayfadaki tüm
  tarihler istenen yıldan eskiye düşünce durulur.
Hürriyet ve AA'nın geçmiş listeleri betikle (JS/API) yüklendiği için desteklenmez.
"""
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass

from app.kaynaklar import KaynakHatasi
from app.kaynaklar.getirici import Getirici
from app.kaynaklar.haber import HABER_KAYNAKLARI, _DTD, _kimlik, sehit_gecer_mi, siteye_ait_mi

logger = logging.getLogger(__name__)

ARSIV_KAYNAKLARI = ("sabah", "trt")
SABAH_ARSIV = "https://www.sabah.com.tr/sitemaparchives/post/{yil}-{ay}{ek}.xml"
SABAH_EK_PARCA = 5  # bir ay en fazla bu kadar devam dosyasına bölünür (-1, -2, ...)
TRT_ETIKET = "https://www.trthaber.com/etiket/sehit/"
TRT_ETIKET_SAYFA = "https://www.trthaber.com/etiket/sehit/sayfa-{n}/"
TRT_EN_COK_SAYFA = 120
_SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
_TRT_HABER = re.compile(r'href="(https://www\.trthaber\.com/haber/[a-z0-9-]+/[a-z0-9-]+-\d+\.html)"')
_TRT_TARIH = re.compile(r"\b(\d{2})\.(\d{2})\.(20\d{2})\b")


@dataclass(frozen=True)
class ArsivOgesi:
    kaynak_kodu: str
    kimlik: str
    url: str


def _slug_sehit_mi(url: str) -> bool:
    return sehit_gecer_mi(url.rsplit("/", 1)[-1].replace("-", " "))


def sitemap_adresleri(xml: str) -> list[str]:
    """Site haritasındaki <loc> adresleri. DTD içeren belge reddedilir (bkz. rss_ayristir)."""
    xml = xml.lstrip("﻿ \t\r\n")
    if _DTD.search(xml):
        raise KaynakHatasi("site haritası DOCTYPE/ENTITY içeriyor; reddedildi")
    try:
        kok = ET.fromstring(xml)
    except ET.ParseError as hata:
        raise KaynakHatasi(f"site haritası ayrıştırılamadı: {hata}") from hata
    return [(e.text or "").strip() for e in kok.iter(f"{_SITEMAP_NS}loc") if (e.text or "").strip()]


def sabah_yil(g: Getirici, yil: int) -> Iterator[ArsivOgesi]:
    kaynak = HABER_KAYNAKLARI["sabah"]
    goruldu: set[str] = set()
    for ay in range(1, 13):
        for parca in range(SABAH_EK_PARCA + 1):
            url = SABAH_ARSIV.format(yil=yil, ay=ay, ek=f"-{parca}" if parca else "")
            try:
                adresler = sitemap_adresleri(g.metin("sabah", url))
            except KaynakHatasi as hata:
                if getattr(hata, "durum_kodu", None) == 404:
                    break  # bu ayın başka parçası yok (ya da ay henüz gelmedi)
                raise
            for adres in adresler:
                if not (siteye_ait_mi(adres, kaynak) and _slug_sehit_mi(adres)):
                    continue
                kimlik = _kimlik(adres, "")
                if kimlik not in goruldu:
                    goruldu.add(kimlik)
                    yield ArsivOgesi("sabah", kimlik, adres)


def trt_sayfasi(html: str) -> tuple[list[str], list[int]]:
    """Etiket sayfasındaki haber adresleri (sırasıyla, tekil) ve görünen tarihlerin yılları."""
    adresler = list(dict.fromkeys(_TRT_HABER.findall(html)))
    yillar = [int(m[2]) for m in _TRT_TARIH.findall(html)]
    return adresler, yillar


def trt_yil(g: Getirici, yil: int) -> Iterator[ArsivOgesi]:
    goruldu: set[str] = set()
    for n in range(1, TRT_EN_COK_SAYFA + 1):
        url = TRT_ETIKET if n == 1 else TRT_ETIKET_SAYFA.format(n=n)
        adresler, yillar = trt_sayfasi(g.metin("trt", url))
        if not adresler:
            break
        if yillar and max(yillar) < yil:
            break  # bu sayfadaki haberlerin hepsi istenen yıldan eski
        if yillar and min(yillar) > yil:
            continue  # henüz istenen yıla gelinmedi
        for adres in adresler:
            kimlik = _kimlik(adres, "")
            if kimlik not in goruldu:
                goruldu.add(kimlik)
                yield ArsivOgesi("trt", kimlik, adres)  # yılı makalenin kendi tarihi belirler


def yil_ogeleri(g: Getirici, yil: int, kodlar: tuple[str, ...] = ARSIV_KAYNAKLARI) -> Iterator[ArsivOgesi]:
    for kod in kodlar:
        try:
            yield from (sabah_yil if kod == "sabah" else trt_yil)(g, yil)
        except KaynakHatasi as hata:
            logger.warning("%s arşivi okunamadı: %s", kod, hata)
            raise
