@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo ============================================================
echo   中国联通宽带障碍区域性智能分析与预警工作台 (V5)
echo   本机访问: http://127.0.0.1:8014/
echo   手机扫码快报: 点击页面右上角「手机扫码看报」自动识别局域网地址
echo   按 Ctrl+C 停止本地服务
echo ============================================================
start "" http://127.0.0.1:8014/
python -m uvicorn backend.app:app --host 0.0.0.0 --port 8014
if errorlevel 1 pause
