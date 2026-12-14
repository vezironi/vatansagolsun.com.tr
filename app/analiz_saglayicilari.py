"""Analiz sağlayıcıları (OpenAI, Gemini, Claude, NVIDIA) ve SDK hatalarının ortak sınıflandırması.

Her sağlayıcı aynı SISTEM_ISTEMI ve kullanıcı içeriğiyle çalışır, çıktıyı HaberAnalizi'ye doğrular ve
SDK hatalarını ikiye ayırır:
- SaglayiciTukendi: kalıcı (kimlik/yetki geçersiz, kredi/kota bitti); zincir sağlayıcıyı bir süre atlar.
- SaglayiciGecici: geçici (ağ, zaman aşımı, hız sınırı, 5xx, ret, bozuk çıktı).
Hata iletileri yalnızca sınıf adı/sabit metin taşır; API anahtarı hiçbir yerde yazılmaz.
"""
import json
import logging
import os
import re
from datetime import datetime

import anthropic
import openai
from google import genai
from google.genai import errors as gerrors
from google.genai import types as gtypes
from pydantic import BaseModel, ValidationError

from app.analiz import (
    HaberAnalizi,
    ISTEK_ZAMAN_ASIMI,
    SDK_YENIDEN_DENEME,
    SISTEM_ISTEMI,
    SaglayiciGecici,
    SaglayiciHizSiniri,
    SaglayiciTukendi,
    gemini_gunluk_bitis,
    kullanici_icerigi,
)

logger = logging.getLogger(__name__)

__all__ = ["ClaudeAnalizci", "GeminiAnalizci", "NvidiaAnalizci", "OpenAIAnalizci", "SaglayiciGecici",
           "SaglayiciTukendi", "gemini_anahtari", "nvidia_anahtari"]


def gemini_anahtari(ayar_anahtari: str = "") -> str:
    """Ayar, sonra GEMINI_API_KEY, sonra GOOGLE_API_KEY."""
    return ayar_anahtari or os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")


def nvidia_anahtari(ayar_anahtari: str = "") -> str:
    """Ayar, sonra NVIDIA_API_KEY."""
    return ayar_anahtari or os.environ.get("NVIDIA_API_KEY", "")


def _model_yok(model: str) -> SaglayiciTukendi:
    # Model adı gizli değildir; ham SDK iletisi yazılmaz.
    return SaglayiciTukendi(f"model bulunamadı veya desteklenmiyor: {model}")


def _model_hatasi_mi(durum: int | None, iletisi: str, anahtarlar: tuple[str, ...]) -> bool:
    """404 ya da iletisi modeli/şema desteğini anan 400: yanlış ya da desteklenmeyen model."""
    return durum == 404 or (durum == 400 and any(k in iletisi.lower() for k in anahtarlar))


class OpenAIAnalizci:
    ad = "openai"

    def __init__(self, model: str, istemci=None, api_anahtari: str = "", *,
                 sema: type[BaseModel] = HaberAnalizi, sistem_istemi: str = SISTEM_ISTEMI):
        self.model, self.sema, self.sistem_istemi = model, sema, sistem_istemi
        if istemci is None:
            kimlik = {"api_key": api_anahtari} if api_anahtari else {}
            istemci = openai.OpenAI(**kimlik, timeout=ISTEK_ZAMAN_ASIMI, max_retries=SDK_YENIDEN_DENEME)
        self.istemci = istemci

    def analiz_et(self, *, baslik: str, govde: str, yayin: datetime) -> BaseModel:
        try:
            yanit = self.istemci.responses.parse(
                model=self.model,
                instructions=self.sistem_istemi,
                input=kullanici_icerigi(baslik, govde, yayin),
                text_format=self.sema,
            )
        except (openai.AuthenticationError, openai.PermissionDeniedError) as e:
            raise SaglayiciTukendi("OpenAI kimlik doğrulaması/yetkisi başarısız") from e
        except openai.APIStatusError as e:
            # insufficient_quota: kredi/kota bitti (kalıcı). Düz 429 hız sınırıdır (geçici).
            if e.status_code == 402 or getattr(e, "code", None) == "insufficient_quota":
                raise SaglayiciTukendi("OpenAI kredisi/kotası bitti") from e
            if _model_hatasi_mi(e.status_code, str(e), ("model", "json_schema", "structured output")):
                raise _model_yok(self.model) from e
            if e.status_code == 429:
                raise SaglayiciHizSiniri("OpenAI istek sınırı doldu (429)", bekle=_retry_after(e)) from e
            raise SaglayiciGecici(f"OpenAI isteği başarısız: {type(e).__name__} {e.status_code}") from e
        except openai.APIError as e:  # bağlantı ve zaman aşımı dahil
            raise SaglayiciGecici(f"OpenAI isteği başarısız: {type(e).__name__}") from e
        except ValueError as e:  # parse() çıktıyı kendisi doğrular (ValidationError)
            raise SaglayiciGecici("OpenAI çıktısı çözümlenemedi") from e
        for oge in getattr(yanit, "output", None) or []:
            for parca in getattr(oge, "content", None) or []:
                if getattr(parca, "type", None) == "refusal":
                    raise SaglayiciGecici("OpenAI isteği reddetti")
        if yanit.output_parsed is None:
            raise SaglayiciGecici("OpenAI geçerli bir çıktı üretmedi")
        return yanit.output_parsed


