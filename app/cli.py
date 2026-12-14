"""Komut satırı araçları: `sifre-olustur`, `ornek-veri`, `aktar`, `aktarim-durumu`, `sehitlerimiz-kontrol`, `topla`,
`yil-tamamla`."""
import argparse
import getpass
import random
import sys
from datetime import date, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app import aktarim, toplayici
from app.analiz import PARK_ONEKI
from app.admin import BCRYPT_EN_COK_BAYT, sifre_hashle
from app.config import get_settings
from app.dates import bugun
from app.db import motor_olustur
from app.kaynaklar import haber
from app.kaynaklar.getirici import Getirici
from app.models import Bildirim, Kaynak, KaynakDurumu, Sehit

ORNEK_KAYNAK = "ornek"
ADLAR = ["Ahmet", "Mehmet", "Mustafa", "Ali", "Hasan", "Hüseyin", "İbrahim", "Ömer", "Yusuf",
         "Murat", "Emre", "Fatih", "Kemal", "Serkan", "Burak", "Cem", "Eren", "Onur", "Işık", "Şaban"]
SOYADLAR = ["Yılmaz", "Kaya", "Demir", "Şahin", "Çelik", "Yıldız", "Öztürk", "Aydın", "Arslan",
            "Doğan", "Kılıç", "Aslan", "Çetin", "Kara", "Koç", "Kurt", "Özdemir", "Işık", "Güneş"]
MEMLEKETLER = ["Ankara", "İstanbul", "İzmir", "Konya", "Trabzon", "Sivas", "Erzurum", "Diyarbakır",
               "Gaziantep", "Kayseri", "Samsun", "Malatya", "Van", "Hatay", "Çorum"]
KATEGORILER = [("asker", "Uzman Çavuş", "Kara Kuvvetleri"), ("asker", "Er", "Kara Kuvvetleri"),
               ("jandarma", "Jandarma Astsubay", "Jandarma"), ("polis", "Polis Memuru", "Emniyet"),
               ("ogretmen", "Öğretmen", "Milli Eğitim"), ("diger", "Güvenlik Korucusu", None)]
ESKI_LAKAPLAR = ["Cevizli Mehmet", "Bayraktar", "Kör Ali", "Seyit Onbaşı", "Hacı Bayram",
                 "Sütçü İmam", "Koca Seyit", "Topçu Ahmet", "Mehmetçik", "Külahlı Ali"]


def _tarih_uret(rng: random.Random, bas: date, son: date) -> date:
    return bas + timedelta(days=rng.randrange((son - bas).days + 1))


def _kayit(rng: random.Random, **alanlar) -> Sehit:
    kategori, gorev, kurum = rng.choice(KATEGORILER)
    veri = dict(
        ad=rng.choice(ADLAR), soyad=rng.choice(SOYADLAR), kategori=kategori, gorev=gorev,
        kurum=kurum, memleket=rng.choice(MEMLEKETLER), kaynak_kodu=ORNEK_KAYNAK,
        durum="yayinda", tarih_hassasiyeti="tam",
    )
    veri.update(alanlar)
    sehit = Sehit(**veri)
    sehit.alanlari_yenile()
    sehit.kaynaklar.append(Kaynak(kaynak_adi="Örnek kaynak", baslik="Örnek veri, gerçek kayıt değildir"))
    return sehit


