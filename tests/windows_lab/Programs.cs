// Test fixture only. There is no parameter for an executable, PID, HWND,
// profile, URL, account or free-form text. The desktop dies with the job.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows.Automation;

internal static class Programs
{
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h,uint relation);
    [DllImport("user32.dll",EntryPoint="GetWindowLongW")] static extern int Style(IntPtr h,int i);
    static string Env(string name) { return Environment.GetEnvironmentVariable(name); }
    static string Quote(string s) { return "\"" + s + "\""; }

    // Only first-run privacy notices for our own fresh Viewer Mode instance.
    // Reject optional diagnostic sharing. Never handle accounts or activation.
    static void PrivacyNotices(Grant target) {
        var allowed=new System.Collections.Generic.Dictionary<string,string> {
            {"Microsoft respects your privacy","Next"},
            {"Getting better together","Don't send optional data"},
            {"Powering your experiences","Done"}
        };
        var root=new IntPtr(target.Hwnd);
        for(int step=0;step<5 && !Grant.IsWindowEnabled(root);step++) {
            var dialogs=target.Related(true);
            if(dialogs.Length!=1) break;
            var d=dialogs.Single();
            var h=new IntPtr(d.Hwnd);
            if(!d.ValidWindow() || !target.ValidWindow() || d.Pid!=target.Pid ||
                GetWindow(h,4)!=root || d.ClassName!="NUIDialog") break;
            string choice;
            if(!allowed.TryGetValue(d.Title,out choice)) break;
            allowed.Remove(d.Title);
            var notice=AutomationElement.FromHandle(h);
            var buttons=notice.FindAll(TreeScope.Descendants,
                new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Button));
            var candidates=buttons.Cast<AutomationElement>().Where(b=>b.Current.IsEnabled &&
                !b.Current.IsOffscreen && !b.Current.IsPassword &&
                b.Current.Name.Replace('’','\'')==choice).ToArray();
            if(!d.ValidWindow() || !target.ValidWindow() || GetWindow(h,4)!=root) break;
            object invoke;
            if(candidates.Length==1 && candidates[0].TryGetCurrentPattern(InvokePattern.Pattern,out invoke)) {
                if(candidates[0].Current.Name.Replace('’','\'')!=choice) break;
                Console.WriteLine("WINDOW notice "+choice);
                ((InvokePattern)invoke).Invoke();
            } else break;
            Foreground.Pump(2400);
        }
        Console.WriteLine("WINDOW viewer-enabled "+Grant.IsWindowEnabled(root));
    }

    static Grant Start(string app) {
        string lab=Path.Combine(Env("RUNNER_TEMP"),"wb-programs");
        string pf=Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        string office=Path.Combine(pf,@"Microsoft Office\root\Office16");
        string path, args="";
        bool writable=false;
        Directory.CreateDirectory(lab);
        bool viewer=app=="word" || app=="excel" || app=="powerpoint";
        if(viewer && !File.Exists(Path.Combine(lab,"office-ready")))
            throw new InvalidOperationException("Office viewer not prepared");
        switch(app) {
            case "chrome":
            case "chrome-app":
                path=Path.Combine(pf,@"Google\Chrome\Application\chrome.exe");
                string url=new Uri(Path.Combine(lab,"winback.html")).AbsoluteUri;
                args="--no-first-run --no-default-browser-check --disable-sync " +
                    "--user-data-dir="+Quote(Path.Combine(lab,app))+" "+(app=="chrome" ? "" : "--app=")+Quote(url);
                writable=true;
                break;
            case "notepad":
                path=Path.Combine(Environment.SystemDirectory,"notepad.exe");
                args=Quote(Path.Combine(lab,"winback.txt"));
                writable=true;
                break;
            case "demo":
                path=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"WinBackDemo.exe");
                writable=true;
                break;
            case "wechat":
                if(!File.Exists(Path.Combine(lab,"wx-ready"))) throw new InvalidOperationException("package not verified");
                path=Path.Combine(lab,"wx","[3.9.12.57]","WeChat.exe");
                break;
            case "word":
                path=Path.Combine(office,"WINWORD.EXE");
                args="/q /n "+Quote(Path.Combine(lab,"winback.docx"));
                break;
            case "excel":
                path=Path.Combine(office,"EXCEL.EXE");
                args="/x "+Quote(Path.Combine(lab,"winback.xlsx"));
                break;
            case "powerpoint":
                path=Path.Combine(office,"POWERPNT.EXE");
                args=Quote(Path.Combine(lab,"winback.pptx"));
                break;
            default: throw new InvalidOperationException("unknown application");
        }
        if(!File.Exists(path)) throw new InvalidOperationException("package absent");
        Console.WriteLine("VERSION "+FileVersionInfo.GetVersionInfo(path).FileVersion);
        DateTime since=DateTime.UtcNow.AddSeconds(-1);
        // A GUI child must not retain the lab's redirected stdin/stdout pipes.
        var start=new ProcessStartInfo(path,args) {UseShellExecute=true, WorkingDirectory=Path.GetDirectoryName(path)};
        using(var process=Process.Start(start)) {
            Foreground.Pump(writable ? (app.StartsWith("chrome")?5000:2400) : viewer ? 9000 : 21500);
            Grant[] matches, roots;
            int waits=0;
            do {
                Foreground.Pump(500);
                matches=Grant.Windows().Where(w=>w.Started>=since.Ticks &&
                    String.Equals(w.App,Path.GetFileNameWithoutExtension(path),StringComparison.OrdinalIgnoreCase) &&
                    String.Equals(SessionGuard.ProgramPath(w.Pid),path,StringComparison.OrdinalIgnoreCase)).ToArray();
                roots=matches.Where(w=>GetWindow(new IntPtr(w.Hwnd),4)==IntPtr.Zero &&
                    (!writable || (w.Pid==process.Id && w.Title.ToLowerInvariant().Contains("winback")))).ToArray();
            } while(roots.Length==0 && ++waits<24);
            foreach(var win in matches)
                Console.WriteLine("WINDOW "+win.ClassName+" root="+(GetWindow(new IntPtr(win.Hwnd),4)==IntPtr.Zero)
                    +" enabled="+Grant.IsWindowEnabled(new IntPtr(win.Hwnd))+" fixture="+win.Title.ToLowerInvariant().Contains("winback"));
            if(roots.Length!=1) throw new InvalidOperationException("root count="+roots.Length+" exited="+process.HasExited);
            var target=roots[0];
            if(app=="wechat") {
                foreach(var d in target.Related(true)) {
                    var dh=new IntPtr(d.Hwnd);
                    Console.WriteLine("WINDOW decoration class="+d.ClassName+" empty="+(d.Title=="")+
                        " enabled="+Grant.IsWindowEnabled(dh)+" style="+Style(dh,-16).ToString("X8")+
                        " ex="+Style(dh,-20).ToString("X8")+" leaf="+(GetWindow(dh,5)==IntPtr.Zero));
                }
            }
            Console.WriteLine("WINDOW active-at-start="+(Grant.GetForegroundWindow()==new IntPtr(target.Hwnd)));
            if(viewer && target.Title.ToLowerInvariant().Contains("winback") &&
                !Grant.IsWindowEnabled(new IntPtr(target.Hwnd))) {
                PrivacyNotices(target);
                // First-run privacy notices change Word's title. Before the
                // grant exists, re-read only our exact same synthetic window.
                Foreground.Pump(2500);
                target=Grant.Windows().Single(w=>w.Hwnd==target.Hwnd && w.Pid==target.Pid &&
                    w.Started==target.Started && w.ClassName==target.ClassName &&
                    w.Title.ToLowerInvariant().Contains("winback") && w.ValidWindow());
            }
            if(viewer && (!target.Title.ToLowerInvariant().Contains("winback") ||
                !Grant.IsWindowEnabled(new IntPtr(target.Hwnd)))) throw new InvalidOperationException("viewer blocked");
            target.CanAct=writable || viewer;
            target.FollowTitle=writable;
            target.FollowDialogs=false;
            return target;
        }
    }

    [STAThread]
    static int Main(string[] args) {
        if(Env("WB_LAB")!="github-hosted" || Env("GITHUB_ACTIONS")!="true" ||
            Env("GITHUB_EVENT_NAME")!="workflow_dispatch" || SessionGuard.Here!=SessionGuard.ConsoleId ||
            !SessionGuard.Active(SessionGuard.Here) || !Environment.UserInteractive || args.Length!=1) return 2;
        try {
            Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new System.Text.UTF8Encoding(false)) { AutoFlush=true });
            SessionGuard.InitDpi();
            using(var test=new Foreground()) {
                // Model the user opening the page before leaving it in the background.
                test.Establish();
                Grant target=Start(args[0]);
                if(!Grant.SelectSlot("lab-"+Guid.NewGuid().ToString("N"))) return 2;
                Grant.BeginPanel();
                try { return test.Measure(target,args[0]); }
                finally { Grant.EndPanel(); }
            }
        } catch(Exception ex) {
            Console.WriteLine("SETUP "+ex.GetType().Name+" "+ex.Message);
            return 2;
        }
    }
}
