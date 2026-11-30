@echo off
chcp 65001 >nul
setlocal
title nightcut Installation

rem ===================================================================
rem  nightcut - Installation fuer Windows 10/11
rem  Installiert Git, ffmpeg, Ollama und uv (per winget), holt nightcut
rem  von GitHub, richtet die Python-Umgebung ein und laedt die KI-Modelle.
rem  Einfach doppelklicken. Erneut ausfuehren = Update.
rem ===================================================================

set "REPO=https://github.com/Nilson89/nightcut.git"
set "VISION_MODEL=qwen2.5vl:7b"
set "EDIT_MODEL=qwen3:14b"

echo.
echo  =============================================
echo   nightcut Installation
echo  =============================================
echo.
echo  Das Skript installiert Git, ffmpeg, Ollama und uv,
echo  holt nightcut von GitHub und laedt die KI-Modelle.
echo  Benoetigt etwa 25 GB freien Speicher und eine Internetverbindung.
echo  Je nach Leitung dauert das 15 bis 60 Minuten.
echo.
pause

rem --- Voraussetzungen ------------------------------------------------
where winget >nul 2>&1
if errorlevel 1 (
    echo.
    echo  [FEHLER] winget wurde nicht gefunden.
    echo  Installiere den "App-Installer" aus dem Microsoft Store und starte das Skript erneut.
    goto :fail
)

call :gpukind
if "%TORCH%"=="rocm" goto :gpuamd
where nvidia-smi >nul 2>&1
if errorlevel 1 (
    echo.
    echo  [WARNUNG] Keine NVIDIA-Grafikkarte bzw. kein NVIDIA-Treiber gefunden,
    echo  und auch keine AMD Radeon RX 7000/9000.
    echo  nightcut braucht eine NVIDIA-GPU mit 16 GB VRAM und einen aktuellen Treiber
    echo  oder eine Radeon RX 7000/9000. Ohne laeuft vieles nur langsam auf der CPU.
    echo.
    pause
) else (
    echo.
    echo  Gefundene Grafikkarte:
    nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
)
goto :gpudone
:gpuamd
echo.
echo  Gefundene Grafikkarte: %GPUNAME%
echo  nightcut nutzt die Radeon mit AMDs PyTorch ^(ROCm^).
:gpudone

rem --- 1. Programme -----------------------------------------------------
echo.
echo  [1/5] Programme pruefen und installieren ...
call :ensure git    Git.Git        "Git"     || goto :fail
call :ensure ffmpeg Gyan.FFmpeg    "ffmpeg"  || goto :fail
call :ensure ollama Ollama.Ollama  "Ollama"  || goto :fail
call :ensure uv     astral-sh.uv   "uv"      || goto :fail
call :refreshpath

for %%T in (git ffmpeg ollama uv) do (
    where %%T >nul 2>&1 || (
        echo  [FEHLER] %%T ist installiert, aber noch nicht im PATH.
        echo  Bitte das Fenster schliessen und install.bat noch einmal starten.
        goto :fail
    )
)

rem --- 2. Zielordner ----------------------------------------------------
rem Desktop, ausser er wird von OneDrive synchronisiert (sonst laedt OneDrive
rem die mehrere GB grosse Python-Umgebung hoch). Dann C:\nightcut + Verknuepfung.
for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"`) do set "DESKTOP=%%D"
set "TARGET=%DESKTOP%\nightcut"
set "SHORTCUT="
echo "%DESKTOP%" | findstr /i "OneDrive" >nul && (
    set "TARGET=C:\nightcut"
    set "SHORTCUT=1"
)

echo.
echo  [2/5] nightcut nach "%TARGET%" holen ...
if exist "%TARGET%\.git" (
    echo  Schon vorhanden, hole Updates ...
    git -C "%TARGET%" pull --ff-only || goto :fail
) else (
    if exist "%TARGET%" (
        echo  [FEHLER] "%TARGET%" existiert schon, ist aber kein nightcut-Repository.
        echo  Bitte umbenennen oder loeschen und das Skript erneut starten.
        goto :fail
    )
    git clone "%REPO%" "%TARGET%" || goto :fail
)

if defined SHORTCUT (
    powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%DESKTOP%\nightcut.lnk'); $s.TargetPath='%TARGET%'; $s.Save()" >nul
    echo  Desktop liegt in OneDrive: nightcut liegt in C:\nightcut, Verknuepfung auf dem Desktop.
)

rem --- 3. Python-Umgebung -----------------------------------------------
echo.
if "%TORCH%"=="rocm" (
    echo  [3/5] Python-Umgebung einrichten ^(Python 3.12, PyTorch mit ROCm fuer AMD, ca. 6 GB^) ...
) else (
    echo  [3/5] Python-Umgebung einrichten ^(Python, PyTorch mit CUDA, ca. 5 GB^) ...
)
pushd "%TARGET%"
call :syncenv "%TARGET%" || (popd & goto :fail)
popd

