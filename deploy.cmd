@echo off
rem Deploys the Ollama LAN Manager to D:\Applications\OllamaLANManager
rem and (re)creates the Start Menu shortcut. Safe to re-run for updates.
setlocal
set SRC=%~dp0
set DEST=D:\Applications\OllamaLANManager

if not exist "%DEST%\app" mkdir "%DEST%\app"
copy /y "%SRC%app.py" "%DEST%\app\" >nul
robocopy "%SRC%static" "%DEST%\app\static" /MIR /NFL /NDL /NJH /NJS >nul
if errorlevel 8 ( echo static copy failed & exit /b 1 )

if not exist "%DEST%\runtime\Scripts\pythonw.exe" (
  echo Creating bundled runtime...
  python -m venv "%DEST%\runtime"
  "%DEST%\runtime\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r "%SRC%requirements.txt"
)

set ICON=%LOCALAPPDATA%\Programs\Ollama\ollama.exe,0
if not exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set ICON=%DEST%\runtime\Scripts\pythonw.exe,0

powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:APPDATA+'\Microsoft\Windows\Start Menu\Programs\Ollama LAN Manager.lnk'); $s.TargetPath='%DEST%\runtime\Scripts\pythonw.exe'; $s.Arguments='\"%DEST%\app\app.py\"'; $s.WorkingDirectory='%DEST%\app'; $s.IconLocation='%ICON%'; $s.Description='Ollama LAN Manager'; $s.Save()"

echo Installed to %DEST%  (Start Menu: "Ollama LAN Manager")
endlocal
