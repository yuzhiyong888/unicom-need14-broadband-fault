from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

app = FastAPI(title="宽带障碍历史数据 AI 智能分析与区域性问题预警系统", version="0.1.0")

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_INDEX = ROOT_DIR / "frontend" / "index.html"


@app.get("/api/health")
def health():
    return JSONResponse({"status": "ok", "project": "unicom-need14-broadband-fault"})


@app.get("/")
def index():
    if FRONTEND_INDEX.exists():
        return FileResponse(FRONTEND_INDEX)
    return JSONResponse({"message": "Frontend not built yet."})
