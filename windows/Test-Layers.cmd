@echo off
setlocal
pushd "%~dp0" || exit /b 1
chcp 65001 >nul
if not exist "bin\WinBack.exe" (
  echo 请先运行 Start.cmd，点击“打开演示”，勾选“允许填写和点击”和“允许窗口识别”，再点“授权操作”。
  pause
  popd
  exit /b 1
)
echo 仅测试已授权的 WinBack Demo。请在 4 秒内切换到记事本，保持打字 10 秒。
echo 不要关闭或最小化演示窗口。请在其他应用中打字，不要切回演示。
"bin\WinBack.exe" test-layers
set "status=%errorlevel%"
echo.
if "%status%"=="0" (
  echo 上述已授权项目通过。还请确认在其他程序中的输入没有中断。
) else (
  echo 测试未通过。请根据上方提示检查面板与演示窗口。
)
pause
popd
exit /b %status%