def ornek_kayitlar(bugun_: date, rng: random.Random | None = None) -> list[Sehit]:
    """Deterministik örnek kayıtlar: 300 yayında, 5 onay bekleyen, 20 eski."""
    rng = rng or random.Random(2026)
    kayitlar: list[Sehit] = []
    # "Bugün" kutusu görünsün: bugünün gün/ayına denk gelen, 2000 sonrası kayıtlar.
    for yil in rng.sample(range(2001, bugun_.year), 6):
        kayitlar.append(_kayit(rng, sehadet_tarihi=date(yil, bugun_.month, bugun_.day)))
    for _ in range(294):
        kayitlar.append(_kayit(rng, sehadet_tarihi=_tarih_uret(rng, date(2000, 1, 1), bugun_)))
    for _ in range(5):
        kayitlar.append(_kayit(
            rng, durum="onay_bekliyor",
            sehadet_tarihi=_tarih_uret(rng, bugun_ - timedelta(days=60), bugun_),
        ))
    # Eski kayıtlar: yalnızca yıl ya da tarih bilinmiyor; soyadsız, lakaplı.
    for i in range(20):
        ortak = dict(soyad=None, lakap=ESKI_LAKAPLAR[i % len(ESKI_LAKAPLAR)], kategori="diger",
                     gorev=None, kurum=None)
        if i % 2 == 0:
            kayitlar.append(_kayit(rng, tarih_hassasiyeti="yil", yil=rng.randrange(1915, 2000), **ortak))
        else:
            kayitlar.append(_kayit(rng, tarih_hassasiyeti="bilinmiyor", **ortak))
    return kayitlar


def ornek_sil(session: Session) -> int:
    sehitler = list(session.scalars(select(Sehit).where(Sehit.kaynak_kodu == ORNEK_KAYNAK)))
    kimlikler = [s.id for s in sehitler]
    if kimlikler:
        session.execute(update(Bildirim).where(Bildirim.sehit_id.in_(kimlikler)).values(sehit_id=None))
    for sehit in sehitler:
        session.delete(sehit)
    session.commit()
    return len(kimlikler)


def ornek_veri(argv: list[str]) -> int:
    ayril = argparse.ArgumentParser(prog="python -m app.cli ornek-veri")
    ayril.add_argument("--sil", action="store_true", help="örnek kayıtları sil")
    ayril.add_argument("--eminim", action="store_true", help="PostgreSQL'e yazmayı onayla")
    secenekler = ayril.parse_args(argv)
    url = get_settings().database_url
    if url.startswith("postgresql") and not secenekler.eminim:
        print("Bu bir PostgreSQL (üretim) veritabanı; örnek veri işlenmedi. "
              "Gerçekten istiyorsanız --eminim ekleyin.", file=sys.stderr)
        return 1
    with sessionmaker(motor_olustur(url))() as session:
        silinen = ornek_sil(session)
        if secenekler.sil:
            print(f"{silinen} örnek kayıt silindi.")
            return 0
        kayitlar = ornek_kayitlar(bugun())
        session.add_all(kayitlar)
        session.commit()
        print(f"{len(kayitlar)} örnek kayıt eklendi ({silinen} eski örnek kayıt değiştirildi).")
    return 0


def sifre_olustur() -> int:
    sifre = getpass.getpass("Yeni yönetici şifresi: ")
    if not sifre:
        print("Şifre boş olamaz.", file=sys.stderr)
        return 1
    if len(sifre.encode()) > BCRYPT_EN_COK_BAYT:
        print(f"Şifre en fazla {BCRYPT_EN_COK_BAYT} bayt olabilir.", file=sys.stderr)
        return 1
    if getpass.getpass("Şifre (tekrar): ") != sifre:
        print("Şifreler uyuşmuyor.", file=sys.stderr)
        return 1
    hash_ = sifre_hashle(sifre)
    print("\n.env dosyasına şu satırı ekleyin (tek tırnaklar dahil, olduğu gibi):\n")
    print(f"ADMIN_SIFRE_HASH='{hash_}'")
    return 0


HEPSI_SIRASI = ["egm", "sg", "sehitlerimiz", "kahramanlar", "temmuz15"]
SAYACLAR = ("eklenen", "birlesen", "atlanan", "hatali")


def _sayilar(d: KaynakDurumu | None) -> dict[str, int]:
    return {alan: (getattr(d, alan) or 0) if d is not None else 0 for alan in SAYACLAR}


