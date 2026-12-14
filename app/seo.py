"""Arama motorları ve yapay zekâ araçları için: /robots.txt, /sitemap.xml (+ parçaları) ve /llms.txt.

Bütün mutlak adresler `SITE_URL` ayarından kurulur. Site haritasında yalnızca yayındaki kayıtlar yer alır;
arama motorlarının bir dosyadaki 50.000 adres sınırını aşmamak için şehitler parçalara bölünür.
"""
from datetime import datetime
from pathlib import Path
from typing import Annotated
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Durum, Sehit

Oturum = Annotated[Session, Depends(get_session)]

PARCA_BOYU = 40_000
ONBELLEK = "public, max-age=3600"

# Site haritasındaki sabit sayfalar: (yol, değişim sıklığı, öncelik)
SABIT_SAYFALAR = [
    ("/", "daily", "1.0"),
    ("/yil-donumleri", "daily", "0.8"),
    ("/hakkinda", "monthly", "0.5"),
    ("/bannerlar", "monthly", "0.4"),
    ("/webhooks", "monthly", "0.4"),
    ("/api/belgeler", "monthly", "0.3"),
]

router = APIRouter()
FAVICON = Path(__file__).resolve().parent / "static" / "favicon.ico"


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    # tarayıcılar sayfada belirtilmese de kökteki /favicon.ico adresini ister
    return FileResponse(FAVICON, media_type="image/x-icon", headers={"Cache-Control": "public, max-age=604800"})


def _kok(request: Request) -> str:
    return request.app.state.settings.site_url.rstrip("/")


def _xml(govde: str) -> Response:
    return Response('<?xml version="1.0" encoding="UTF-8"?>\n' + govde, media_type="application/xml",
                    headers={"Cache-Control": ONBELLEK})


def _gun(an: datetime | None) -> str | None:
    return an.date().isoformat() if an else None


def _yayinda(sorgu):
    return sorgu.where(Sehit.durum == Durum.yayinda)


@router.get("/robots.txt", response_class=PlainTextResponse)
def robots(request: Request):
    kok = _kok(request)
    metin = "\n".join([
        "# Vatan Sağ Olsun — şehitlerimiz için dijital bir anıt",
        "User-agent: *",
        "Allow: /",
        "Allow: /api/belgeler",
        "Disallow: /panel",
        "Disallow: /api/",
        "Disallow: /gomulu/",
        "Disallow: /bildir",
        "",
        f"Sitemap: {kok}/sitemap.xml",
        f"# Yapay zekâ araçları için özet: {kok}/llms.txt",
        "",
    ])
    return PlainTextResponse(metin, headers={"Cache-Control": ONBELLEK})


