FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY pyproject.toml alembic.ini ./
# Önce yalnızca bağımlılıklar kurulur (boş bir paket iskeletiyle). Bu katman pyproject.toml
# değişmedikçe önbellekten gelir; kod değişikliği paketleri yeniden indirmez.
RUN mkdir app && touch app/__init__.py \
 && pip install --no-cache-dir --retries 10 --timeout 60 setuptools . \
 && pip uninstall -y vatansagolsun \
 && rm -rf app build *.egg-info
COPY app ./app
COPY migrations ./migrations
COPY public ./public
# Bağımlılıklar hazır; burada ağa çıkılmaz.
RUN pip install --no-cache-dir --no-deps --no-build-isolation .

EXPOSE 8000
# Uygulamaya yalnızca compose ağındaki Caddy ulaşır; bu yüzden X-Forwarded-For'a güvenilir
# (istek sınırı gerçek istemci IP'sini görsün).
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