def _sayi_metni(sayilar: dict[str, int]) -> str:
    return " ".join(f"{alan}={sayilar[alan]}" for alan in SAYACLAR)


def _imlec_metni(d: KaynakDurumu) -> str | None:
    """Haber imleci (3 günlük kimlik kümesi) kısa özetle yazılır."""
    if d.kaynak_kodu in haber.HABER_KAYNAKLARI:
        imlec = toplayici.HaberImleci.oku(d.imlec)
        return imlec.ozet() if imlec else None
    return d.imlec


def _ozet(kod: str, d: KaynakDurumu) -> str:
    return f"{kod}: {_sayi_metni(_sayilar(d))} durum={d.son_durum} imlec={_imlec_metni(d)}"


def _calisma_ozeti(kod: str, d: KaynakDurumu, onceki: dict[str, int]) -> str:
    """Bu çalışmanın sayıları (öncekinden fark) ve birikmiş toplam ayrı ayrı."""
    toplam = _sayilar(d)
    bu = {alan: toplam[alan] - onceki[alan] for alan in SAYACLAR}
    return (f"{kod}: {_sayi_metni(bu)} (toplam: {_sayi_metni(toplam)}) "
            f"durum={d.son_durum} imlec={d.imlec}")


def aktar(argv: list[str]) -> int:
    ayril = argparse.ArgumentParser(prog="python -m app.cli aktar")
    ayril.add_argument("kaynak", choices=[*HEPSI_SIRASI, "hepsi"])
    ayril.add_argument("--bastan", action="store_true", help="imleci sıfırlayıp baştan başla")
    secenekler = ayril.parse_args(argv)
    kodlar = HEPSI_SIRASI if secenekler.kaynak == "hepsi" else [secenekler.kaynak]
    ayarlar = get_settings()
    izinli = [k for k in kodlar if k in ayarlar.kaynak_izinleri]
    for kod in kodlar:
        if kod not in izinli:
            print(f"{kod}: atlandı: izin yok (KAYNAK_IZINLERI)")
    if not izinli:
        return 0
    hata_var = False
    getirici = Getirici()
    with sessionmaker(motor_olustur(ayarlar.database_url))() as session:
        for kod in izinli:
            onceki = _sayilar(session.get(KaynakDurumu, kod))
            try:
                durum = aktarim.kaynagi_aktar(session, kod, getirici, bastan=secenekler.bastan)
            except KeyboardInterrupt:
                session.rollback()
                print(f"\n{kod}: durduruldu — kaldığı yerden devam için aynı komutu çalıştırın.")
                return 130
            except Exception as hata:  # noqa: BLE001 - diğer kaynaklar yine de çalışsın
                session.rollback()
                print(f"{kod}: beklenmeyen hata: {type(hata).__name__}: {hata}", file=sys.stderr)
                hata_var = True
                continue
            print(_calisma_ozeti(kod, durum, onceki))
            if durum.son_durum == "hata":
                print(f"{kod}: hata: {durum.son_mesaj}", file=sys.stderr)
                hata_var = True
    if hata_var:
        print("Kaldığı yerden devam etmek için aynı komutu tekrar çalıştırın.", file=sys.stderr)
        return 1
    return 0


def sehitlerimiz_kontrol() -> int:
    """12 saatlik kontrolün elle tek çalıştırması."""
    ayarlar = get_settings()
    with sessionmaker(motor_olustur(ayarlar.database_url))() as session:
        durum = aktarim.sehitlerimiz_kontrol(session, Getirici())
        print(f"sehitlerimiz-kontrol: durum={durum.son_durum} imlec={durum.imlec} "
              f"eklenen={durum.eklenen or 0} birlesen={durum.birlesen or 0} hatali={durum.hatali or 0}"
              + (f" mesaj={durum.son_mesaj}" if durum.son_mesaj else ""))
        return 1 if durum.son_durum == "hata" else 0