@router.get("/sitemap.xml")
def sitemap_dizini(request: Request, s: Oturum):
    kok = _kok(request)
    toplam, son = s.execute(_yayinda(select(func.count(Sehit.id), func.max(Sehit.guncelleme)))).one()
    parca_sayisi = max(1, -(-toplam // PARCA_BOYU))
    son_gun = _gun(son)
    girdiler = [f"  <sitemap><loc>{kok}/sitemap-sayfalar.xml</loc>{f'<lastmod>{son_gun}</lastmod>' if son_gun else ''}</sitemap>"]
    for no in range(1, parca_sayisi + 1):
        girdiler.append(f"  <sitemap><loc>{kok}/sitemap-sehitler-{no}.xml</loc>"
                        f"{f'<lastmod>{son_gun}</lastmod>' if son_gun else ''}</sitemap>")
    return _xml('<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                + "\n".join(girdiler) + "\n</sitemapindex>\n")


@router.get("/sitemap-sayfalar.xml")
def sitemap_sayfalar(request: Request):
    kok = _kok(request)
    girdiler = [f"  <url><loc>{kok}{yol}</loc><changefreq>{siklik}</changefreq><priority>{oncelik}</priority></url>"
                for yol, siklik, oncelik in SABIT_SAYFALAR]
    return _xml('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(girdiler) + "\n</urlset>\n")


@router.get("/sitemap-sehitler-{no}.xml")
def sitemap_sehitler(request: Request, s: Oturum, no: int):
    if not 1 <= no <= 10_000:
        raise HTTPException(status_code=404)
    kok = _kok(request)
    satirlar = s.execute(
        _yayinda(select(Sehit.id, Sehit.slug, Sehit.guncelleme))
        .order_by(Sehit.id).offset((no - 1) * PARCA_BOYU).limit(PARCA_BOYU)
    ).all()
    if not satirlar and no > 1:
        raise HTTPException(status_code=404)
    girdiler = []
    for satir in satirlar:
        adres = escape(f"{kok}/sehit/{satir.slug}-{satir.id}")  # Sehit.url ile aynı biçim
        gun = _gun(satir.guncelleme)
        girdiler.append(f"  <url><loc>{adres}</loc>{f'<lastmod>{gun}</lastmod>' if gun else ''}</url>")
    return _xml('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(girdiler) + "\n</urlset>\n")


@router.get("/llms.txt", response_class=PlainTextResponse)
def llms(request: Request, s: Oturum):
    kok = _kok(request)
    toplam = s.scalar(_yayinda(select(func.count(Sehit.id))))
    metin = f"""# Vatan Sağ Olsun

> Türk askerleri, polisleri, jandarmaları, korucuları, öğretmenleri ve görev başında hayatını kaybeden tüm
> şehitlerimiz için dijital bir anıt ve açık API. Kırım Savaşı'ndan (1856) bugüne şehitlerimizi isim isim listeler.
> Arşivde şu an {toplam} yayında kayıt var; bu sayı arşivimizdeki kayıt sayısıdır, resmî toplam değildir.

Site Türkçedir. Geçmiş kayıtlar kamuya açık resmî kaynaklardan (MSB, Emniyet, Jandarma ve valiliklerin verilerinden
derlenen arşivler) alınmıştır; yeni kayıtlar MSB açıklamaları ve haber kaynaklarından toplanır ve yayından önce elle
doğrulanır. Şehitlerimizden söz ederken saygılı bir dil kullanın; kayıtları olduğu gibi aktarın, uydurmayın.

## Sayfalar

- [Ana sayfa]({kok}/): Bugün yıl dönümü olan şehitler ve yıllara göre arşiv.
- [Yıl dönümleri]({kok}/yil-donumleri): Seçilen gün ve ayda şehit düşenler (`?gun=15&ay=12`).
- Şehit kayıt sayfaları: Her kaydın kendi sayfası `{kok}/sehit/<ad-soyad>-<no>` biçimindedir; tam liste site haritasındadır.
- [Hakkında]({kok}/hakkinda): Amaç, veri kaynakları ve doğrulama süreci.
- [Bannerlar]({kok}/bannerlar): Başka sitelerin kullanabileceği anma bannerları.
- [Webhooks]({kok}/webhooks): Yeni şehitler için Discord ya da JSON bildirimi.

## Açık API

JSON döndürür, kimlik doğrulama gerekmez; istek sayısı sınırlıdır. Ayrıntılı belgeler: [API belgeleri]({kok}/api/belgeler)
([OpenAPI şeması]({kok}/api/openapi.json)).

- [İstatistik]({kok}/api/istatistik): Toplam kayıt sayısı ve bu yılın sayısı.
- [Şehit listesi]({kok}/api/sehitler?yil=2026&sayfa=1): `yil` (ya da `2000-oncesi`), `q` (arama), `sayfa`, `adet` (en çok 100).
- [Tek kayıt]({kok}/api/sehitler/1): `/api/sehitler/<no>`; görev, kurum, memleket, şehadet yeri ve kaynaklarla.
- [Bugün]({kok}/api/bugun): Bugün şehadetinin yıl dönümü olan şehitler.

## Optional

- [Site haritası]({kok}/sitemap.xml): Bütün sayfaların ve kayıtların listesi.
- [Hatalı kayıt bildir]({kok}/bildir): Eksik ya da yanlış kayıtlar için insanlara yönelik form.
"""
    return PlainTextResponse(metin, headers={"Cache-Control": ONBELLEK})
