FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /app

RUN apt-get update && apt-get install -y \
    python3 python3-pip wget unzip libgomp1 ca-certificates \
    && (apt-get install -y libzip5t64 || apt-get install -y libzip5 || true) \
    && if [ ! -e /usr/lib/x86_64-linux-gnu/libzip.so.5 ] && [ -e /usr/lib/x86_64-linux-gnu/libzip.so.5t64 ]; then \
         ln -s /usr/lib/x86_64-linux-gnu/libzip.so.5t64 /usr/lib/x86_64-linux-gnu/libzip.so.5; \
       fi \
    && rm -rf /var/lib/apt/lists/*

# 下載 KataGo 官方輕量 Eigen CPU 版執行檔 (v1.15.3)
RUN wget -q https://github.com/lightvector/KataGo/releases/download/v1.15.3/katago-v1.15.3-eigen-linux-x64.zip \
    && unzip -q katago-v1.15.3-eigen-linux-x64.zip \
    && chmod +x katago \
    && rm katago-v1.15.3-eigen-linux-x64.zip

# 下載輕量 10-block 模型 (點目與死活判斷極快且精準)
RUN wget -q -O model.bin.gz https://media.katagotraining.org/uploaded/networks/models/kata1/kata1-b10c128-s1141046784-d204142634.txt.gz

# 產生輕量 analysis 設定檔
RUN printf "logAllGTPCommunication = false\nnumSearchThreads = 2\nmaxVisits = 16\nreportAnalysisWinratesAs = BLACK\n" > analysis.cfg

COPY requirements.txt .
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt

COPY app.py .

EXPOSE 7860
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7860"]