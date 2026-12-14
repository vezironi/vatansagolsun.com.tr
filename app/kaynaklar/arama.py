"""Kişi araması: Bing Haberler RSS'i ve herhangi bir haber sitesindeki makalenin metni.

`yil-tamamla` eksik bilgili bir kaydı adıyla arar ("Ad Soyad" şehit). Bing RSS bağlantıları
`apiclick.aspx?...&url=<asıl adres>` biçimindedir; asıl adres doğrudan çözülür (yönlendirme izlenmez).
Makale metni sitenin JSON-LD'sinden (articleBody), yoksa sayfadaki paragraflardan okunur.
"""
import html as html_kod
import json
import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import parse_qs, quote_plus, urlsplit

from selectolax.parser import HTMLParser

from app.kaynaklar import KaynakHatasi
from app.kaynaklar.ayristir import metin_temizle
from app.kaynaklar.getirici import Getirici
from app.kaynaklar.haber import _DTD, _yayin_coz, _yayin_iso

logger = logging.getLogger(__name__)

ARAMA_KODU = "bing"  # Getirici izin kodu: arama motoru
WEB_KODU = "web"  # Getirici izin kodu: aramada çıkan herhangi bir haber sitesi
BING_RSS = "https://www.bing.com/news/search?q={q}&format=rss&setlang=tr&cc=TR"
METIN_SINIRI = 12_000
_MAKALE_TURLERI = {"NewsArticle", "Article", "ReportageNewsArticle", "AnalysisNewsArticle", "BlogPosting"}


@dataclass
class AramaSonucu:
    baslik: str
    url: str
    ozet: str
    kaynak: str
    yayin: datetime | None


@dataclass
class WebMakalesi:
    baslik: str
    metin: str
    yayin: datetime | None


def _http_mi(url: str) -> bool:
    p = urlsplit(url)
    return p.scheme in ("http", "https") and bool(p.hostname)


def bing_adresi(link: str) -> str | None:
    """Bing yönlendirme bağlantısındaki asıl adres; zaten doğrudan adresse kendisi."""
    p = urlsplit(link)
    if (p.hostname or "").endswith("bing.com"):
        hedef = (parse_qs(p.query).get("url") or [""])[0]
        return hedef if _http_mi(hedef) else None
    return link if _http_mi(link) else None


def rss_sonuclari(xml: str) -> list[AramaSonucu]:
    xml = xml.lstrip("﻿ \t\r\n")
    if _DTD.search(xml):
        raise KaynakHatasi("arama RSS'i DOCTYPE/ENTITY içeriyor; reddedildi")
    try:
        kok = ET.fromstring(xml)
    except ET.ParseError as hata:
        raise KaynakHatasi(f"arama RSS'i ayrıştırılamadı: {hata}") from hata
    sonuclar = []
    for oge in kok.iter("item"):
        url = bing_adresi((oge.findtext("link") or "").strip())
        baslik = metin_temizle(html_kod.unescape(oge.findtext("title") or ""))
        if not (url and baslik):
            continue
        kaynak = next((c.text for c in oge if c.tag.endswith("Source") and c.text), "") or urlsplit(url).hostname
        try:
            yayin = _yayin_coz(oge.findtext("pubDate") or "")
        except (TypeError, ValueError):
            yayin = None
        sonuclar.append(AramaSonucu(baslik=baslik, url=url, kaynak=metin_temizle(kaynak or ""),
                                    ozet=metin_temizle(html_kod.unescape(oge.findtext("description") or "")),
                                    yayin=yayin))
    return sonuclar


def haber_ara(g: Getirici, sorgu: str) -> list[AramaSonucu]:
    return rss_sonuclari(g.metin(ARAMA_KODU, BING_RSS.format(q=quote_plus(sorgu))))


def _makale_dugumu(veri: object) -> dict | None:
    if isinstance(veri, list):
        for parca in veri:
            if (bulunan := _makale_dugumu(parca)):
                return bulunan
    elif isinstance(veri, dict):
        tur = veri.get("@type")
        turler = set(tur) if isinstance(tur, list) else {tur}
        if turler & _MAKALE_TURLERI:
            return veri
        return _makale_dugumu(veri.get("@graph"))
    return None


def makale_ayikla(html: str) -> WebMakalesi:
    doc = HTMLParser(html)
    ld: dict = {}
    for dugum in doc.css('script[type="application/ld+json"]'):
        try:
            if (bulunan := _makale_dugumu(json.loads(dugum.text(), strict=False))):
                ld = bulunan
                break
        except ValueError:
            continue

    def ld_metni(anahtar: str) -> str:
        deger = ld.get(anahtar)
        return metin_temizle(html_kod.unescape(deger)) if isinstance(deger, str) else ""

    baslik = ld_metni("headline")
    if not baslik:
        og = doc.css_first('meta[property="og:title"]')
        h1 = doc.css_first("h1")
        baslik = metin_temizle((og.attributes.get("content") if og else None) or (h1.text() if h1 else ""))
    govde = ld_metni("articleBody")
    if len(govde) < 200:
        kap = doc.css_first("article") or doc.body
        paragraflar = [metin_temizle(p.text()) for p in (kap.css("p") if kap else [])]
        govde = "\n\n".join(p for p in paragraflar if len(p) >= 40) or govde
    aciklama = ld_metni("description")
    if aciklama and aciklama not in govde:
        govde = f"{aciklama}\n\n{govde}"
    if not govde:
        raise KaynakHatasi("makale metni bulunamadı")
    return WebMakalesi(baslik=baslik, metin=govde[:METIN_SINIRI], yayin=_yayin_iso(ld.get("datePublished")))


def makale_cek(g: Getirici, url: str) -> WebMakalesi:
    return makale_ayikla(g.metin(WEB_KODU, url))