def _gemini_kota_bitti(e: gerrors.APIError) -> bool:
    """429 RESOURCE_EXHAUSTED günlük kota bitişi mi, yoksa geçici hız sınırı mı?

    Yalnızca açıkça günlük olan kota "tükendi" sayılır: QuotaFailure quotaId'sinde "PerDay" ya da
    iletide "per day"/"daily". Dakikalık ya da belirsiz 429 geçicidir (sağlayıcı 24 saat parka alınmaz).
    """
    ayrinti = e.details.get("error", e.details) if isinstance(e.details, dict) else {}
    kimlikler = [str(v.get("quotaId", "")).lower()
                 for d in (ayrinti.get("details") or []) if isinstance(d, dict)
                 for v in (d.get("violations") or []) if isinstance(v, dict)]
    if any("perday" in k for k in kimlikler):
        return True
    mesaj = str(ayrinti.get("message", "")).lower()
    return "per day" in mesaj or "daily" in mesaj


class GeminiAnalizci:
    ad = "gemini"

    def __init__(self, model: str, istemci=None, api_anahtari: str = "", *,
                 sema: type[BaseModel] = HaberAnalizi, sistem_istemi: str = SISTEM_ISTEMI):
        self.model, self.sema, self.sistem_istemi = model, sema, sistem_istemi
        if istemci is None:
            istemci = genai.Client(
                api_key=gemini_anahtari(api_anahtari) or None,
                http_options=gtypes.HttpOptions(
                    timeout=int(ISTEK_ZAMAN_ASIMI * 1000),  # milisaniye
                    retry_options=gtypes.HttpRetryOptions(attempts=SDK_YENIDEN_DENEME + 1),
                ),
            )
        self.istemci = istemci

    def analiz_et(self, *, baslik: str, govde: str, yayin: datetime) -> BaseModel:
        try:
            yanit = self.istemci.models.generate_content(
                model=self.model,
                contents=kullanici_icerigi(baslik, govde, yayin),
                config=gtypes.GenerateContentConfig(
                    system_instruction=self.sistem_istemi,
                    response_mime_type="application/json",
                    response_schema=self.sema,
                ),
            )
        except gerrors.ClientError as e:
            mesaj = str(e.message or "").lower()
            if e.code in (401, 402, 403) or (e.code == 400 and "api key" in mesaj):
                raise SaglayiciTukendi("Gemini kimlik doğrulaması/yetkisi başarısız") from e
            if e.code == 429 and _gemini_kota_bitti(e):
                raise SaglayiciTukendi("Gemini kotası bitti", bitis=gemini_gunluk_bitis) from e
            if _model_hatasi_mi(e.code, mesaj, ("model", "response_schema")):
                raise _model_yok(self.model) from e
            if e.code == 429:
                raise SaglayiciHizSiniri("Gemini istek sınırı doldu (429)") from e
            raise SaglayiciGecici(f"Gemini isteği başarısız: {type(e).__name__} {e.code}") from e
        except gerrors.APIError as e:  # ServerError dahil
            raise SaglayiciGecici(f"Gemini isteği başarısız: {type(e).__name__} {e.code}") from e
        except ValueError as e:
            raise SaglayiciGecici("Gemini çıktısı çözümlenemedi") from e
        except Exception as e:  # SDK ağ/zaman aşımı hataları httpx istisnası olarak sızar
            raise SaglayiciGecici(f"Gemini isteği başarısız: {type(e).__name__}") from e
        parsed = getattr(yanit, "parsed", None)
        if parsed is None:
            raise SaglayiciGecici("Gemini geçerli bir çıktı üretmedi")
        if isinstance(parsed, self.sema):
            return parsed
        try:
            return self.sema.model_validate(parsed)
        except ValidationError as e:
            raise SaglayiciGecici("Gemini çıktısı şemaya uymuyor") from e


