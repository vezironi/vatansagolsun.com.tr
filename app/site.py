"""Herkese açık site sayfaları."""
import calendar
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from slowapi import Limiter
from sqlalchemy.orm import Session

from app import bannerlar, olaylar, repo, webhooks
from app.config import get_settings
from app.dates import bugun
from app.db import get_session
from app.models import Hassasiyet, Sehit
from app.statik import statik

ADET = 25
AYLAR = [
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
]

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))
templates.env.globals["ayarlar"] = get_settings  # şablonlar çağrı anındaki ayarları okur (müzik çalar vb.)
templates.env.globals["statik"] = statik
templates.env.globals["bugun"] = bugun  # footer telif yılı
router = APIRouter()
Oturum = Annotated[Session, Depends(get_session)]


def tarih_metni(sehit: Sehit) -> str:
    if sehit.tarih_hassasiyeti == Hassasiyet.tam and sehit.sehadet_tarihi:
        return sehit.sehadet_tarihi.strftime("%d.%m.%Y")
    if sehit.tarih_hassasiyeti == Hassasiyet.yil and sehit.yil:
        return str(sehit.yil)
    return ""


templates.env.filters["tarih_metni"] = tarih_metni


def uzun_tarih(sehit: Sehit) -> str:
    """"10 Aralık 2016" biçimi; yalnızca yılı biliniyorsa yıl, hiç bilinmiyorsa boş."""
    if sehit.tarih_hassasiyeti == Hassasiyet.tam and sehit.sehadet_tarihi:
        t = sehit.sehadet_tarihi
        return f"{t.day} {AYLAR[t.month - 1]} {t.year}"
    return tarih_metni(sehit)


templates.env.filters["uzun_tarih"] = uzun_tarih


def _yil_coz(ham: str | None, varsayilan: int) -> tuple[str, repo.YilFiltre]:
    if ham == "tumu":
        return "tumu", None
    if ham == "2000-oncesi":
        return "2000-oncesi", "2000-oncesi"
    if ham and ham.isascii() and ham.isdigit() and len(ham) <= 4 and 1 <= int(ham) <= 9999:
        return str(int(ham)), int(ham)
    return str(varsayilan), varsayilan


def _sayfa_coz(ham: str | None) -> int:
    if ham is None or not (ham.isascii() and ham.isdigit()) or len(ham) > 6:
        return 1
    return max(int(ham), 1)


def _sayfa_numaralari(sayfa: int, sayfa_sayisi: int) -> list[int | None]:
    numaralar: list[int | None] = []
    for i in range(1, sayfa_sayisi + 1):
        if i <= 3 or i > sayfa_sayisi - 2 or abs(i - sayfa) <= 1:
            numaralar.append(i)
        elif numaralar[-1] is not None:
            numaralar.append(None)
    return numaralar


@router.get("/")
def ana_sayfa(
    request: Request,
    s: Oturum,
    yil: str | None = None,
    q: str | None = None,
    sayfa: str | None = None,
):
    bugun_tarihi = bugun()
    secili_yil, yil_filtre = _yil_coz(yil, bugun_tarihi.year)
    q = (q or "").strip()
    sayfa_no = _sayfa_coz(sayfa)

    sonuc = repo.listele(s, yil=yil_filtre, q=q or None, sayfa=sayfa_no, adet=ADET)
    sayfa_sayisi = max(1, -(-sonuc.toplam // ADET))

    bugun_kayitlari = [
        {"kayit": k, "yil_donumu": bugun_tarihi.year - k.yil}
        for k in repo.yil_donumu(
            s, bugun_tarihi.month, bugun_tarihi.day,
            artik_yil=calendar.isleap(bugun_tarihi.year),
        )
    ]

    yillar = [("tumu", "Tümü")]
    yillar += [(str(y), str(y)) for y in range(bugun_tarihi.year, 1999, -1)]
    yillar += [("2000-oncesi", "2000 öncesi")]

    # Yıl çiplerindeki sayılar: arama varsa aramanın yıllara dağılımı
    dagilim = repo.yil_sayilari(s, q=q or None)
    sayilar = {str(y): n for y, n in dagilim.items() if y is not None and y >= 2000}
    sayilar["2000-oncesi"] = sum(n for y, n in dagilim.items() if y is None or y < 2000)
    sayilar["tumu"] = sum(dagilim.values())

    def adres(**degisenler) -> str:
        parametreler = {"yil": secili_yil, **degisenler}
        if q:
            parametreler["q"] = q
        return "/?" + urlencode(parametreler)

    sayfalar = [
        (n, adres(sayfa=n) if n else None) for n in _sayfa_numaralari(sayfa_no, sayfa_sayisi)
    ]
    yil_baglantilari = [
        {"deger": deger, "etiket": etiket, "href": adres(yil=deger),
         "secili": deger == secili_yil, "sayi": sayilar.get(deger, 0)}
        for deger, etiket in yillar
    ]
    etiket_sozlugu = dict(yillar)

    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "bugun_tarihi": bugun_tarihi,
            "bugun_metni": f"{bugun_tarihi.day} {AYLAR[bugun_tarihi.month - 1]}",
            "bugun_kayitlari": bugun_kayitlari,
            "istatistik": repo.istatistik(s, bugun_tarihi),
            "yillar": yil_baglantilari,
            "secili_yil": secili_yil,
            "secili_etiket": etiket_sozlugu.get(secili_yil, secili_yil),
            "q": q,
            "sayfa_sonucu": sonuc,
            "sayfa": sayfa_no,
            "sayfa_sayisi": sayfa_sayisi,
            "sayfalar": sayfalar,
            "onceki": adres(sayfa=sayfa_no - 1) if sayfa_no > 1 else None,
            "sonraki": adres(sayfa=sayfa_no + 1) if sayfa_no < sayfa_sayisi else None,
        },
    )