rem --- 4. Ollama-Modelle --------------------------------------------------
echo.
echo  [4/5] KI-Modelle fuer Ollama laden (ca. 15 GB) ...
ollama list >nul 2>&1
if errorlevel 1 (
    echo  Starte Ollama ...
    start "" /min ollama serve
    call :waitollama || goto :fail
)
ollama pull %VISION_MODEL% || goto :fail
ollama pull %EDIT_MODEL%   || goto :fail

rem --- 5. Test ----------------------------------------------------------
echo.
echo  [5/5] Kurzer Test ...
pushd "%TARGET%"
uv run --no-sync nightcut profiles || (popd & goto :fail)
popd

echo.
echo  =============================================
echo   Fertig! nightcut liegt in:
echo   %TARGET%
echo  =============================================
echo.
echo  So startest du deine erste Aufnahme (Eingabeaufforderung im Ordner oben):
if "%TORCH%"=="rocm" (
    echo    nightcut run "D:\Aufnahmen\session.mkv" --profile bf6
    echo  Mit AMD Radeon immer "nightcut ..." statt "uv run nightcut ..." verwenden.
) else (
    echo    uv run nightcut run "D:\Aufnahmen\session.mkv" --profile bf6
)
echo.
echo  Das Whisper-Modell fuer die Transkription wird beim ersten Lauf geladen.
echo  Anleitung: README.de.md im nightcut-Ordner.
echo.
pause
exit /b 0

rem ===================================================================
:gpukind
rem Welches PyTorch? NVIDIA (oder keine passende Karte): CUDA, wie bisher.
rem AMD Radeon RX 7000/9000 ohne NVIDIA: AMDs PyTorch mit ROCm, damit Whisper auf der Radeon laeuft.
rem Die Liste der Karten folgt AMDs Windows-Unterstuetzung (RDNA3 gfx1100/1101, RDNA4 gfx1200/1201).
set "TORCH=cuda"
set "GPUNAME="
where nvidia-smi >nul 2>&1 && exit /b 0
for /f "usebackq delims=" %%G in (`powershell -NoProfile -Command "(Get-CimInstance Win32_VideoController | Where-Object { $_.Name -match 'Radeon.*(RX 9\d{3}|RX 7[789]\d{2}|AI PRO R9\d{3}|PRO W7[789]\d{2})' } | Select-Object -First 1).Name"`) do set "GPUNAME=%%G"
if defined GPUNAME set "TORCH=rocm"
exit /b 0

:syncenv
rem %1 = nightcut-Ordner. Python-Umgebung passend zur Grafikkarte einrichten.
if "%TORCH%"=="rocm" goto :syncrocm
uv sync || exit /b 1
if exist "%~1\nightcut.cmd" del /q "%~1\nightcut.cmd" >nul 2>&1
exit /b 0
:syncrocm
uv sync --python 3.12 --no-default-groups --group rocm || exit /b 1
rem Ein normales "uv run" wuerde wieder CUDA-PyTorch holen. nightcut.cmd startet mit ROCm.
> "%~1\nightcut.cmd" echo @echo off
>> "%~1\nightcut.cmd" echo rem Angelegt von install.bat/update.bat fuer AMD Radeon: startet nightcut mit AMDs PyTorch ^(ROCm^).
rem AMDs Paket enthaelt nur das Ziel "custom". So fragt es nicht erst offload-arch, das an einem
rem Leerzeichen im Pfad scheitert, etwa im Benutzernamen, und eine verwirrende Meldung ausgibt.
>> "%~1\nightcut.cmd" echo set "ROCM_SDK_TARGET_FAMILY=custom"
>> "%~1\nightcut.cmd" echo uv run --project "%%~dp0." --no-default-groups --group rocm nightcut %%*
exit /b 0

:ensure
rem %1 = Befehl, %2 = winget-ID, %3 = Anzeigename
where %1 >nul 2>&1
if not errorlevel 1 (
    echo   - %~3 ist schon installiert.
    exit /b 0
)
echo   - Installiere %~3 ...
winget install --id %2 -e --source winget --accept-package-agreements --accept-source-agreements --silent
if errorlevel 1 (
    call :refreshpath
    where %1 >nul 2>&1 && exit /b 0
    echo  [FEHLER] %~3 konnte nicht installiert werden.
    exit /b 1
)
exit /b 0

:refreshpath
rem Neue PATH-Eintraege der Installer in dieses Fenster uebernehmen.
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%P"
exit /b 0

:waitollama
for /l %%i in (1,1,30) do (
    ollama list >nul 2>&1 && exit /b 0
    timeout /t 2 /nobreak >nul
)
echo  [FEHLER] Ollama startet nicht. Starte Ollama einmal per Hand und fuehre install.bat erneut aus.
exit /b 1

:fail
echo.
echo  Installation abgebrochen. Die Meldung oben zeigt, was schiefging.
echo  install.bat kann einfach noch einmal gestartet werden.
echo.
pause
exit /b 1
