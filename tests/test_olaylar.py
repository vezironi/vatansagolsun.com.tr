"""İşlem kayıtları (panel → Loglar)."""
from app import olaylar
from app.models import Olay


def _form(csrf_degeri, **ek):
    form = {"csrf": csrf_degeri, "ad": "mehmet", "soyad": "kaya", "kategori": "polis",
            "tarih_hassasiyeti": "tam", "sehadet_tarihi": "2026-10-20", "kaynak_kodu": "haber"}
    form.update(ek)
    return form


def _turler(session) -> list[str]:
    return [o.tur for o in session.query(Olay).order_by(Olay.id)]


def test_degisiklik_ozeti():
    satirlar = olaylar.degisiklikler(
        {"gorev": "Er", "kurum": "", "resmi_teyit": False, "ad": "Ali"},
        {"gorev": "Uzman Çavuş", "kurum": "Jandarma", "resmi_teyit": True, "ad": "Ali"},
    )
    assert satirlar == ["Görev: “Er” → “Uzman Çavuş”", "Kurum: boş → “Jandarma”", "Resmî teyit: hayır → evet"]
    assert olaylar.degisiklikler({"ad": "Ali"}, {"ad": " Ali "}) == []


def test_giris_basarili_ve_basarisiz_kaydedilir_sifre_kaydedilmez(app, ayarli_sifre, client, session):
    client.post("/panel/giris", data={"kullanici": "kotu", "sifre": "gizli-sifre-123"})
    client.post("/panel/giris", data={"kullanici": "admin", "sifre": "test-sifre"})
    kayitlar = session.query(Olay).order_by(Olay.id).all()
    assert [k.tur for k in kayitlar] == ["oturum.basarisiz", "oturum.giris"]
    assert "kotu" in kayitlar[0].ayrinti and kayitlar[1].kullanici == "admin"
    assert all("gizli-sifre" not in (k.ayrinti or "") + k.baslik for k in kayitlar)


def test_duzenleme_alan_farklari_ve_onay(panel_client, csrf, sehit_ekle, session):
    s = sehit_ekle(ad="Mehmet", soyad="Kaya", gorev="Er", durum="onay_bekliyor")
    panel_client.post(f"/panel/sehit/{s.id}", data=_form(csrf(panel_client), gorev="Uzman Çavuş", islem="onayla"))
    duzenle = session.query(Olay).filter_by(tur="kayit.duzenle").one()
    assert duzenle.kullanici == "admin" and duzenle.hedef == f"/panel/sehit/{s.id}"
    assert "Görev: “Er” → “Uzman Çavuş”" in duzenle.ayrinti
    assert session.query(Olay).filter_by(tur="kayit.onay").count() == 1


def test_degisiklik_yoksa_duzenleme_kaydi_yok(panel_client, csrf, sehit_ekle, session):
    s = sehit_ekle(ad="Mehmet", soyad="Kaya", gorev="Er", kategori="polis", sehadet_tarihi=None,
                   tarih_hassasiyeti="yil", yil=2020, durum="onay_bekliyor", kaynak_kodu="haber")
    form = _form(csrf(panel_client), gorev="Er", tarih_hassasiyeti="yil", sehadet_tarihi="", yil="2020")
    panel_client.post(f"/panel/sehit/{s.id}", data=form)
    assert session.query(Olay).filter_by(tur="kayit.duzenle").count() == 0


def test_durum_sil_ve_webhook_islemleri_kaydedilir(panel_client, csrf, sehit_ekle, session):
    a = sehit_ekle(durum="onay_bekliyor")
    b = sehit_ekle(ad="Silinecek", soyad="Duman")
    jeton = csrf(panel_client)
    panel_client.post(f"/panel/sehit/{a.id}/reddet", data={"csrf": jeton})
    panel_client.post(f"/panel/sehit/{b.id}/sil", data={"csrf": jeton})
    turler = _turler(session)
    assert "kayit.ret" in turler and "kayit.sil" in turler
    sil = session.query(Olay).filter_by(tur="kayit.sil").one()
    assert "Silinecek DUMAN" in sil.baslik and f"#{b.id}" in sil.ayrinti


def test_site_bildirimi_ve_loglar_sayfasi(panel_client, client, sehit_ekle, session):
    s = sehit_ekle(ad="Ali", soyad="Kaya")
    client.post("/bildir", data={"mesaj": "Tarih yanlış", "sehit": str(s.id)})
    olay = session.query(Olay).filter_by(tur="bildirim.yeni").one()
    assert olay.kaynak == "site" and olay.kullanici is None and olay.ayrinti == "Tarih yanlış"

    h = panel_client.get("/panel/loglar").text
    assert "Loglar" in h and "Yeni hatalı kayıt bildirimi: Ali KAYA" in h and "Ziyaretçi · site" in h
    assert 'href="/panel/loglar"' in h  # menüde sekme
    h = panel_client.get("/panel/loglar", params={"grup": "webhook"}).text
    assert "Yeni hatalı kayıt bildirimi" not in h
    h = panel_client.get("/panel/loglar", params={"q": "Tarih yanlış"}).text
    assert "Yeni hatalı kayıt bildirimi" in h


def test_loglar_giris_ister(client):
    r = client.get("/panel/loglar", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/panel/giris"