def _tam_sayi(ham: str | None, en_cok_hane: int) -> int | None:
    if ham is None or not (ham.isascii() and ham.isdigit()) or len(ham) > en_cok_hane:
        return None
    return int(ham)


@router.get("/sehit/{slug_id}")
def sehit_sayfasi(request: Request, slug_id: str, s: Oturum):
    _, ayrac, ham_id = slug_id.rpartition("-")
    sehit_id = _tam_sayi(ham_id, 9) if ayrac else None
    sehit = repo.getir(s, sehit_id) if sehit_id is not None else None
    if sehit is None:
        raise HTTPException(status_code=404)
    if request.url.path != sehit.url:
        return RedirectResponse(sehit.url, status_code=301)
    kaynaklar = [
        k for k in sehit.kaynaklar if k.url and k.url.lower().startswith(("http://", "https://"))
    ]
    bugun_tarihi = bugun()
    ayni_gun = []
    if sehit.ay and sehit.gun:
        ayni_gun = [
            {"kayit": k, "yil_donumu": bugun_tarihi.year - k.yil}
            for k in repo.yil_donumu(s, sehit.ay, sehit.gun, artik_yil=calendar.isleap(bugun_tarihi.year))
            if k.id != sehit.id
        ][:6]
    return templates.TemplateResponse(
        request,
        "sehit.html",
        {
            "sehit": sehit,
            "kaynaklar": kaynaklar,
            "tarih": tarih_metni(sehit),
            "uzun_tarih": uzun_tarih(sehit),
            "yil_farki": bugun_tarihi.year - sehit.yil if sehit.yil else None,
            "bugun_yil_donumu": bool(sehit.ay and sehit.gun and (sehit.ay, sehit.gun) == (bugun_tarihi.month, bugun_tarihi.day)),
            "bugun_kayitlari": ayni_gun,
            "baslik": f"Aynı gün şehit düşenler · {sehit.gun} {AYLAR[sehit.ay - 1]}" if sehit.ay and sehit.gun else "",
        },
    )


def _ay_gun_coz(ay: str | None, gun: str | None, bugun_tarihi) -> tuple[int, int]:
    a, g = _tam_sayi(ay, 2), _tam_sayi(gun, 2)
    if a is not None and g is not None and 1 <= a <= 12 and 1 <= g <= 31:
        # ay değişince o ayda olmayan gün (31 Şubat gibi) ayın son gününe çekilir; 2000 artık yıl, 29 Şubat geçerli
        return a, min(g, calendar.monthrange(2000, a)[1])
    return bugun_tarihi.month, bugun_tarihi.day