def aktarim_durumu() -> int:
    with sessionmaker(motor_olustur(get_settings().database_url))() as session:
        tum = list(session.scalars(select(KaynakDurumu).order_by(KaynakDurumu.kaynak_kodu)))
        satirlar = [d for d in tum if d.kaynak_kodu != toplayici.KILIT_KODU
                    and not d.kaynak_kodu.startswith(PARK_ONEKI)]  # dahili: sayaç, kilit, sağlayıcı park satırları
        sayac = next((d for d in tum if d.kaynak_kodu == toplayici.SAYAC_KODU), None)
        if not satirlar:
            print("Henüz aktarım yapılmadı.")
        for d in satirlar:
            print(f"{_ozet(d.kaynak_kodu, d)} tamamlandi={d.tamamlandi} son_calisma={d.son_calisma}"
                  + (f" mesaj={d.son_mesaj}" if d.son_mesaj else ""))
        if sayac is not None:
            gun, _, sayi = (sayac.imlec or "").partition(":")
            print(f"Bugünkü analiz: {int(sayi) if gun == bugun().isoformat() and sayi.isdigit() else 0}")
    return 0


def topla(argv: list[str]) -> int:
    """Toplayıcının tek turu (zamanlayıcının 30 dakikalık işinin elle çalıştırması)."""
    ayril = argparse.ArgumentParser(prog="python -m app.cli topla")
    ayril.add_argument("--kaynak", choices=[*toplayici.RESMI_KAYNAKLAR, *haber.HABER_KAYNAKLARI])
    secenekler = ayril.parse_args(argv)
    fabrika = sessionmaker(motor_olustur(get_settings().database_url))
    with fabrika() as session:
        onceki = {d.kaynak_kodu: _sayilar(d) for d in session.scalars(select(KaynakDurumu))}
    sonuclar = toplayici.toplayici_calistir(
        fabrika, g=Getirici(), kodlar=[secenekler.kaynak] if secenekler.kaynak else None)
    if not sonuclar:  # başka bir tur (zamanlayıcı ya da başka bir `topla`) sürüyor
        print(toplayici.ZATEN_CALISIYOR)
        return 0
    hata_var = False
    for d in sonuclar:
        kod = d.kaynak_kodu.removesuffix("_toplayici")
        toplam = _sayilar(d)
        ilk = onceki.get(d.kaynak_kodu, dict.fromkeys(SAYACLAR, 0))
        bu = {alan: toplam[alan] - ilk[alan] for alan in SAYACLAR}
        print(f"{kod}: {_sayi_metni(bu)} durum={d.son_durum}" + (f" mesaj={d.son_mesaj}" if d.son_mesaj else ""))
        if d.son_durum == "hata":
            print(f"{kod}: hata: {d.son_mesaj}", file=sys.stderr)
            hata_var = True
    return 1 if hata_var else 0


