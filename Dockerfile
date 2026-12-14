# Serial MOZ bot. Railway bu faylni o'zi topadi (Dockerfile).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# root emas foydalanuvchi
RUN useradd --create-home --uid 10001 bot && chown -R bot /app
USER bot

# Token va baza manzili Railway Variables orqali beriladi (.env image'ga kirmaydi)
CMD ["python", "bot.py"]
