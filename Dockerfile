# KataGo v1.15.3 官方執行檔需要 libzip.so.5 與 libssl.so.1.1，只有 20.04 原生提供
FROM ubuntu:20.04

ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /app

# 不要加 "|| true"：套件裝不起來就應該讓建置失敗
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-pip wget unzip libgomp1 libzip5 libssl1.1 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 下載 KataGo Eigen CPU 版；最後一行確認它真的能啟動
RUN wget -q https://github.com/lightvector/KataGo/releases/download/v1.15.3/katago-v1.15.3-eigen-linux-x64.zip \
    && unzip -q katago-v1.15.3-eigen-linux-x64.zip katago \
    && chmod +x katago \
    && rm katago-v1.15.3-eigen-linux-x64.zip \
    && ./katago version

# 模型是 .txt.gz 格式，檔名必須保留 .txt.gz
RUN wget -q -O model.txt.gz https://media.katagotraining.org/uploaded/networks/models/kata1/kata1-b10c128-s1141046784-d204142634.txt.gz \
    && gzip -t model.txt.gz

# analysis 模式必須有 numAnalysisThreads；縮小快取以節省記憶體
RUN printf "logAllGTPCommunication = false\nnumAnalysisThreads = 1\nnumSearchThreads = 1\nmaxVisits = 16\nnnCacheSizePowerOfTwo = 18\nnnMutexPoolSizePowerOfTwo = 14\nreportAnalysisWinratesAs = BLACK\n" > analysis.cfg

COPY requirements.txt .
RUN pip3 install --no-cache-dir -r requirements.txt

COPY app.py .

EXPOSE 7860
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7860"]
