FROM nvidia/cuda:11.8.0-cudnn8-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    RVC_DISCORD_DIR=/app/RVC-discord \
    RVC_DISCORD_PYTHON=/usr/bin/python3.9

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        software-properties-common \
        curl \
        ffmpeg \
        sox \
        libsndfile1 \
        libgl1 \
        libgomp1 \
        build-essential \
    && add-apt-repository -y ppa:deadsnakes/ppa \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        python3.9 \
        python3.9-dev \
        python3.9-venv \
    && rm -rf /var/lib/apt/lists/*

RUN ln -s libnvrtc.so.11.2 \
        /usr/local/cuda/targets/x86_64-linux/lib/libnvrtc.so \
    && ldconfig

WORKDIR /app

COPY requirements.txt /app/requirements.txt
COPY RVC-discord/requirements.txt /app/RVC-discord/requirements.txt

RUN curl -fsSL https://bootstrap.pypa.io/pip/3.9/get-pip.py -o /tmp/get-pip.py \
    && python3.9 /tmp/get-pip.py "pip==24.0" "setuptools<60" wheel \
    && rm /tmp/get-pip.py

RUN python3.9 -m pip install --no-cache-dir \
        -r /app/RVC-discord/requirements.txt \
        -r /app/requirements.txt

RUN python3.9 -m pip install --no-cache-dir --no-deps \
        --find-links https://download.pytorch.org/whl/torch_stable.html \
        "torchaudio==2.0.2+cu118"

COPY . /app

CMD ["python3.9", "bot.py"]