def yil_tamamla(argv: list[str]) -> int:
    """Bir yılın kayıtlarını yapay zekâyla internetten tamamlar, sonra haberlerden eksik şehitleri ekler."""
    from app import yil_tamamla as yt
    from app.kaynaklar import arsiv

    ayril = argparse.ArgumentParser(prog="python -m app.cli yil-tamamla")
    ayril.add_argument("yil", type=int, help="ör. 2026")
    ayril.add_argument("--sadece", choices=["kayit", "haber"],
                       help="yalnızca var olan kayıtları internette arayıp tamamla (1. adım) ya da yalnızca "
                            "haber sitelerinden eksik şehitleri ekle (2. adım)")
    ayril.add_argument("--yayinla", action="store_true",
                       help="haberlerden bulunan yeni kişileri onay beklemeden yayına al")
    ayril.add_argument("--bastan", action="store_true", help="işlenenleri unutup baştan başla")
    ayril.add_argument("--saglayici", choices=["otomatik", *yt.SAGLAYICILAR], default=None,
                       help="yapay zekâ sağlayıcısı (varsayılan YIL_TAMAMLA_SAGLAYICI, o da yoksa otomatik: "
                            "anahtarı olanların hepsi ANALIZ_SIRASI sırasıyla, biri hata verirse sıradaki)")
    ayril.add_argument("--model", default=None,
                       help="seçilen sağlayıcının modeli (ör. gpt-5-mini); verilmezse .env'deki model")
    ayril.add_argument("--en-cok", type=int, default=None, metavar="N", help="en fazla N model çağrısı yap")
    ayril.add_argument("--aralik", type=float, default=yt.VARSAYILAN_ARALIK, metavar="SN",
                       help=f"iki model çağrısı arasında en az SN saniye (varsayılan {yt.VARSAYILAN_ARALIK:g})")
    secenekler = ayril.parse_args(argv)
    if not 1900 <= secenekler.yil <= bugun().year:
        print(f"Geçersiz yıl: {secenekler.yil}", file=sys.stderr)
        return 2
    ayarlar = get_settings()
    secim = secenekler.saglayici or ayarlar.yil_tamamla_saglayici or "otomatik"
    if secim not in ("otomatik", *yt.SAGLAYICILAR):
        print(f"Geçersiz sağlayıcı: {secim}", file=sys.stderr)
        return 2
    if secenekler.model and secim == "otomatik":
        print("--model yalnızca --saglayici ile birlikte kullanılır.", file=sys.stderr)
        return 2
    saglayicilar = yt.saglayicilari_kur(ayarlar, secim, secenekler.model)
    if not saglayicilar:
        anahtarlar = {"openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY", "claude": "ANTHROPIC_API_KEY",
                      "nvidia": "NVIDIA_API_KEY (build.nvidia.com/settings/api-keys)"}
        if secim == "otomatik":
            print("Hiçbir yapay zekâ anahtarı tanımlı değil: .env dosyasına "
                  + ", ".join(anahtarlar.values()) + " anahtarlarından en az birini ekleyin.", file=sys.stderr)
        else:
            print(f"{yt.SAGLAYICI_ADLARI[secim]} için anahtar tanımlı değil: {anahtarlar[secim]}", file=sys.stderr)
        return 1
    yaz = lambda m: print(m, flush=True)  # noqa: E731 - docker exec'te ilerleme anında görünsün
    analizci = yt.SiraliAnalizci(saglayicilar, yaz=yaz)
    yaz("Yapay zekâ: " + " → ".join(f"{yt.SAGLAYICI_ADLARI[a.ad]} ({a.model})" for a in saglayicilar))
    from app.kaynaklar import arama

    # Kişi araması için arama motoru ve aramada çıkan haber siteleri bu komutta izinlidir. Okunamayan site
    # kısa beklemelerle denenip atlanır (toplu aktarımın 30-60-120 sn beklemeleri burada fazla uzun).
    g = Getirici(izinler=[*ayarlar.kaynak_izinleri, arama.ARAMA_KODU, arama.WEB_KODU], yeniden_deneme=(10, 30))
    izinli = tuple(k for k in arsiv.ARSIV_KAYNAKLARI if k in ayarlar.kaynak_izinleri)
    ogeler = None
    if secenekler.sadece != "kayit" and izinli:
        ogeler = lambda: arsiv.yil_ogeleri(g, secenekler.yil, izinli)  # noqa: E731
    with sessionmaker(motor_olustur(ayarlar.database_url))() as session:
        try:
            sayac = yt.calistir(session, yil=secenekler.yil, g=g, analizci=analizci, ogeler=ogeler,
                                kayitlar=secenekler.sadece != "haber", yayinla=secenekler.yayinla,
                                bastan=secenekler.bastan, en_cok=secenekler.en_cok,
                                aralik=max(secenekler.aralik, 0.0), yaz=yaz)
        except KeyboardInterrupt:
            session.rollback()
            print("\nDurduruldu — kaldığı yerden devam için aynı komutu çalıştırın.")
            return 130
        kalan = len(yt.eksik_kayitlar(session, secenekler.yil))
        notlu = session.scalar(select(func.count()).select_from(Sehit).where(
            Sehit.yil == secenekler.yil, Sehit.inceleme_notu.is_not(None)))
    sys.stdout.flush()
    print(f"\nyil-tamamla {secenekler.yil}: aranan kayıt={sayac.aranan} bulunamayan={sayac.bulunamadi} "
          f"haber={sayac.haber} yeni={sayac.yeni} "
          f"dolduruldu={sayac.dolduruldu} not={sayac.not_eklendi} atlanan={sayac.atlanan} hatalı={sayac.hatali}")
    if sayac.yeni and not secenekler.yayinla:
        print(f"{sayac.yeni} yeni kayıt panelde onay bekliyor.")
    print(f"Hâlâ eksik alanı olan {kalan} kayıt, inceleme notlu {notlu} kayıt var: "
          f"/panel/eksikler?yil={secenekler.yil}")
    for mesaj in sayac.mesajlar:
        print(mesaj, file=sys.stderr)
    return 1 if sayac.mesajlar and not any("çağrı sınırına" in m for m in sayac.mesajlar) else 0


