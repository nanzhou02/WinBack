@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "FX=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319"
if not exist "%FX%\csc.exe" set "FX=%SystemRoot%\Microsoft.NET\Framework\v4.0.30319"
if not exist "%FX%\csc.exe" (
  echo Windows .NET Framework 4.8 compiler not found. See README.md.
  goto failed
)
if not exist bin mkdir bin
if not exist bin goto failed
echo Building WinBack from local source files...
set "FLAGS=/nologo /noconfig /nostdlib+ /codepage:65001 /optimize+ /platform:anycpu /r:mscorlib.dll /r:System.dll /r:System.Core.dll"
"%FX%\csc.exe" %FLAGS% /lib:"%FX%","%FX%\WPF" /target:winexe /r:System.Drawing.dll /r:System.Windows.Forms.dll /out:bin\WinBackChild.exe ChildHost.cs
if errorlevel 1 goto failed
"%FX%\csc.exe" %FLAGS% /lib:"%FX%","%FX%\WPF" /target:winexe /r:System.Xaml.dll /r:WindowsBase.dll /r:PresentationCore.dll /r:PresentationFramework.dll /out:bin\WinBackDemo.exe Demo.cs
if errorlevel 1 goto failed
"%FX%\csc.exe" %FLAGS% /lib:"%FX%","%FX%\WPF" /target:exe /r:WindowsBase.dll /r:UIAutomationClient.dll /r:UIAutomationTypes.dll /r:System.Web.Extensions.dll /r:System.Xml.dll /r:System.Web.dll /r:System.Drawing.dll /out:bin\WinBack.exe Common.cs CheckPc.cs SessionGuard.cs Bridge.cs Capabilities.cs NoFocus.cs NativeEdit.cs Weixin.cs Scope.cs Router.cs Vision.cs Wgc.cs ChildClick.cs WinBack.cs
if errorlevel 1 goto failed
"%FX%\csc.exe" %FLAGS% /lib:"%FX%","%FX%\WPF" /target:winexe /main:WinBackPanel /r:System.Windows.Forms.dll /r:WindowsBase.dll /r:UIAutomationClient.dll /r:UIAutomationTypes.dll /r:System.Web.Extensions.dll /r:System.Xml.dll /r:System.Web.dll /r:System.Drawing.dll /out:bin\Panel.exe Panel.cs Common.cs CheckPc.cs SessionGuard.cs Bridge.cs Capabilities.cs NoFocus.cs NativeEdit.cs Weixin.cs Scope.cs Router.cs Vision.cs Wgc.cs ChildClick.cs WinBack.cs
if errorlevel 1 goto failed
if /i not "%~1"=="--build-only" start "" "%CD%\bin\Panel.exe"
popd
exit /b 0
:failed
echo Build failed. Close earlier WinBack windows and check the error above.
if /i not "%~1"=="--build-only" pause
popd
exit /b 1
