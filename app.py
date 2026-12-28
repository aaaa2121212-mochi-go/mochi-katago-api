import json
import math
import os
import random
import subprocess
import threading
import time
import uuid
from collections import deque
from typing import List, Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="麻糬圍棋道場 KataGo 點目 API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

katago_proc = None
katago_lock = threading.Lock()
MODEL_PATH = "model.txt.gz"
stderr_lines = deque(maxlen=30)


def find_katago_binary() -> str:
    """尋找 KataGo 可執行檔路徑，相容解壓後在根目錄或子資料夾的情況。"""
    candidates = [
        "./katago",
        "/app/katago",
        "./katago-v1.15.3-eigen-linux-x64/katago",
    ]
    for path in candidates:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    for root, _, files in os.walk("."):
        if "katago" in files:
            candidate = os.path.join(root, "katago")
            if os.access(candidate, os.X_OK):
                return candidate
    return "./katago"


def drain_stderr(proc: subprocess.Popen) -> None:
    """持續讀走 stderr，避免管線塞滿後 KataGo 卡住。"""
    for line in proc.stderr:
        stderr_lines.append(line)


def read_stderr_tail(max_chars: int = 800) -> str:
    return "".join(list(stderr_lines))[-max_chars:].strip()


def ensure_katago() -> subprocess.Popen:
    """確保 KataGo analysis 子程序正在運作；若剛啟動就退出則附上 stderr。"""
    global katago_proc
    if katago_proc is None or katago_proc.poll() is not None:
        binary = find_katago_binary()
        if not os.path.exists(MODEL_PATH):
            raise RuntimeError("找不到 model.txt.gz，請確認 Dockerfile 模型下載是否成功")

        proc = subprocess.Popen(
            [binary, "analysis", "-model", MODEL_PATH, "-config", "analysis.cfg"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        stderr_lines.clear()
        reader = threading.Thread(target=drain_stderr, args=(proc,), daemon=True)
        reader.start()

        # 短暫等待確認是否一啟動就崩潰（例如缺少函式庫或記憶體不足）
        time.sleep(0.25)
        code = proc.poll()
        if code is not None:
            reader.join(timeout=1)
            err_tail = read_stderr_tail()
            raise RuntimeError(f"KataGo 啟動後立即退出 (exit={code}): {err_tail or '無 stderr 輸出'}")

        katago_proc = proc
    return katago_proc


class ScoreRequest(BaseModel):
    boardXSize: int = 9
    boardYSize: int = 9
    komi: float = 5.5
    rules: str = "chinese"
    initialStones: List[List[str]] = []
    moves: List[List[str]] = []
    maxVisits: Optional[int] = 16


@app.get("/")
def health():
    return {"status": "ok", "service": "KataGo Analysis API for Mochi Go Dojo"}


@app.post("/api/score")
def score_board(req: ScoreRequest):
    data = run_katago({
        "rules": req.rules,
        "komi": req.komi,
        "boardXSize": req.boardXSize,
        "boardYSize": req.boardYSize,
        "initialStones": req.initialStones,
        "moves": req.moves,
        "maxVisits": min(max(req.maxVisits or 16, 4), 60),
        "includeOwnership": True,
    })
    root = data.get("rootInfo", {})
    return {
        "scoreLead": root.get("scoreLead", 0),
        "winrate": root.get("winrate", 0.5),
        "ownership": data.get("ownership", []),
    }


def run_katago(payload: dict) -> dict:
    """送一個查詢給 KataGo，回傳完整結果。"""
    global katago_proc
    query_id = str(uuid.uuid4())
    payload["id"] = query_id
    encoded_payload = json.dumps(payload) + "\n"

    with katago_lock:
        last_error = ""
        for attempt in range(2):
            try:
                proc = ensure_katago()
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write(encoded_payload)
                proc.stdin.flush()

                while True:
                    line = proc.stdout.readline()
                    if not line:
                        code = proc.poll()
                        time.sleep(0.2)
                        err_tail = read_stderr_tail()
                        katago_proc = None
                        raise RuntimeError(
                            f"KataGo 沒有回應 (exit={code}): {err_tail or '無 stderr 輸出'}"
                        )
                    data = json.loads(line)
                    if "error" in data and data.get("id") in (query_id, None):
                        raise HTTPException(status_code=400, detail=data["error"])
                    # KataGo 可能先回一行 warning，要跳過，等真正的結果
                    if data.get("id") == query_id and "rootInfo" in data:
                        return data
            except HTTPException:
                raise
            except BrokenPipeError as e:
                last_error = f"[Errno 32] Broken pipe: {e}"
                katago_proc = None
            except Exception as e:
                last_error = str(e)
                katago_proc = None

        raise HTTPException(status_code=500, detail=last_error or "KataGo 分析失敗")

COLS = "ABCDEFGHJKLMNOPQRST"


class MoveRequest(BaseModel):
    boardSize: int = 9
    komi: float = 5.5
    stones: List[List[str]] = []  # [["B","C3"], ...]
    player: str = "W"
    level: int = 0  # 0=30級 ... 29=1級，30=1段 ... 38=9段


@app.post("/api/move")
def choose_move(req: MoveRequest):
    """依難度回傳候選著點（依優先順序），由網頁挑第一個合法的。"""
    size = req.boardSize
    if size not in (9, 13, 19):
        raise HTTPException(status_code=400, detail="只支援 9、13、19 路")
    level = min(max(req.level, 0), 38)
    dan = level - 29  # <=0 代表級位
    data = run_katago({
        "rules": "chinese", "komi": req.komi,
        "boardXSize": size, "boardYSize": size,
        "initialStones": req.stones, "initialPlayer": req.player, "moves": [],
        "maxVisits": 8 + (dan - 1) * 6 if dan > 0 else 4,
        "includePolicy": True,
    })
    policy = data["policy"]
    legal = [i for i in range(size * size) if policy[i] >= 0]
    if not legal or policy[-1] >= max(policy[i] for i in legal):
        return {"moves": ["pass"]}

    def xy(i):
        return [i % size, i // size]

    # 4段以上：照搜尋結果下
    if dan >= 4:
        out = []
        for info in sorted(data.get("moveInfos", []), key=lambda m: m["order"])[:8]:
            m = info["move"]
            out.append("pass" if m == "pass" else [COLS.index(m[0]), size - int(m[1:])])
        if out:
            return {"moves": out}

    weakness = max(0.0, (29 - level) / 29)  # 30級=1，1級以上=0
    temp = 0.8 + 0.8 * weakness if dan <= 0 else 0.6

    def score(i):  # Gumbel 抽樣：溫度越高，越常下次佳手
        gumbel = -math.log(-math.log(random.uniform(1e-9, 1 - 1e-9)))
        return math.log(policy[i] + 1e-9) / temp + gumbel

    ranked = sorted(legal, key=score, reverse=True)
    # 低級位：有一定機率在棋子附近隨意下
    if random.random() < 0.6 * weakness ** 1.5 and req.stones:
        taken = [(COLS.index(c[0]), size - int(c[1:])) for _, c in req.stones]
        near = [i for i in legal
                if any(abs(i % size - x) + abs(i // size - y) <= 2 for x, y in taken)]
        random.shuffle(near)
        ranked = near[:4] + ranked
    return {"moves": [xy(i) for i in ranked[:12]]}