def nvidia_modeller() -> int:
    """NVIDIA'nın şu an sunduğu modelleri listeler; NVIDIA_MODELLERI'ndekilerin durumunu gösterir."""
    import openai

    from app.analiz import NVIDIA_MODELLERI
    from app.analiz_saglayicilari import NVIDIA_TABAN_URL, nvidia_anahtari

    ayarlar = get_settings()
    istemci = openai.OpenAI(api_key=nvidia_anahtari(ayarlar.nvidia_api_key) or "yok", base_url=NVIDIA_TABAN_URL,
                            timeout=30, max_retries=1)
    try:
        sunulan = sorted(m.id for m in istemci.models.list())
    except openai.APIError as hata:
        print(f"Model listesi alınamadı: {type(hata).__name__}", file=sys.stderr)
        return 1
    secili = list(ayarlar.nvidia_modelleri or NVIDIA_MODELLERI)
    print("NVIDIA_MODELLERI (sırayla denenir):")
    for m in secili:
        print(f"  {'✓' if m in sunulan else '✗ artık sunulmuyor'}  {m}")
    print(f"\nNVIDIA'nın sunduğu {len(sunulan)} model (gömme/güvenlik modelleri haberi okuyamaz):")
    for m in sunulan:
        print(f"  {m}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for akis in (sys.stdout, sys.stderr):  # Windows konsolu (cp1252) Türkçe harflerde çökmesin
        if hasattr(akis, "reconfigure"):
            akis.reconfigure(encoding="utf-8", errors="replace")
    if argv == ["sifre-olustur"]:
        return sifre_olustur()
    if argv and argv[0] == "ornek-veri":
        return ornek_veri(argv[1:])
    if argv and argv[0] == "aktar":
        return aktar(argv[1:])
    if argv == ["sehitlerimiz-kontrol"]:
        return sehitlerimiz_kontrol()
    if argv and argv[0] == "topla":
        return topla(argv[1:])
    if argv == ["aktarim-durumu"]:
        return aktarim_durumu()
    if argv == ["nvidia-modeller"]:
        return nvidia_modeller()
    if argv and argv[0] == "yil-tamamla":
        return yil_tamamla(argv[1:])
    print("Kullanım: python -m app.cli sifre-olustur | ornek-veri [--sil] [--eminim] | "
          "aktar <egm|sg|kahramanlar|sehitlerimiz|temmuz15|hepsi> [--bastan] | aktarim-durumu | sehitlerimiz-kontrol | topla [--kaynak KOD] | "
          "yil-tamamla <yıl> [--saglayici otomatik|openai|gemini|claude|nvidia] [--model AD] [--sadece kayit|haber] "
          "[--yayinla] [--bastan] [--en-cok N] [--aralik SN] | nvidia-modeller", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
