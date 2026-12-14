"""İşlem kayıtları (panelde "Loglar" sekmesi): kim, ne zaman, neyi değiştirdi.

Kayıtlar yalnızca eklenir. Bir kaydın yazılamaması asıl işlemi bozmasın diye `kaydet` hata yutmaz ama
çağıranlar onu işlemin sonunda (asıl değişiklik kaydedildikten sonra) çağırır.
"""
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Olay

BASLIK_EN_COK = 300
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
AYRINTI_EN_COK = 4000
DEGER_EN_COK = 120

# tür öneki → (grup kodu, panelde görünen ad)
GRUPLAR = {
    "kayit": "Kayıtlar",
    "webhook": "Webhooklar",
    "bildirim": "Bildirimler",
    "toplayici": "Toplayıcı",
    "oturum": "Oturum",
}

# Kayıt düzenlemede değişiklik özeti için alan adları
ALAN_ADLARI = {
    "ad": "Ad", "soyad": "Soyad", "lakap": "Lakap", "tarih_hassasiyeti": "Tarih hassasiyeti",
    "sehadet_tarihi": "Şehadet tarihi", "yil": "Yıl", "gorev": "Görev", "kategori": "Kategori",
    "kurum": "Kurum", "memleket": "Memleket", "baba_adi": "Baba adı", "dogum_yili": "Doğum yılı",
    "donem": "Dönem", "sehadet_yeri": "Şehadet yeri", "sehadet_olayi": "Şehadet olayı",
    "fotograf_url": "Fotoğraf adresi", "kaynak_kodu": "Kaynak kodu", "resmi_teyit": "Resmî teyit",
    "isimsiz": "İsimsiz",
}


def _kisalt(metin: str, uzunluk: int) -> str:
    return metin if len(metin) <= uzunluk else metin[: uzunluk - 1] + "…"


def kaydet(
    s: Session, tur: str, baslik: str, *, ayrinti: str | None = None, kullanici: str | None = None,
    kaynak: str = "panel", hedef: str | None = None,
) -> Olay:
    olay = Olay(
        tur=tur, baslik=_kisalt(baslik, BASLIK_EN_COK), kaynak=kaynak, kullanici=kullanici, hedef=hedef,
        ayrinti=_kisalt(ayrinti, AYRINTI_EN_COK) if ayrinti else None,
    )
    s.add(olay)
    s.commit()
    return olay


def _goster(deger) -> str:
    if isinstance(deger, bool):
        return "evet" if deger else "hayır"
    metin = "" if deger is None else str(deger).strip()
    return f"“{_kisalt(metin, DEGER_EN_COK)}”" if metin else "boş"


def degisiklikler(onceki: dict, sonraki: dict) -> list[str]:
    """İki form değeri sözlüğü arasındaki farkları "Görev: “Er” → “Uzman Çavuş”" satırları olarak döndürür."""
    satirlar = []
    for alan, ad in ALAN_ADLARI.items():
        eski, yeni = onceki.get(alan), sonraki.get(alan)
        if (eski if isinstance(eski, bool) else str(eski or "").strip()) == \
           (yeni if isinstance(yeni, bool) else str(yeni or "").strip()):
            continue
        satirlar.append(f"{ad}: {_goster(eski)} → {_goster(yeni)}")
    return satirlar


def grup(tur: str) -> str:
    on = tur.split(".", 1)[0]
    return on if on in GRUPLAR else "kayit"


@dataclass
class Sayfa:
    toplam: int
    olaylar: list[Olay]


def listele(s: Session, *, grup_kodu: str = "", q: str = "", sayfa: int = 1, adet: int = 100) -> Sayfa:
    sorgu = select(Olay)
    if grup_kodu in GRUPLAR:
        sorgu = sorgu.where(Olay.tur.like(f"{grup_kodu}.%"))
    q = q.strip()
    if q:
        desen = f"%{q}%"
        sorgu = sorgu.where(or_(Olay.baslik.ilike(desen), Olay.ayrinti.ilike(desen), Olay.kullanici.ilike(desen)))
    toplam = s.scalar(select(func.count()).select_from(sorgu.subquery()))
    olaylar = list(s.scalars(sorgu.order_by(Olay.zaman.desc(), Olay.id.desc())
                             .offset((max(sayfa, 1) - 1) * adet).limit(adet)))
    return Sayfa(toplam=toplam, olaylar=olaylar)
