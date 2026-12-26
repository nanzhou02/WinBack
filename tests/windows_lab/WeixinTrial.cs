// Lab only. One known button in a new, unsigned-in, hash-pinned Weixin VM.
using System;
using System.Threading;
using System.Linq;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Windows.Automation;

internal static class WeixinTrial {
    [DllImport("user32.dll")] static extern bool ScreenToClient(IntPtr h,ref System.Drawing.Point p);
    [DllImport("user32.dll")] static extern IntPtr ChildWindowFromPointEx(IntPtr h,System.Drawing.Point p,uint flags);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h,out System.Drawing.Rectangle r);
    [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr h);
    [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW",SetLastError=true)]
    static extern IntPtr Send(IntPtr h,uint op,IntPtr a,IntPtr b,uint flags,uint timeout,out IntPtr response);

    static AutomationElement[] Buttons(Grant g) {
        var root=AutomationElement.FromHandle(new IntPtr(g.Hwnd));
        return root.FindAll(TreeScope.Descendants,new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Button))
            .Cast<AutomationElement>().Where(b=>b.Current.ProcessId==g.Pid && b.Current.IsEnabled &&
             !b.Current.IsPassword && !b.Current.IsOffscreen).ToArray();
    }
    static void Check(bool ok,string where) {
        if(!ok) throw new InvalidOperationException(where);
    }
    static void Layout(Grant g,List<string> log) {
        var h=new IntPtr(g.Hwnd);
        var root=AutomationElement.FromHandle(h);
        var all=root.FindAll(TreeScope.Descendants,Condition.TrueCondition);
        foreach(AutomationElement item in all) {
            var c=item.Current;
            if(!c.IsEnabled || c.IsOffscreen || c.IsPassword || c.ProcessId!=g.Pid) continue;
            var rect=c.BoundingRectangle;
            if(rect.IsEmpty) continue;
            var p=new System.Drawing.Point((int)rect.Left,(int)rect.Top);
            ScreenToClient(h,ref p);
            string label=c.Name ?? "";
            if(!System.Text.RegularExpressions.Regex.IsMatch(label,@"\A[a-zA-Z .\u4e00-\u9fff-]{1,56}\z")) label="(omitted)";
            log.Add(String.Format("{0} {1} {2},{3} {4}x{5} {6}",c.ControlType.Id,c.ClassName,p.X,p.Y,rect.Width,rect.Height,label));
            if(log.Count>58) break;
        }
    }
    public static object Run(Grant g) {
        var log=new List<string>();
        try {
            var h=new IntPtr(g.Hwnd);
            string target=Environment.GetEnvironmentVariable("WB_SWITCH")=="true"?"Transfer files only":"Network proxy settings";
            Check(g.App=="Weixin" && g.CanAct && g.ClassName=="Qt51514QWindowIcon" && g.ValidWindow() &&
                g.Related(true).Length==0 && Grant.IsWindowEnabled(h) && SessionGuard.PhysicalPixels(),"identity");
            var before=Buttons(g);
            System.Drawing.Rectangle size;
            GetClientRect(h,out size);
            log.Add("client="+size+" dpi="+GetDpiForWindow(h)+" target="+target);
            Layout(g,log);
            Check(before.Count(b=>b.Current.Name=="Network proxy settings")==1,"login");
            var names=before.Select(b=>b.Current.Name).ToArray();
            var e=before.Single(b=>b.Current.Name==target);
            var box=e.Current.BoundingRectangle;
            var p=new System.Drawing.Point((int)(box.X+box.Width/2),(int)(box.Y+box.Height/2));
            Check(!box.IsEmpty && box.Width>2 && box.Height>2 && ScreenToClient(h,ref p),"box");
            var child=ChildWindowFromPointEx(h,p,7);
            log.Add(String.Format("n={0} size={1}x{2} pos={3},{4} native={5} own={6} class={7}",
                before.Length,(int)box.Width,(int)box.Height,p.X,p.Y,e.Current.NativeWindowHandle!=0,child==h,e.Current.ClassName==""));
            Check((child==h || Grant.Owner(child)==g.Pid) && p.X>=0 && p.Y>=0 && p.X<1500 && p.Y<1500,"hit");
            var coordinate=new IntPtr(p.X|(p.Y<<16));
            IntPtr ret;
            var front=Grant.GetForegroundWindow();
            Check(Grant.Owner(front)>0 && Grant.Owner(front)!=g.Pid && Grant.Current().Id==g.Id &&
                g.ValidWindow() && e.Current.IsEnabled && e.Current.Name==target && box==e.Current.BoundingRectangle,"changed");
            bool move=Send(h,0x200,IntPtr.Zero,coordinate,0x23,800,out ret)!=IntPtr.Zero;
            Thread.Sleep(100);
            Check(move && Grant.Owner(Grant.GetForegroundWindow())!=g.Pid && g.ValidWindow() && box==e.Current.BoundingRectangle,"hover");
            bool down=Send(h,0x201,new IntPtr(1),coordinate,0x23,800,out ret)!=IntPtr.Zero;
            Thread.Sleep(65);
            bool up=false;
            if(Grant.Owner(h)==g.Pid) up=Send(h,0x202,IntPtr.Zero,coordinate,0x23,800,out ret)!=IntPtr.Zero;
            log.Add("down="+down+" up="+up);
            Thread.Sleep(1400);
            log.Add("alive="+g.ValidWindow()+" enabled="+Grant.IsWindowEnabled(h)+" owned="+g.Related(true).Length);
            log.Add("roots="+Grant.Windows().Count(w=>w.Pid==g.Pid));
            Layout(g,log);
            var after=Buttons(g);
            var namesAfter=after.Select(b=>b.Current.Name).ToArray();
            log.Add("buttons="+after.Length+" same="+names.SequenceEqual(namesAfter)+" still="+namesAfter.Contains(target));
            // Only known static English UI labels may leave this disposable desktop.
            foreach(var name in namesAfter.Where(n=>!names.Contains(n) &&
                System.Text.RegularExpressions.Regex.IsMatch(n,@"\A[A-Za-z .-]{1,42}\z"))) log.Add("new="+name);
        } catch(Exception ex) {log.Add("failure="+ex.GetType().Name+" at "+ex.TargetSite.Name);}
        return log.ToArray();
    }
}
