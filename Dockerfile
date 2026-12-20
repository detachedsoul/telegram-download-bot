FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
RUN useradd --uid 10001 --create-home bot && mkdir /app/data /app/downloads && chown bot:bot /app/data /app/downloads
USER bot
CMD ["python", "-m", "app.bot"]
