@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ==================================================
echo   Social Batch Downloader - Local Launcher
echo ==================================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Chua thay .venv. Dang tao moi truong ao Python...
    where python >nul 2>&1
    if errorlevel 1 (
        echo [LOI] Khong tim thay lenh python trong PATH. Vui long cai Python 3.10+ va thu lai.
        pause
        exit /b 1
    )
    python -m venv .venv
    if errorlevel 1 (
        echo [LOI] Khong the tao .venv.
        pause
        exit /b 1
    )
    echo [1/3] Dang cai dat thu vien Python tu requirements.txt...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [LOI] Cai dat requirements.txt that bai.
        pause
        exit /b 1
    )
) else (
    echo [1/3] Da tim thay moi truong Python .venv.
)

if not exist "frontend\dist\index.html" (
    echo [2/3] Chua thay frontend\dist\index.html.
    where npm >nul 2>&1
    if not errorlevel 1 (
        echo [2/3] Dang build giao dien web tu frontend\...
        pushd frontend
        if not exist "node_modules" (
            call npm install
            if errorlevel 1 (
                popd
                echo [LOI] npm install that bai.
                pause
                exit /b 1
            )
        )
        call npm run build
        if errorlevel 1 (
            popd
            echo [LOI] npm run build that bai.
            pause
            exit /b 1
        )
        popd
    ) else (
        echo [CANH BAO] Khong tim thay npm trong PATH de build frontend\dist\index.html.
    )
) else (
    echo [2/3] Da san sang frontend\dist\index.html.
)

where ffmpeg >nul 2>&1
if errorlevel 1 (
    echo [CANH BAO] Khong tim thay ffmpeg trong PATH. Gop video/am thanh 1080p+ co the bi han che.
)

echo [3/3] Dang khoi chay server cuc bo tai http://127.0.0.1:8765 ...
".venv\Scripts\python.exe" -m app.server
if errorlevel 1 (
    echo [LOI] Server dung dot ngot.
    pause
    exit /b 1
)
