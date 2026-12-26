using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

// Called only for an OCR or image target confirmed by the caller. Never
// move or activate a window to make it clickable, or retry an uncertain click.
internal static class ChildClick
{
    [StructLayout(LayoutKind.Sequential)]
    private struct Point { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)]
    private struct GuiInfo {
        public int Size, Flags;
        public IntPtr Active, Focus, Capture, Menu, Move, Caret;
        public Rect CaretRect;
    }
    // The MOUSEINPUT member is the largest member of the union in INPUT.
    // Sequential layout accounts for its native pointer alignment on x86/x64.
    [StructLayout(LayoutKind.Sequential)]
    private struct Mouse {
        public int X, Y;
        public uint Data, Flags, Time;
        public UIntPtr Extra;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct Input { public uint Type; public Mouse Mouse; }

    [DllImport("kernel32.dll")] private static extern uint GetCurrentThreadId();
    [DllImport("kernel32.dll")] private static extern bool ProcessIdToSessionId(int pid, out int id);
    [DllImport("user32.dll")] private static extern IntPtr GetProcessWindowStation();
    [DllImport("user32.dll")] private static extern IntPtr GetThreadDesktop(uint thread);
    [DllImport("user32.dll")] private static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
    [DllImport("user32.dll")] private static extern bool CloseDesktop(IntPtr desktop);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    private static extern bool GetUserObjectInformation(IntPtr handle, int index, StringBuilder text,
        int size, out int needed);
    [DllImport("user32.dll")] private static extern IntPtr GetThreadDpiAwarenessContext();
    [DllImport("user32.dll")] private static extern bool AreDpiAwarenessContextsEqual(IntPtr a, IntPtr b);
    [DllImport("user32.dll")] private static extern bool GetClientRect(IntPtr hwnd, out Rect rect);
    [DllImport("user32.dll")] private static extern bool ClientToScreen(IntPtr hwnd, ref Point point);
    [DllImport("user32.dll")] private static extern bool GetClipCursor(out Rect area);
    [DllImport("user32.dll")] private static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32.dll")] private static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern bool GetGUIThreadInfo(uint thread, ref GuiInfo info);
    [DllImport("user32.dll")] private static extern int GetSystemMetrics(int key);
    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll", SetLastError=true)]
    private static extern uint SendInput(uint count, [In] Input[] inputs, int size);

    private static void Require(bool valid, string message) {
        if (!valid) throw new InvalidOperationException(message);
    }

    private static bool Named(IntPtr handle, string expected) {
        int needed;
        var text = new StringBuilder(128);
        return handle!=IntPtr.Zero && GetUserObjectInformation(handle,2,text,text.Capacity*2,out needed) &&
            String.Equals(text.ToString(),expected,StringComparison.OrdinalIgnoreCase);
    }

    private static void CheckDesktop() {
        // UOI_NAME = 2. Read-only access only. Never switch window station or desktop.
        IntPtr input = OpenInputDesktop(0,false,1); // DESKTOP_READOBJECTS
        try {
            Require(Named(GetProcessWindowStation(),"WinSta0") &&
                Named(GetThreadDesktop(GetCurrentThreadId()),"Default") && Named(input,"Default"),
                "无法确认当前为可交互的默认子桌面，已停止点击。");
        } finally { if (input!=IntPtr.Zero) CloseDesktop(input); }
        Require(AreDpiAwarenessContextsEqual(GetThreadDpiAwarenessContext(),new IntPtr(-4)),
            "无法确认物理像素坐标，已停止点击。");
    }

    private static bool Allowed(Grant g) {
        return g!=null && g.Id!=Guid.Empty && g.Pid>0 && g.Hwnd!=0 && g.CanAct && g.CanSee &&
            g.CanClick && g.AllowChild && g.UntilTicks>DateTime.UtcNow.Ticks;
    }

    private static void CheckAuthorization(Grant expected) {
        int sid;
        Require(SessionGuard.IsChild() && SessionGuard.Here!=SessionGuard.ConsoleId,
            "仅允许在活动且已验证的 Windows 子会话中点击。");
        Require(Allowed(expected), "子会话没有完整的读取、操作、点击和转发授权。");
        Grant g=Grant.Current();
        Require(Allowed(g) && expected.Id==g.Id && g.Hwnd==expected.Hwnd && g.Pid==expected.Pid &&
            g.Started==expected.Started && g.Title==expected.Title && g.ClassName==expected.ClassName &&
            g.App==expected.App && expected.ValidWindow() &&
            ProcessIdToSessionId(g.Pid,out sid) && sid==SessionGuard.Here,
            "子面板的授权或目标窗口已变化。");
        CheckDesktop();
    }

    // Address a pixel center inside the virtual screen, never a percentage
    // of the main monitor. Reject a layout with unaddressable pixels.
    private static int Absolute(int pixel, int origin, int extent) {
        long n=(long)pixel-origin;
        Require(extent>0 && extent<=65536 && n>=0 && n<extent, "点击点不在子桌面可用范围中。");
        return (int)((n*65536L+32768L)/extent);
    }

    private static readonly int[] MustBeUp = {
        0x01,0x02,0x04,0x05,0x06, // all mouse buttons
        0x10,0x11,0x12,0x5B,0x5C, // Shift, Control, Alt, Win
        0xA0,0xA1,0xA2,0xA3,0xA4,0xA5
    };

    private static IntPtr CheckTarget(Grant g, int x, int y, int width, int height, out Point normalized) {
        IntPtr h=new IntPtr(g.Hwnd);
        Rect bounds;
        Require(Grant.GetForegroundWindow()==h && Grant.Owner(h)==g.Pid && IsWindowVisible(h) &&
            !Grant.IsIconic(h) && Grant.IsWindowEnabled(h) && GetClientRect(h,out bounds) &&
            bounds.Left==0 && bounds.Top==0 && bounds.Right==width && bounds.Bottom==height,
            "授权窗口必须保持在子桌面前台，尺寸和可用状态也须保持不变。");

        Point p=new Point { X=x, Y=y };
        Rect clip;
        Require(ClientToScreen(h,ref p) && GetClipCursor(out clip) &&
            p.X>=clip.Left && p.X<clip.Right && p.Y>=clip.Top && p.Y<clip.Bottom,
            "点击点超出可用客户区或受到鼠标范围限制。");
        normalized=new Point {
            X=Absolute(p.X,GetSystemMetrics(76),GetSystemMetrics(78)),
            Y=Absolute(p.Y,GetSystemMetrics(77),GetSystemMetrics(79))
        };

        var gui=new GuiInfo { Size=Marshal.SizeOf(typeof(GuiInfo)) };
        Require(GetGUIThreadInfo(0,ref gui) && gui.Active==h && gui.Capture==IntPtr.Zero &&
            gui.Menu==IntPtr.Zero && gui.Move==IntPtr.Zero && (gui.Flags & 0x1E)==0,
            "子桌面存在菜单、拖动或鼠标捕获，已停止点击。");
        Require(GetSystemMetrics(23)==0, "子桌面交换了鼠标主次键，已停止点击。");
        foreach (int key in MustBeUp)
            Require((GetAsyncKeyState(key) & 0x8000)==0,"请松开子会话中的鼠标按键和组合键。");
        IntPtr hit=WindowFromPoint(p);
        Require(hit!=IntPtr.Zero && GetAncestor(hit,2)==h && Grant.Owner(hit)==g.Pid &&
            IsWindowVisible(hit) && Grant.IsWindowEnabled(hit) && Grant.GetForegroundWindow()==h,
            "点击点被遮挡、已禁用或不属于已授权的窗口。");
        return hit;
    }

    public static void Click(Grant g,int x,int y,int width,int height,Action verify) {
        Pointer(g,x,y,x,y,width,height,false,verify);
    }

    public static void Drag(Grant g,int x,int y,int endX,int endY,int width,int height,Action verify) {
        Require(endX>=0 && endX<width && endY>=0 && endY<height && (endX!=x || endY!=y),
            "请在同一预览内选择不同的拖动终点。");
        Pointer(g,x,y,endX,endY,width,height,true,verify);
    }

    private static void Pointer(Grant g,int x,int y,int endX,int endY,int width,int height,bool drag,Action verify) {
        Require(verify!=null && width>0 && height>0 && x>=0 && x<width && y>=0 && y<height,
            "请先完成授权校验并提供有效的识别位置。");
        var elapsed=Stopwatch.StartNew();
        CheckAuthorization(g);
        int distance=Math.Max(Math.Abs(endX-x),Math.Abs(endY-y));
        int count=drag ? Math.Min(64,Math.Max(1,(distance+7)/8)) : 0;
        const uint MoveAbsoluteVirtual=0x0001|0x8000|0x4000, LeftDown=0x0002, LeftUp=0x0004;
        var events=new Input[count+3];
        var path=new Point[count+1];
        IntPtr hit=IntPtr.Zero;
        for(int i=0;i<=count;i++) {
            Point p=new Point{X=x+(endX-x)*i/Math.Max(count,1),Y=y+(endY-y)*i/Math.Max(count,1)};
            path[i]=p;
            Point before;
            IntPtr current=CheckTarget(g,p.X,p.Y,width,height,out before);
            if(i==0) hit=current;
            Require(current==hit,"不跨控件或窗口拖动。");
            events[i==0?0:i+1]=new Input{Mouse=new Mouse{X=before.X,Y=before.Y,
                Flags=MoveAbsoluteVirtual | (drag ? 0x2000u : 0u)}};
        }
        events[1]=new Input{Mouse=new Mouse{Flags=LeftDown}};
        events[events.Length-1]=new Input{Mouse=new Mouse{Flags=LeftUp}};
        int size=Marshal.SizeOf(typeof(Input));
        verify(); // Parent must confirm. Re-check local state after its response.
        CheckAuthorization(g);
        for(int i=0;i<=count;i++) {
            Point after;
            Mouse before=events[i==0?0:i+1].Mouse;
            Require(CheckTarget(g,path[i].X,path[i].Y,width,height,out after)==hit &&
                after.X==before.X && after.Y==before.Y && elapsed.ElapsedMilliseconds<1500,
                "确认超时或路径已变化，请先查看子桌面。");
        }
        // A single serialized batch, strictly mouse input, no fallback or retry.
        uint inserted=SendInput((uint)events.Length,events,size);
        if (inserted!=events.Length)
            throw new InvalidOperationException("系统未完整接受点击，请人工检查子桌面及鼠标按键状态。不要自动重试。");
    }
}
