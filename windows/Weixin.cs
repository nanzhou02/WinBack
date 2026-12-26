using System;
using System.Diagnostics;
using System.Drawing;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Automation;

// Weixin's pre-login buttons advertise Invoke, but the legacy default action
// has no effect and Invoke may activate the app. Support only two reversible
// transitions. There is no public point/message parameter or generic fallback.
internal static partial class WinBack
{
    const string WeixinRoute="weixin-button";
    const string WeixinProvider="Weixin.WM_LBUTTONDOWN+WM_LBUTTONUP";
    const string WeixinVersion="4.2.2.13";
    const string WeixinWarning="微信登录窗口仅支持已验证版本的网络代理设置和返回。无法核实页面或控件，已停止。";

    static bool IsWeixin(Grant target) {
        return String.Equals(target.App,"Weixin",StringComparison.OrdinalIgnoreCase);
    }
    static bool ProxyLabel(Row r) {
        return r.name=="Network proxy settings" || r.name=="网络代理设置";
    }
    static bool TransferLabel(Row r) {
        return r.name=="Transfer files only" || r.name=="仅传输文件";
    }
    static bool QtControl(Row r,string type,string cls) {
        var c=r.element.Current;
        return r.type==type && c.ClassName=="mmui::"+cls && c.FrameworkId=="Qt" &&
            c.ProcessId==g.Pid && c.NativeWindowHandle==0 && !c.IsPassword && !c.IsOffscreen && c.IsEnabled;
    }

    // Apply the restriction before resolving UIA keys, name matches or OCR.
    // A login-like but incomplete view is read-only. A lone Back or Close
    // button in unrelated windows must never select this provider.
    static void RestrictWeixin(Inventory inv) {
        var rows=inv.rows;
        // A chat message whose text happens to match one of these names
        // does not turn a signed-in window into the login screen.
        if(!rows.Any(r=>(r.type=="Button" && (ProxyLabel(r) || TransferLabel(r))) ||
            (r.type=="CheckBox" && (r.name=="Use proxy" || r.name=="使用代理"))) &&
            !(rows.Any(r=>r.type=="Text" && (r.name=="Scan to log in" || r.name=="扫码登录")) &&
              rows.Any(r=>r.type=="Button" && (r.name=="QR Code" || r.name=="二维码")))) return;
        inv.weixinRestricted=true;
        var buttons=rows.Where(r=>r.type=="Button" && r.actions.Contains("invoke")).ToList();
        foreach(var row in rows) row.actions.RemoveAll(a=>a!="read");
        if(inv.partial || inv.password || inv.skipped!=0 || g.ClassName!="Qt51514QWindowIcon" ||
           (scoped!=null && scoped.modal)) return;
        try {
            if(SessionGuard.ProgramVersion(g.Pid)!=WeixinVersion) return;
            var open=buttons.Where(ProxyLabel).ToArray();
            var back=buttons.Where(r=>r.name=="Back" || r.name=="返回").ToArray();
            Row target=null;
            if(open.Length==1 && back.Length==0 &&
                buttons.Count(TransferLabel)==1 &&
                QtControl(buttons.Single(TransferLabel),"Button","XButton") &&
                buttons.Count(r=>QtControl(r,"Button","XImageView"))==1 &&
                !rows.Any(r=>r.type=="CheckBox")) {
                target=open[0];
            } else if(open.Length==0 && back.Length==1 && !rows.Any(TransferLabel) &&
                rows.Count(r=>ProxyLabel(r) && QtControl(r,"Text","XTextView"))==1 &&
                rows.Count(r=>(r.name=="Use proxy" || r.name=="使用代理") &&
                    QtControl(r,"CheckBox","XSwitchButton"))==1 &&
                buttons.Count(r=>(r.name=="Save" || r.name=="保存") && QtControl(r,"Button","XOutlineButton"))==1) {
                target=back[0];
            }
            if(target!=null && QtControl(target,"Button","XButton")) {
                target.weixinPage=open.Length==1 ? "login" : "proxy";
                target.actions.Add("invoke");
            }
        } catch(Exception) {
            // Reading controls is still useful on unrecognized builds.
        }
    }

