import json
import os
import subprocess
import threading
import uuid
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


def find_katago_binary() -> str:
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


def ensure_katago():
    global katago_proc
    if katago_proc is None or katago_proc.poll() is not None:
        binary = find_katago_binary()
        if not os.path.exists("model.bin.gz"):
            raise RuntimeError("找不到 model.bin.gz，請確認 Dockerfile 模型下載是否成功")
        katago_proc = subprocess.Popen(
            [binary, "analysis", "-model", "model.bin.gz", "-config", "analysis.cfg"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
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
    query_id = str(uuid.uuid4())
    payload = {
        "id": query_id,
        "rules": req.rules,
        "komi": req.komi,
        "boardXSize": req.boardXSize,
        "boardYSize": req.boardYSize,
        "initialStones": req.initialStones,
        "moves": req.moves,
        "maxVisits": min(max(req.maxVisits or 16, 4), 60),
        "includeOwnership": True,
    }

    with katago_lock:
        try:
            proc = ensure_katago()
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()

            while True:
                line = proc.stdout.readline()
                if not line:
                    err_tail = ""
                    try:
                        if proc.stderr:
                            err_tail = proc.stderr.read()[-600:]
                    except Exception:
                        pass
                    katago_proc = None
                    raise HTTPException(
                        status_code=500,
                        detail=f"KataGo 沒有回應 (exit={proc.poll()}): {err_tail.strip() or '無 stderr 輸出'}",
                    )
                data = json.loads(line)
                if data.get("id") == query_id:
                    if "error" in data:
                        raise HTTPException(status_code=400, detail=data["error"])
                    root = data.get("rootInfo", {})
                    return {
                        "scoreLead": root.get("scoreLead", 0),
                        "winrate": root.get("winrate", 0.5),
                        "ownership": data.get("ownership", []),
                    }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))