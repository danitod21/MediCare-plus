@echo off
setlocal
cd /d "%~dp0"
echo MediCare - Neon database setup
if not exist manage.py goto missing
if not exist requirements.txt goto missing
if not exist ".venv\Scripts\python.exe" (
    where py.exe >nul 2>&1
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
    if errorlevel 1 goto pythonerror
)
echo Installing project requirements...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed

:clipboard
echo.
echo Open Neon, choose the correct production branch, and click Connect.
echo Copy the full connection string. Return here and press any key.
pause >nul
powershell.exe -NoProfile -STA -Command "$ErrorActionPreference='Stop'; try { $raw=([string](Get-Clipboard -Raw)).Trim(); $uri=[uri]$raw; if ($uri.Scheme -notin 'postgres','postgresql' -or $uri.Host -notlike '*.neon.tech' -or $uri.UserInfo -notmatch '^[^:]+:.+$' -or $uri.UserInfo.Contains('*') -or $uri.AbsolutePath.Length -lt 2) { exit 3 } } catch { exit 3 }; Write-Host ('Applying Django migrations to ' + $uri.Host + $uri.AbsolutePath); $env:DATABASE_URL=$raw; & '.\.venv\Scripts\python.exe' manage.py migrate --noinput; exit $LASTEXITCODE"
if errorlevel 4 goto failed
if errorlevel 3 goto invalid
if errorlevel 1 goto failed
echo.
echo Database setup completed. If credentials changed, update DATABASE_URL
echo in Vercel Production and redeploy. Then register a test account.
pause
exit /b 0

:invalid
echo The clipboard needs a full Neon URL with its actual password.
echo Use the Copy button in the Neon Connect dialog.
choice /m "Try another copy"
if errorlevel 2 exit /b 1
goto clipboard

:missing
echo Keep this file beside manage.py and requirements.txt in the extracted project.
goto failed
:pythonerror
echo Install Python 3.12 for Windows with the Python launcher, then try again.
:failed
echo Setup did not finish. Review the message above.
pause
exit /b 1