    [DllImport("user32.dll")] static extern bool ScreenToClient(IntPtr h,ref Point point);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h,out Rectangle rect);
    [DllImport("user32.dll")] static extern IntPtr ChildWindowFromPointEx(IntPtr h,Point point,uint flags);
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    [StructLayout(LayoutKind.Sequential)]
    struct GuiState {
        public int size,flags;
        public IntPtr active,focus,capture,menu,move,caret;
        public Rectangle caretBounds;
    }
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint thread,ref GuiState info);
    [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW")]
    static extern IntPtr SendWeixinButton(IntPtr h,uint msg,IntPtr w,IntPtr l,uint flags,uint timeout,out IntPtr result);

    sealed class ButtonBinding {
        internal string signature;
        internal IntPtr position;
    }

    static bool PointerAvailable() {
        var state=new GuiState {size=Marshal.SizeOf(typeof(GuiState))};
        // Respect an in-progress drag, menu, window move or mouse capture,
        // including a capture that outlives a physical button press.
        return GetGUIThreadInfo(0,ref state) && state.active!=IntPtr.Zero &&
            state.capture==IntPtr.Zero && state.menu==IntPtr.Zero && state.move==IntPtr.Zero &&
            (state.flags & 0x1E)==0 && GetAsyncKeyState(1)>=0 && GetAsyncKeyState(2)>=0 &&
            GetAsyncKeyState(4)>=0 && GetAsyncKeyState(5)>=0 && GetAsyncKeyState(6)>=0;
    }

    static ButtonBinding WeixinButton(Row row,Inventory inv) {
        IntPtr h=new IntPtr(g.Hwnd);
        Check(!child && IsWeixin(g) && inv.weixinRestricted && row.weixinPage!=null &&
            (scoped==null || !scoped.modal) && SessionGuard.PhysicalPixels() &&
            g.ValidWindow() && g.Related(false).Length==1 && g.Related(true).Length==0 &&
            Grant.IsWindowEnabled(h) && !Grant.IsIconic(h) &&
            NoPasswordControl(AutomationElement.FromHandle(h)) &&
            QtControl(row,"Button","XButton") && Describe(row.element).key==row.key,WeixinWarning);
        var rect=row.element.Current.BoundingRectangle;
        Check(!rect.IsEmpty && rect.Width>=4 && rect.Height>=4 && rect.Width<=256 && rect.Height<=256,
            "无法确认微信按钮边界。");
        var topLeft=new Point(checked((int)Math.Floor((double)rect.Left)),checked((int)Math.Floor((double)rect.Top)));
        var bottomRight=new Point(checked((int)Math.Ceiling((double)rect.Right)),checked((int)Math.Ceiling((double)rect.Bottom)));
        var center=new Point(checked((int)Math.Floor(rect.Left+rect.Width/2.0)),checked((int)Math.Floor(rect.Top+rect.Height/2.0)));
        Check(!inv.rows.Any(r=>r.key!=row.key && !r.offscreen &&
            (r.type=="Button" || r.type=="Edit" || r.type=="CheckBox" || r.type=="Hyperlink") &&
            !(r.parentButton==row.key && QtControl(r,"Button","XImage")) &&
            r.element.Current.BoundingRectangle.Contains(center.X,center.Y)),"微信按钮被其他控件覆盖。");
        Rectangle client;
        Check(GetClientRect(h,out client) && ScreenToClient(h,ref topLeft) && ScreenToClient(h,ref bottomRight) &&
            ScreenToClient(h,ref center) && topLeft.X>=0 && topLeft.Y>=0 &&
            bottomRight.X<=client.Width && bottomRight.Y<=client.Height &&
            center.X>topLeft.X && center.Y>topLeft.Y && center.X<bottomRight.X && center.Y<bottomRight.Y &&
            center.X<=32767 && center.Y<=32767 && ChildWindowFromPointEx(h,center,0)==h,
            "微信按钮不在授权客户区内或被子窗口遮挡。");
        return new ButtonBinding {
            position=new IntPtr(center.X | center.Y<<16),
            signature=HashText(WeixinVersion,row.weixinPage,row.key,client.Width,client.Height,
                topLeft.X,topLeft.Y,bottomRight.X,bottomRight.Y,center.X,center.Y)
        };
    }

    static void NavigateWeixin(Plan p) {
        SubmitGuarded(delegate(Action confirm) {
            var inv=Scan();
            Row live=Unique(inv,p.key);
            Check(p.op=="click" && live.weixinPage==p.row.weixinPage && live.actions.Contains("invoke"),WeixinWarning);
            var bound=WeixinButton(live,inv);
            Check(bound.signature==p.signature,"按钮位置或页面已变化，请重新扫描。");
            var h=new IntPtr(g.Hwnd);
            Check(PointerAvailable(),"鼠标正被占用或无法核实，已停止后台点击。");
            confirm();
            IntPtr unused;
            bool down=SendWeixinButton(h,0x0201,new IntPtr(1),bound.position,0x23,800,out unused)!=IntPtr.Zero;
            // A timed-out press can still have reached Qt. Always pair it on
            // the same live HWND, without retrying or redirecting the press.
            bool up=Grant.Owner(h)==g.Pid && g.ValidWindow() &&
                SendWeixinButton(h,0x0202,IntPtr.Zero,bound.position,0x23,800,out unused)!=IntPtr.Zero;
            Check(down && up,"微信按钮消息未确认，请人工核对，勿重复执行。");
            string expected=live.weixinPage=="login" ? "proxy" : "login";
            var clock=Stopwatch.StartNew();
            do {
                Thread.Sleep(85);
                CheckGrant(true);
                var after=Scan();
                if(after.rows.Count(r=>r.weixinPage==expected)==1 &&
                    !after.rows.Any(r=>r.key==p.key) && g.Related(true).Length==0) return;
            } while(clock.ElapsedMilliseconds<1800);
            throw new InvalidOperationException("微信页面变化未核实，已停止。请人工检查，勿再次提交。");
        });
    }
}