@router.get("/yil-donumleri")
def yil_donumleri(request: Request, s: Oturum, ay: str | None = None, gun: str | None = None):
    bugun_tarihi = bugun()
    a, g = _ay_gun_coz(ay, gun, bugun_tarihi)
    kayitlar = [
        {"kayit": k, "yil_donumu": bugun_tarihi.year - k.yil}
        for k in repo.yil_donumu(s, a, g, artik_yil=calendar.isleap(bugun_tarihi.year))
    ]
    metin = f"{g} {AYLAR[a - 1]}"
    bugun_mu = (a, g) == (bugun_tarihi.month, bugun_tarihi.day)

    def gun_adresi(t: date) -> str:
        return "/yil-donumleri?" + urlencode({"gun": t.day, "ay": t.month})

    secili = date(2000, a, g)  # 2000 artık yıl: 29 Şubat'tan önceki/sonraki gün de doğru çıkar
    return templates.TemplateResponse(
        request,
        "yil_donumleri.html",
        {
            "ay": a,
            "gun": g,
            "onceki_gun": gun_adresi(secili - timedelta(days=1)),
            "sonraki_gun": gun_adresi(secili + timedelta(days=1)),
            "bugun_mu": bugun_mu,
            "aylar": list(enumerate(AYLAR, start=1)),
            "gunler": range(1, 32),
            "bugun_kayitlari": kayitlar,
            "bugun_metni": metin,
            "baslik": f"Bugün, {metin}" if bugun_mu else metin,
            "ay_adi": AYLAR[a - 1],
        },
    )


@router.get("/hakkinda")
def hakkinda(request: Request, s: Oturum):
    return templates.TemplateResponse(request, "hakkinda.html", {"istatistik": repo.istatistik(s, bugun())})


@router.get("/bannerlar")
def bannerlar_sayfasi(request: Request):
    site_url = str(request.base_url).rstrip("/")
    kartlar = []
    for b in bannerlar.BANNERLAR:
        varyantlar = []
        for kose, ad in bannerlar.koseler(b):
            kose = kose or bannerlar.VARSAYILAN_KOSE
            varyantlar.append({
                "kod": kose, "ad": ad,
                "onizleme": bannerlar.onizleme_html(b, kose),
                "sekmeler": bannerlar.kod_sekmeleri(b, site_url, kose),
            })
        kartlar.append({"banner": b, "varyantlar": varyantlar})
    return templates.TemplateResponse(request, "bannerlar.html", {"kartlar": kartlar})


