"""Uygulama ayarları (.env dosyasından okunur)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    database_url: str = "sqlite:///./yerel.db"
    secret_key: str = "degistir"
    admin_kullanici: str = "admin"
    admin_sifre_hash: str = ""
    api_haric_kaynaklar: list[str] = []
    istek_siniri: str = "60/minute"
    site_url: str = "http://localhost:8000"
    kaynak_izinleri: list[str] = ["egm", "sg", "kahramanlar", "sehitlerimiz", "temmuz15", "hurriyet", "sabah", "aa", "trt"]
    istek_araligi_sn: float = 2.0
    zamanlayici_aktif: bool = False  # docker-compose'ta True: 12 saatlik sehitlerimiz kontrolü
    analiz_sirasi: list[str] = ["openai", "gemini", "claude", "nvidia"]  # anahtarı olmayan sağlayıcı zincire girmez
    analiz_modeli: str = "claude-haiku-5-5"  # Claude
    openai_modeli: str = "gpt-6-luna"
    gemini_modeli: str = "gemini-3.1-flash-lite"
    # NVIDIA build.nvidia.com ücretsiz modelleri: sırayla denenir, hesapta açık olmayan atlanır
    nvidia_modelleri: list[str] = ["nvidia/nemotron-3-ultra-550b-a55b", "minimaxai/minimax-m3.1-flash", "stepfun-ai/step-5-preview",
                                   "nvidia/nemotron-3.5-lightning-30b-a3b", "z-ai/glm-5.3-flash"]
    gunluk_analiz_siniri: int = 200
    anthropic_api_key: str = ""  # boşsa SDK kendi kimlik çözümüne bırakılır
    openai_api_key: str = ""  # boşsa OPENAI_API_KEY ortam değişkenine bakılır
    gemini_api_key: str = ""  # boşsa GEMINI_API_KEY / GOOGLE_API_KEY ortam değişkenine bakılır
    yil_tamamla_saglayici: str = "otomatik"  # yil-tamamla: otomatik | openai | gemini | claude | nvidia
    nvidia_api_key: str = ""  # boşsa NVIDIA_API_KEY ortam değişkenine bakılır (nvapi-...)
    oturum_https: bool = False  # üretimde True: oturum çerezi yalnızca HTTPS ile gider
    destek_url: str = "https://www.buymeacoffee.com/vezironidev"  # sağ alttaki destek kartı; boşsa gizli
    muzik_aktif: bool = True  # sitenin sol altındaki müzik çalar
    muzik_dosyasi: str = "/public/kolaydegildir.mp3"  # proje kökündeki public/ klasörü /public altında sunulur
    muzik_basligi: str = "Duman — Kolay Değildir"
    muzik_baslangic_sesi: float = 0.4  # 0–1; ziyaretçi değiştirince tarayıcıda hatırlanır
    # Footer'daki bağlantılar: yalnızca dolu olanlar görünür
    github_url: str = "https://github.com/vezironi/vatansagolsun.com.tr"
    x_url: str = ""
    instagram_url: str = ""
    youtube_url: str = ""
    linkedin_url: str = ""
    discord_url: str = ""
    web_url: str = ""  # kişisel site


@lru_cache
def get_settings() -> Settings:
    return Settings()