class ClaudeAnalizci:
    ad = "claude"

    def __init__(self, *, model: str, istemci: anthropic.Anthropic | None = None, api_anahtari: str = "",
                 sema: type[BaseModel] = HaberAnalizi, sistem_istemi: str = SISTEM_ISTEMI):
        self.model, self.sema, self.sistem_istemi = model, sema, sistem_istemi
        if istemci is None:
            kimlik = {"api_key": api_anahtari} if api_anahtari else {}
            istemci = anthropic.Anthropic(**kimlik, timeout=ISTEK_ZAMAN_ASIMI, max_retries=SDK_YENIDEN_DENEME)
        self.istemci = istemci

    def analiz_et(self, *, baslik: str, govde: str, yayin: datetime) -> BaseModel:
        try:
            yanit = self.istemci.messages.parse(
                model=self.model,
                max_tokens=4096,
                system=self.sistem_istemi,
                messages=[{"role": "user", "content": kullanici_icerigi(baslik, govde, yayin)}],
                output_format=self.sema,
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise SaglayiciTukendi("Claude kimlik doğrulaması/yetkisi başarısız") from e
        except anthropic.APIStatusError as e:
            if e.status_code == 402 or (e.status_code == 400 and "credit balance" in str(e).lower()):
                raise SaglayiciTukendi("Claude kredi bakiyesi yetersiz") from e
            if _model_hatasi_mi(e.status_code, str(e), ("model",)):
                raise _model_yok(self.model) from e
            if e.status_code == 429:
                raise SaglayiciHizSiniri("Claude istek sınırı doldu (429)") from e
            raise SaglayiciGecici(f"Claude isteği başarısız: {type(e).__name__} {e.status_code}") from e
        except anthropic.APIError as e:
            raise SaglayiciGecici(f"Claude isteği başarısız: {type(e).__name__}") from e
        except ValueError as e:  # parse() çıktıyı kendisi doğrular (ValidationError)
            raise SaglayiciGecici("Claude çıktısı çözümlenemedi") from e
        if yanit.stop_reason == "refusal":
            raise SaglayiciGecici("Claude isteği reddetti")
        if yanit.parsed_output is None:
            raise SaglayiciGecici("Claude geçerli bir çıktı üretmedi")
        return yanit.parsed_output


NVIDIA_TABAN_URL = "https://integrate.api.nvidia.com/v1"
_DUSUNCE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def json_istemi(sema: type[BaseModel]) -> str:
    """Yapılandırılmış çıktı desteği modele göre değiştiği için şema istemle verilir."""
    return ("\n\nYanıtını YALNIZCA aşağıdaki JSON şemasına uyan tek bir JSON nesnesi olarak ver; "
            "açıklama, Markdown ya da kod bloğu ekleme.\n" + json.dumps(sema.model_json_schema(), ensure_ascii=False))


NVIDIA_JSON_ISTEMI = json_istemi(HaberAnalizi)


def _retry_after(e: openai.APIStatusError) -> float | None:
    try:
        deger = float(e.response.headers.get("retry-after", ""))
    except (AttributeError, TypeError, ValueError):
        return None
    return deger if 0 < deger <= 3600 else None


def _json_ayikla(metin: str) -> str:
    """Model çıktısından JSON nesnesini ayıklar: <think> blokları ve ``` çitleri atılır."""
    metin = _DUSUNCE.sub("", metin or "")
    bas, son = metin.find("{"), metin.rfind("}")
    if bas == -1 or son <= bas:
        raise ValueError("JSON nesnesi bulunamadı")
    return metin[bas:son + 1]


class NvidiaAnalizci:
    """NVIDIA build.nvidia.com (NIM) ücretsiz modelleri; OpenAI uyumlu Chat Completions uç noktası.

    Ücretsiz katmanda hangi modelin açık olduğu hesaba göre değişir ve NVIDIA eski modelleri kaldırır:
    modeller sırayla denenir; "model yok" (404), "kaldırıldı" (410) ya da bu hesaba kapalı (403) dönen model
    atlanır ve bu nesnenin ömrü boyunca bir daha denenmez. Hepsi yoksa sağlayıcı tükendi sayılır.
    """

    ad = "nvidia"

    def __init__(self, modeller: list[str], istemci=None, api_anahtari: str = "", *,
                 sema: type[BaseModel] = HaberAnalizi, sistem_istemi: str = SISTEM_ISTEMI):
        self.sema = sema
        self.sistem_istemi = sistem_istemi + json_istemi(sema)
        self.modeller = [m for m in modeller if m]
        self.model = ", ".join(self.modeller)
        self.kullanilamayan: set[str] = set()
        if istemci is None:
            # SDK'nın kendi tekrarı kapalı: 429'da gizlice art arda istek atıp sınırı daha da zorlamasın;
            # bekleme/yeniden deneme çağırana aittir (bkz. yil_tamamla.Cagirici).
            istemci = openai.OpenAI(api_key=nvidia_anahtari(api_anahtari) or "yok", base_url=NVIDIA_TABAN_URL,
                                    timeout=ISTEK_ZAMAN_ASIMI, max_retries=0)
        self.istemci = istemci

    def analiz_et(self, *, baslik: str, govde: str, yayin: datetime) -> BaseModel:
        """Modelleri sırayla dener. Hepsi geçici hata verdiyse, içlerinde hız sınırı varsa o yükseltilir."""
        gecici: SaglayiciGecici | None = None
        hiz: SaglayiciHizSiniri | None = None
        for model in self.modeller:
            if model in self.kullanilamayan:
                continue
            try:
                return self._tek_model(model, baslik=baslik, govde=govde, yayin=yayin)
            except SaglayiciHizSiniri as e:  # sınır model başına olabilir: sıradaki model denensin
                hiz = e
            except SaglayiciGecici as e:  # 5xx / zaman aşımı / bozuk çıktı: aynı turda sıradaki model denensin
                gecici = e
            except SaglayiciTukendi as e:
                if not str(e).startswith("model bulunamadı"):
                    raise  # kimlik/kredi: diğer modeller de aynı anahtarı kullanır
                logger.warning("NVIDIA modeli kullanılamıyor, atlanıyor: %s", model)
                self.kullanilamayan.add(model)
        if hiz is not None:
            raise hiz
        if gecici is not None:
            raise gecici
        raise SaglayiciTukendi(
            f"NVIDIA modellerinin hiçbiri kullanılamıyor (kaldırılmış ya da hesaba kapalı): {self.model}. "
            "Açık modelleri görmek için: python -m app.cli nvidia-modeller")

    def _tek_model(self, model: str, *, baslik: str, govde: str, yayin: datetime) -> BaseModel:
        try:
            yanit = self.istemci.chat.completions.create(
                model=model,
                temperature=0,
                max_tokens=4096,
                messages=[{"role": "system", "content": self.sistem_istemi},
                          {"role": "user", "content": kullanici_icerigi(baslik, govde, yayin)}],
            )
        except openai.AuthenticationError as e:
            raise SaglayiciTukendi("NVIDIA kimlik doğrulaması başarısız (anahtar geçersiz)") from e
        except openai.APIStatusError as e:
            if e.status_code == 402:
                raise SaglayiciTukendi("NVIDIA kredisi bitti") from e
            # 403: anahtar geçerli ama bu model hesaba kapalı; 410: model kaldırıldı
            if e.status_code in (403, 410) or _model_hatasi_mi(e.status_code, str(e), ("model",)):
                raise _model_yok(model) from e
            if e.status_code == 429:
                raise SaglayiciHizSiniri("NVIDIA istek sınırı doldu (429)", bekle=_retry_after(e)) from e
            raise SaglayiciGecici(f"NVIDIA isteği başarısız: {type(e).__name__} {e.status_code}") from e
        except openai.APIError as e:
            raise SaglayiciGecici(f"NVIDIA isteği başarısız: {type(e).__name__}") from e
        try:
            icerik = yanit.choices[0].message.content
            return self.sema.model_validate_json(_json_ayikla(icerik))
        except (AttributeError, IndexError, TypeError, ValueError) as e:  # ValidationError da ValueError
            raise SaglayiciGecici("NVIDIA çıktısı çözümlenemedi") from e
