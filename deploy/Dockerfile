FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tzdata && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir cryptography   # Web Push (VAPID/aes128gcm) w pwa.py
WORKDIR /app
COPY ui /app/ui
COPY pwa /app/pwa
COPY *.py *.bin *.json *.hex /app/
ARG NVR_BUILD=dev
ARG NVR_BUILT=
ENV NVR_BUILD=$NVR_BUILD NVR_BUILT=$NVR_BUILT
ENV PYTHONUNBUFFERED=1 NVR_DB=/data/nvr.db REC_DIR=/data MISS_LOG=/data/misses.log \
    DEVICE_TZ=Europe/Warsaw FFMPEG=ffmpeg
VOLUME /data
EXPOSE 8080 7681 8000 5060/udp 123/udp
CMD ["python3", "-I", "/app/aio.py"]
