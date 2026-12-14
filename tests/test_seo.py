"""robots.txt, sitemap.xml ve llms.txt."""
from datetime import date

import pytest

from app import seo


@pytest.fixture
def site_adresi(app, monkeypatch):
    monkeypatch.setattr(app.state.settings, "site_url", "https://ornek.org/")
    return "https://ornek.org"


def test_robots(client, site_adresi):
    r = client.get("/robots.txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    t = r.text
    assert "User-agent: *" in t and "Disallow: /panel" in t and "Disallow: /api/" in t and "Allow: /api/belgeler" in t
    assert f"Sitemap: {site_adresi}/sitemap.xml" in t and f"{site_adresi}/llms.txt" in t


def test_sitemap_dizini_ve_sayfalar(client, sehit_ekle, site_adresi):
    sehit_ekle(ad="Ali", soyad="Kaya", sehadet_tarihi=date(2016, 2, 2))
    r = client.get("/sitemap.xml")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    assert "<sitemapindex" in r.text and f"<loc>{site_adresi}/sitemap-sayfalar.xml</loc>" in r.text
    assert f"<loc>{site_adresi}/sitemap-sehitler-1.xml</loc>" in r.text and "<lastmod>" in r.text
    t = client.get("/sitemap-sayfalar.xml").text
    assert f"<loc>{site_adresi}/</loc>" in t and f"<loc>{site_adresi}/yil-donumleri</loc>" in t
    assert "/panel" not in t


def test_sitemap_sehitler_yalnizca_yayindakiler(client, sehit_ekle, site_adresi):
    a = sehit_ekle(ad="Ali", soyad="Kaya", sehadet_tarihi=date(2016, 2, 2))
    b = sehit_ekle(ad="Gizli", soyad="Kayit", durum="onay_bekliyor")
    t = client.get("/sitemap-sehitler-1.xml").text
    assert f"<loc>{site_adresi}{a.url}</loc>" in t and b.url not in t
    assert client.get(a.url).status_code == 200  # haritadaki adres gerçekten açılıyor
    assert client.get("/sitemap-sehitler-2.xml").status_code == 404
    assert client.get("/sitemap-sehitler-0.xml").status_code == 404


def test_sitemap_parcalara_bolunur(client, sehit_ekle, monkeypatch):
    monkeypatch.setattr(seo, "PARCA_BOYU", 2)
    for i in range(5):
        sehit_ekle(ad=f"Kişi{i}", soyad="Deneme", sehadet_tarihi=date(2016, 2, i + 1))
    t = client.get("/sitemap.xml").text
    assert "sitemap-sehitler-3.xml" in t and "sitemap-sehitler-4.xml" not in t
    assert client.get("/sitemap-sehitler-3.xml").text.count("<url>") == 1


def test_llms_txt(client, sehit_ekle, site_adresi):
    sehit_ekle()
    r = client.get("/llms.txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    t = r.text
    assert t.startswith("# Vatan Sağ Olsun") and "\n> " in t and "resmî toplam değildir" in t
    assert f"[API belgeleri]({site_adresi}/api/belgeler)" in t and f"({site_adresi}/api/bugun)" in t
    assert "1 yayında kayıt" in t and "## Optional" in t
