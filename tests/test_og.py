"""Meta etiketleri (SEO, Open Graph, Twitter), JSON-LD ve paylaşım görselleri."""
import io
import json
import re
from datetime import date

import pytest
from PIL import Image


@pytest.fixture
def site_adresi(app, monkeypatch):
    monkeypatch.setattr(app.state.settings, "site_url", "https://ornek.org")
    return "https://ornek.org"


def _meta(h: str, ad: str) -> str | None:
    m = re.search(rf'<meta (?:property|name)="{re.escape(ad)}" content="([^"]*)"', h)
    return m.group(1) if m else None


def _jsonld(h: str) -> list[dict]:
    return [json.loads(j) for j in re.findall(r'<script type="application/ld\+json">(.*?)</script>', h, re.S)]


def test_ana_sayfa_meta_ve_website_jsonld(client, site_adresi):
    h = client.get("/", params={"yil": "2020"}).text
    assert '<link rel="canonical" href="https://ornek.org/">' in h  # süzgeçli görünümler ana sayfaya işaret eder
    assert _meta(h, "og:image") == "https://ornek.org/og/sayfa/ana.jpg" and _meta(h, "og:type") == "website"
    assert _meta(h, "twitter:card") == "summary_large_image" and _meta(h, "og:locale") == "tr_TR"
    assert "dijital anıt" in _meta(h, "description")
    veri = _jsonld(h)[0]["@graph"]
    site = next(g for g in veri if g["@type"] == "WebSite")
    assert site["potentialAction"]["target"]["urlTemplate"] == "https://ornek.org/?yil=tumu&q={search_term_string}"
    kurum = next(g for g in veri if g["@type"] == "Organization")
    assert "https://github.com/vezironi/vatansagolsun.com.tr" in kurum["sameAs"] and "" not in kurum["sameAs"]
    assert 'rel="icon" href="/static/ikon/favicon.svg"' in h and 'rel="manifest"' in h


def test_sehit_sayfasi_meta_ve_kisi_jsonld(client, sehit_ekle, site_adresi):
    s = sehit_ekle(ad="Ali", soyad="Kaya", gorev="Er", kurum="Kara Kuvvetleri", memleket="Sivas",
                   sehadet_yeri="Hakkâri", sehadet_tarihi=date(2016, 2, 2))
    h = client.get(s.url).text
    assert "<title>Ali KAYA, Er — Vatan Sağ Olsun</title>" in h
    assert f'<link rel="canonical" href="https://ornek.org{s.url}">' in h
    assert _meta(h, "og:title") == "Şehidimiz Ali KAYA" and _meta(h, "og:type") == "profile"
    assert _meta(h, "og:image").startswith(f"https://ornek.org/og/sehit/{s.id}.jpg?v=")
    aciklama = _meta(h, "description")
    assert "Şehadet tarihi: 2 Şubat 2016." in aciklama and "Şehadet yeri: Hakkâri." in aciklama and "Memleketi: Sivas." in aciklama
    kisi, yol = _jsonld(h)[0]["@graph"]
    assert kisi["@type"] == "Person" and kisi["name"] == "Ali KAYA" and kisi["deathDate"] == "2016-02-02"
    assert kisi["deathPlace"]["name"] == "Hakkâri" and kisi["memberOf"]["name"] == "Kara Kuvvetleri" and kisi["jobTitle"] == "Er"
    assert [o["name"] for o in yol["itemListElement"]] == ["Ana Sayfa", "2016", "Ali KAYA"]


def test_jsonld_kacisli(client, sehit_ekle):
    s = sehit_ekle(ad="X</script><script>alert(1)", soyad="Y")
    h = client.get(s.url).text
    betik = h[h.index('<script type="application/ld+json">'):]
    assert "</script><script>alert" not in betik.split("</script>", 1)[0]
    assert _jsonld(h)  # yine de geçerli JSON


def test_sayfa_ozel_gorseller_ve_noindex(client):
    for yol, gorsel in (("/yil-donumleri", "yil-donumleri"), ("/hakkinda", "hakkinda"), ("/bannerlar", "bannerlar"),
                        ("/webhooks", "webhooks")):
        h = client.get(yol).text
        assert _meta(h, "og:image").endswith(f"/og/sayfa/{gorsel}.jpg"), yol
        assert "— Vatan Sağ Olsun</title>" in h, yol
    assert _meta(client.get("/bildir").text, "robots") == "noindex, follow"
    assert _meta(client.get("/hakkinda").text, "robots").startswith("index, follow")


def test_og_gorselleri(client, sehit_ekle):
    s = sehit_ekle(ad="Kâmil", soyad="Şahin", gorev="Polis Memuru", sehadet_tarihi=date(2016, 2, 2))
    for yol in ("/og/sayfa/ana.jpg", "/og/sayfa/yil-donumleri.jpg", f"/og/sehit/{s.id}.jpg"):
        r = client.get(yol)
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg", yol
        assert "max-age" in r.headers["cache-control"]
        assert Image.open(io.BytesIO(r.content)).size == (1200, 630), yol
    gizli = sehit_ekle(ad="Gizli", soyad="Kayit", durum="onay_bekliyor")
    assert client.get(f"/og/sehit/{gizli.id}.jpg").status_code == 404  # yalnızca yayındakiler
    assert client.get("/og/sehit/abc.jpg").status_code == 404
    assert client.get("/og/sayfa/yok.jpg").status_code == 404


def test_favicon(client):
    r = client.get("/favicon.ico")
    assert r.status_code == 200 and r.headers["content-type"] == "image/x-icon"
