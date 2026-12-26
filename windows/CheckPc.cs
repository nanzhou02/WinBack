using System;
using System.Runtime.InteropServices;
using Microsoft.Win32;

// No access to user windows, app content, credentials or remote hosts.
internal static class CheckPc
{
    [DllImport("wtsapi32.dll")] static extern bool WTSIsChildSessionsEnabled(out bool enabled);
    static string Probe(Func<string> fn) {
        try {return fn();} catch(Exception ex) {return "未确认 ("+ex.GetBaseException().GetType().Name+")";}
    }
    static object OcrEngine() {
        Type ocr=Type.GetType("Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime",true);
        return ocr.GetMethod("TryCreateFromUserProfileLanguages",Type.EmptyTypes).Invoke(null,null);
    }
    internal static bool? OcrAvailable() {
        try { return OcrEngine()!=null; } catch (Exception) { return null; }
    }
    internal static bool? WgcAvailable() {
        try {
            var t=Type.GetType("Windows.Graphics.Capture.GraphicsCaptureSession, Windows.Graphics.Capture, ContentType=WindowsRuntime",true);
            return (bool)t.GetMethod("IsSupported").Invoke(null,null);
        } catch (Exception) { return null; }
    }
    public static void Report() {
        Console.WriteLine("WinBack 2  /  本机检查    仅读取环境，未更改配置");
        Console.WriteLine("Windows    "+Probe(delegate {
            const string key=@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion";
            return Registry.GetValue(key,"EditionID","?")+"  Build "+Registry.GetValue(key,"CurrentBuildNumber","?");
        }));
        Console.WriteLine("桌面       "+(SessionGuard.ConsoleId==SessionGuard.Here ? "本机主会话" :
            SessionGuard.IsChild()?"已验证子会话":"未识别或尚未配对"));
        Console.WriteLine("像素坐标   "+(SessionGuard.PhysicalPixels()?"支持":"不可用，视觉操作将暂停"));
        Console.WriteLine("本地 OCR   "+Probe(delegate {
            var engine=OcrEngine();
            Type ocr=Type.GetType("Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime",true);
            if(engine==null) return "当前用户未找到可用的 OCR 语言";
            var language=ocr.GetProperty("RecognizerLanguage").GetValue(engine,null);
            var info=Type.GetType("Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime",true);
            return "识别语言 "+info.GetProperty("LanguageTag").GetValue(language,null);
        }));
        Console.WriteLine("系统捕获   "+Probe(delegate {
            bool? available=WgcAvailable();
            return !available.HasValue?"未确认 WGC 支持":available.Value?"系统报告支持 WGC":"WGC 不可用";
        }));
        Console.WriteLine("子会话     "+Probe(delegate {
            bool enabled;
            if(!WTSIsChildSessionsEnabled(out enabled)) return "未能读取状态";
            return !enabled?"未启用":(SessionGuard.ChildId()>0?"已启用，发现活动连接":"已启用");
        }));
        Console.WriteLine("桌面组件   "+Probe(delegate {
            using(var k=Registry.ClassesRoot.OpenSubKey(@"CLSID\{A0C63C30-F08D-4AB4-907C-34905D770C7D}\InprocServer32"))
                return k==null?"未找到对应 ActiveX 注册项":"发现 Windows 远程桌面组件注册项";
        }));
        Console.WriteLine("这里只检查组件。请用 Test-Layers.cmd 验证真实界面、识别和授权。");
    }
}