@router.get("/bant.js")
def bant_js(request: Request):
    return Response(bannerlar.bant_js(str(request.base_url)), media_type="application/javascript; charset=utf-8",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/gomulu/guncel")
def gomulu_guncel(request: Request, s: Oturum, bicim: str = "bant", renk: str = "kirmizi"):
    """Başka sitelere iframe ile gömülen güncel banner (yeni şehit / yıl dönümü / anma)."""
    bicim = bicim if bicim in ("bant", "kart") else "bant"
    renk_tanimi = bannerlar.RENKLER.get(renk, bannerlar.RENKLER["kirmizi"])
    icerik = bannerlar.guncel_icerik(s, bugun())
    site = str(request.base_url).rstrip("/")
    kisiler = [{"ad": k.ad, "url": k.url, "ust_yazi": k.ust_yazi} for k in icerik.kisiler]
    yanit = templates.TemplateResponse(request, "gomulu_guncel.html", {
        "bicim": bicim, "renk": renk_tanimi, "icerik": icerik, "site": site,
        # </script> kaçışı: JSON içinde "<" kodlanır
        "kisiler_json": json.dumps(kisiler, ensure_ascii=False).replace("<", "\\u003c"),
        "site_json": json.dumps(site).replace("<", "\\u003c"),
    })
    yanit.headers["Cache-Control"] = "public, max-age=300"
    return yanit


MESAJ_EN_COK = 2000
ILETISIM_EN_COK = 200
BILDIR_SINIRI = "5/minute"


def _bildir_sehit(s: Session, ham: str | None) -> Sehit | None:
    sehit_id = _tam_sayi((ham or "").strip(), 9)
    return repo.getir(s, sehit_id) if sehit_id is not None else None


@router.get("/bildir")
def bildir_formu(request: Request, s: Oturum, sehit: str | None = None):
    return templates.TemplateResponse(
        request,
        "bildir.html",
        {"sehit": _bildir_sehit(s, sehit), "mesaj": "", "iletisim": "", "hata": None},
    )


def bildir_router_olustur(limiter: Limiter) -> APIRouter:
    # Sınırlayıcı uygulamaya özel olduğundan yönlendirici uygulama başına kurulur (R6).
    router = APIRouter()

    @router.post("/bildir")
    @limiter.limit(BILDIR_SINIRI)
    def bildir_gonder(
        request: Request,
        s: Oturum,
        mesaj: Annotated[str, Form()] = "",
        iletisim: Annotated[str, Form()] = "",
        sehit: Annotated[str, Form()] = "",
    ):
        mesaj, iletisim = mesaj.strip(), iletisim.strip()
        kayit = _bildir_sehit(s, sehit)
        hata = None
        if not mesaj:
            hata = "Lütfen bir mesaj yazın."
        elif len(mesaj) > MESAJ_EN_COK:
            hata = f"Mesaj en fazla {MESAJ_EN_COK} karakter olabilir."
        elif len(iletisim) > ILETISIM_EN_COK:
            hata = f"İletişim bilgisi en fazla {ILETISIM_EN_COK} karakter olabilir."
        if hata:
            return templates.TemplateResponse(
                request,
                "bildir.html",
                {"sehit": kayit, "mesaj": mesaj, "iletisim": iletisim, "hata": hata},
                status_code=400,
            )
        repo.bildirim_ekle(
            s, mesaj=mesaj, iletisim=iletisim or None, sehit_id=kayit.id if kayit else None
        )
        olaylar.kaydet(
            s, "bildirim.yeni",
            f"Yeni hatalı kayıt bildirimi{': ' + kayit.gorunen_ad if kayit else ''}", kaynak="site",
            ayrinti=mesaj, hedef=f"/panel/sehit/{kayit.id}" if kayit else "/panel/bildirimler",
        )
        return templates.TemplateResponse(request, "bildir_tesekkur.html", {"sehit": kayit})

    return router


WEBHOOK_SINIRI = "5/minute"


def _webhook_ornekleri() -> dict:
    """Sayfadaki örnek gövdeler: gerçek gövde üreticileriyle, uydurma bir kayıt üzerinden."""
    ornek = webhooks.ornek_sehit()
    site = get_settings().site_url.rstrip("/")
    return {
        "discord": json.dumps(webhooks.discord_govdesi(ornek, site), ensure_ascii=False, indent=2),
        "genel": json.dumps(webhooks.genel_govde(ornek, site), ensure_ascii=False, indent=2),
    }


def _webhook_sayfasi(request: Request, *, hata: str | None = None, silme_sonucu: str | None = None,
                     form: dict | None = None, status_code: int = 200):
    return templates.TemplateResponse(request, "webhooks.html", {
        "hata": hata, "silme_sonucu": silme_sonucu, "form": form or {}, "ornekler": _webhook_ornekleri(),
        "imza_basligi": webhooks.IMZA_BASLIGI, "olay_basligi": webhooks.OLAY_BASLIGI,
        "yeni_gun": webhooks.YENI_GUN_SAYISI, "hata_siniri": webhooks.HATA_SINIRI,
    }, status_code=status_code)


@router.get("/webhooks")
def webhook_sayfasi(request: Request):
    return _webhook_sayfasi(request)


def webhook_router_olustur(limiter: Limiter) -> APIRouter:
    router = APIRouter()

    @router.post("/webhooks")
    @limiter.limit(WEBHOOK_SINIRI)
    def webhook_ekle(
        request: Request,
        s: Oturum,
        url: Annotated[str, Form()] = "",
        ad: Annotated[str, Form()] = "",
        eposta: Annotated[str, Form()] = "",
        davet: Annotated[str, Form()] = "",
    ):
        form = {"url": url, "ad": ad, "eposta": eposta, "davet": davet}
        try:
            kayit = webhooks.kayit_ekle(s, url=url, ad=ad, eposta=eposta, davet=davet)
        except webhooks.WebhookHatasi as hata:
            return _webhook_sayfasi(request, hata=str(hata), form=form, status_code=400)
        olaylar.kaydet(
            s, "webhook.basvuru", f"Yeni webhook başvurusu: {kayit.webhook.ad or 'Adsız'}", kaynak="site",
            ayrinti=f"Tür: {'Discord' if kayit.webhook.tur == webhooks.WebhookTuru.discord else 'JSON'} · onay bekliyor",
            hedef=f"/panel/webhooklar#webhook-{kayit.webhook.id}",
        )
        return templates.TemplateResponse(request, "webhook_eklendi.html", {
            "webhook": kayit.webhook, "silme_anahtari": kayit.silme_anahtari,
            "genel": kayit.webhook.tur == webhooks.WebhookTuru.genel, "imza_basligi": webhooks.IMZA_BASLIGI,
        })

    @router.post("/webhooks/sil")
    @limiter.limit(WEBHOOK_SINIRI)
    def webhook_sil(request: Request, s: Oturum, anahtar: Annotated[str, Form()] = ""):
        if webhooks.anahtarla_sil(s, anahtar):
            olaylar.kaydet(s, "webhook.sil", "Ziyaretçi bir webhook'u silme anahtarıyla sildi", kaynak="site")
            return _webhook_sayfasi(request, silme_sonucu="Webhook silindi; artık bildirim gönderilmeyecek.")
        return _webhook_sayfasi(request, hata="Bu silme anahtarına ait bir webhook bulunamadı.", status_code=400)

    return router
