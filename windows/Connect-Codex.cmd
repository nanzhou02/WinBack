@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0.." || exit /b 1
if not exist ".agents\skills\winback\SKILL.md" goto missing
if not exist "windows\bin\WinBack.exe" goto build
if not exist "windows\bin\Panel.exe" goto build
if not exist "windows\bin\WinBackDemo.exe" goto build
"windows\bin\WinBack.exe" ready
if errorlevel 1 goto failed
"windows\bin\WinBack.exe" ready | "%SystemRoot%\System32\findstr.exe" /L /C:"panel_closed" >nul
if not errorlevel 1 start "" "%CD%\windows\bin\Panel.exe"
goto connect
:build
call windows\Start.cmd
if errorlevel 1 goto failed
:connect
echo In Codex, type $winback. Authorize the intended window in the panel yourself.
set "WB_CLI="
for %%F in (codex.exe codex.cmd) do if not defined WB_CLI set "WB_CLI=%%~$PATH:F"
if not defined WB_CLI goto manual
"%WB_CLI%" --cd .
popd
exit /b
:manual
echo Open this WinBack folder in your local Codex desktop app or IDE.
echo This launcher does not install software or change your configuration.
pause
popd
exit /b 0
:missing
echo Missing project skill. Extract the full WinBack project first.
goto error
:failed
echo Check the previous error. For upgrades, close old panels and rebuild with windows\Start.cmd.
:error
pause
popd
exit /b 1
