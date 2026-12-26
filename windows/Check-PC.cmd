@echo off
setlocal
pushd "%~dp0" || exit /b 1
chcp 65001 >nul
if not exist "bin\WinBack.exe" (
  echo 请先运行 Start.cmd 生成本机工具。
  pause
  popd
  exit /b 1
)
"bin\WinBack.exe" doctor
pause
popd
