using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Threading;
using System.Threading.Tasks;

// Optional one-frame Windows Graphics Capture fallback. The caller checks the
// user's active, explicit grant before and after this method. No monitor target,
// desktop copy, focus changes, or capture-indicator overrides.
internal static class Wgc
{
    private const string Capture = "Windows.Graphics.Capture";
    private const int TimeoutMs = 2000;

    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)]
    private struct PointI { public int X, Y; }
    [ComImport, Guid("3628e81b-3cac-4c60-b7f4-23ce0e0c3356"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IItemInterop {
        [PreserveSig] int CreateForWindow(IntPtr hwnd, ref Guid iid, out IntPtr result);
    }

    [DllImport("combase.dll")] private static extern int RoInitialize(uint mode);
    [DllImport("combase.dll")] private static extern void RoUninitialize();
    [DllImport("user32.dll")] private static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] private static extern IntPtr GetDesktopWindow();
    [DllImport("user32.dll")] private static extern IntPtr GetShellWindow();
    [DllImport("user32.dll")] private static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern bool GetWindowDisplayAffinity(IntPtr hwnd, out uint flags);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] private static extern bool GetClientRect(IntPtr hwnd, out Rect rect);
    [DllImport("user32.dll")] private static extern bool ClientToScreen(IntPtr hwnd, ref PointI point);
    [DllImport("dwmapi.dll")] private static extern int DwmGetWindowAttribute(IntPtr hwnd, int key, out Rect rect, int bytes);
    [DllImport("d3d11.dll")] private static extern int CreateDirect3D11DeviceFromDXGIDevice(IntPtr dxgi, out IntPtr device);
    [DllImport("d3d11.dll")] private static extern int D3D11CreateDevice(IntPtr adapter, int driver, IntPtr software,
        int flags, IntPtr levels, int count, int sdk, out IntPtr device, IntPtr level, IntPtr context);

    private struct Bounds {
        public uint Pid, ThreadId;
        public Rectangle Frame, Client;
    }

    // The item's texture includes non-client pixels. Only accept a verified
    // one-to-one map to the visible DWM frame. No guessed borders or scaling.
    private static Bounds Measure(IntPtr hwnd, int w, int h, uint expectedPid) {
        Rect client, frame;
        PointI point = new PointI();
        uint pid, affinity;
        uint threadId = GetWindowThreadProcessId(hwnd, out pid);
        if (hwnd == IntPtr.Zero || pid != expectedPid || pid == 0 || threadId == 0 ||
            hwnd == GetDesktopWindow() || hwnd == GetShellWindow() || GetAncestor(hwnd, 2) != hwnd ||
            !IsWindowVisible(hwnd) || IsIconic(hwnd) || (GetWindowDisplayAffinity(hwnd, out affinity) && affinity != 0))
            throw new InvalidOperationException("目标窗口已变化、不可见或限制捕获。");
        if (w < 8 || h < 8 || !GetClientRect(hwnd, out client) || client.Right != w || client.Bottom != h ||
            !ClientToScreen(hwnd, ref point) || DwmGetWindowAttribute(hwnd, 9, out frame, 16) != 0)
            throw new InvalidOperationException("无法确认窗口客户区的物理像素边界。");
        Rectangle outer = Rectangle.FromLTRB(frame.Left, frame.Top, frame.Right, frame.Bottom);
        Rectangle inner = new Rectangle(point.X, point.Y, w, h);
        if (outer.Width > 8704 || outer.Height > 8704 || (long)outer.Width * outer.Height > 20000000 ||
            outer.Width < w || outer.Height < h || !outer.Contains(inner))
            throw new InvalidOperationException("窗口尺寸过大或客户区超出捕获范围。");
        return new Bounds { Pid=pid, ThreadId=threadId, Frame=outer, Client=inner };
    }

    private static void Verify(IntPtr hwnd, Bounds expected) {
        Bounds now = Measure(hwnd, expected.Client.Width, expected.Client.Height, expected.Pid);
        if (now.ThreadId != expected.ThreadId || now.Frame != expected.Frame || now.Client != expected.Client)
            throw new InvalidOperationException("捕获期间窗口位置或尺寸发生变化。");
    }

    private static object Device() {
        IntPtr d3d=IntPtr.Zero, dxgi=IntPtr.Zero, device=IntPtr.Zero;
        try {
            // D3D_DRIVER_TYPE_HARDWARE, or WARP when hardware is unavailable.
            int hr = D3D11CreateDevice(IntPtr.Zero, 1, IntPtr.Zero, 0x20, IntPtr.Zero, 0, 7, out d3d, IntPtr.Zero, IntPtr.Zero);
            if (hr < 0)
                Marshal.ThrowExceptionForHR(D3D11CreateDevice(IntPtr.Zero, 5, IntPtr.Zero, 0x20, IntPtr.Zero, 0, 7,
                    out d3d, IntPtr.Zero, IntPtr.Zero));
            Guid iid = new Guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c");
            Marshal.ThrowExceptionForHR(Marshal.QueryInterface(d3d, ref iid, out dxgi));
            Marshal.ThrowExceptionForHR(CreateDirect3D11DeviceFromDXGIDevice(dxgi, out device));
            return Marshal.GetObjectForIUnknown(device);
        } finally {
            if (device!=IntPtr.Zero) Marshal.Release(device);
            if (dxgi!=IntPtr.Zero) Marshal.Release(dxgi);
            if (d3d!=IntPtr.Zero) Marshal.Release(d3d);
        }
    }

    private static object WindowItem(Type type, IntPtr hwnd) {
        IItemInterop interop = (IItemInterop)WindowsRuntimeMarshal.GetActivationFactory(type);
        Guid iid = new Guid("79c3f95b-31f7-4ec2-a464-632ef5d30760");
        IntPtr item;
        Marshal.ThrowExceptionForHR(interop.CreateForWindow(hwnd, ref iid, out item));
        if (item == IntPtr.Zero) throw new InvalidOperationException("Windows 未提供此窗口的捕获对象。");
        try { return Marshal.GetObjectForIUnknown(item); }
        finally { Marshal.Release(item); }
    }

    private static Type Runtime(string ns, string name) {
        return Type.GetType(ns + "." + name + ", " + ns + ", ContentType=WindowsRuntime", true);
    }
    private static object Get(Type t, object target, string member) {
        PropertyInfo p = t.GetProperty(member);
        return p == null ? t.GetField(member).GetValue(target) : p.GetValue(target, null);
    }
    private static void Match(object size, Rectangle frame) {
        if ((int)Get(size.GetType(), size, "Width") != frame.Width ||
            (int)Get(size.GetType(), size, "Height") != frame.Height)
            throw new InvalidOperationException("窗口帧与实际边界不一致，已放弃捕获。");
    }
    private static InvalidOperationException TimeoutError() {
        return new InvalidOperationException("Windows 窗口捕获在两秒内未完成，未返回图像。");
    }
    private static int Remaining(Stopwatch clock) {
        long ms = TimeoutMs - clock.ElapsedMilliseconds;
        if (ms <= 0) throw TimeoutError();
        return (int)ms;
    }

    private static IDisposable CopySurface(Assembly runtime, Type bitmap, object surface, Stopwatch clock) {
        Type extensions=runtime.GetType("System.WindowsRuntimeSystemExtensions",true);
        foreach (MethodInfo method in extensions.GetMethods(BindingFlags.Public|BindingFlags.Static)) {
            if (method.Name!="AsTask" || !method.IsGenericMethodDefinition ||
                method.GetGenericArguments().Length!=1) continue;
            ParameterInfo[] args=method.GetParameters();
            if (args.Length!=2 || args[0].ParameterType.Name!="IAsyncOperation`1" ||
                args[1].ParameterType!=typeof(CancellationToken)) continue;
            Type source = Runtime("Windows.Graphics.DirectX.Direct3D11","IDirect3DSurface");
            using (var cancel = new CancellationTokenSource(Remaining(clock))) {
                object op = bitmap.GetMethod("CreateCopyFromSurfaceAsync",new Type[]{source}).Invoke(null,new object[]{surface});
                Task task=(Task)method.MakeGenericMethod(bitmap).Invoke(null,new object[]{op,cancel.Token});
                task.GetAwaiter().GetResult();
                return (IDisposable)Get(typeof(Task<>).MakeGenericType(bitmap), task, "Result");
            }
        }
        throw new InvalidOperationException("Windows 图形接口缺少异步传输支持。");
    }

    private static Bitmap Crop(Assembly runtime, Type type, object source, Bounds bounds) {
        int fw=bounds.Frame.Width, fh=bounds.Frame.Height;
        if ((int)Get(type,source,"PixelWidth") != fw || (int)Get(type,source,"PixelHeight") != fh ||
            Convert.ToInt32(Get(type,source,"BitmapPixelFormat")) != 87)
            throw new InvalidOperationException("图像尺寸或像素格式不匹配，已放弃捕获。");
        Type buffers=runtime.GetType("System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions",true);
        byte[] bytes=new byte[checked(fw*fh*4)];
        try {
            object buffer=buffers.GetMethod("AsBuffer",new Type[]{typeof(byte[])}).Invoke(null,new object[]{bytes});
            type.GetMethod("CopyToBuffer").Invoke(source,new object[]{buffer});
            int x=bounds.Client.Left-bounds.Frame.Left, y=bounds.Client.Top-bounds.Frame.Top;
            int w=bounds.Client.Width, h=bounds.Client.Height;
            Bitmap output=new Bitmap(w,h,PixelFormat.Format32bppRgb);
            try {
                BitmapData dst=output.LockBits(new Rectangle(0,0,w,h),ImageLockMode.WriteOnly,PixelFormat.Format32bppRgb);
                try {
                    for(int row=0;row<h;row++)
                        Marshal.Copy(bytes, checked(((row+y)*fw+x)*4), IntPtr.Add(dst.Scan0,row*dst.Stride),w*4);
                } finally { output.UnlockBits(dst); }
                return output;
            } catch { output.Dispose(); throw; }
        } finally { Array.Clear(bytes,0,bytes.Length); }
    }

    private static Bitmap CaptureFrame(IntPtr hwnd, Bounds bounds, Stopwatch clock) {
        Type sessionType=Runtime(Capture,"GraphicsCaptureSession");
        if (!(bool)sessionType.GetMethod("IsSupported").Invoke(null,null))
            throw new InvalidOperationException("当前 Windows 会话不支持图形捕获。");
        Type itemType=Runtime(Capture,"GraphicsCaptureItem");
        Type poolType=Runtime(Capture,"Direct3D11CaptureFramePool");
        Type frameType=Runtime(Capture,"Direct3D11CaptureFrame");
        Type format=Runtime("Windows.Graphics.DirectX","DirectXPixelFormat");
        Type bitmap=Runtime("Windows.Graphics.Imaging","SoftwareBitmap");
        Assembly runtime=Assembly.Load("System.Runtime.WindowsRuntime, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089");
        Remaining(clock);
        object item=WindowItem(itemType,hwnd);
        object size=Get(itemType,item,"Size");
        Match(size,bounds.Frame);
        using (IDisposable device=(IDisposable)Device())
        using (IDisposable pool=(IDisposable)poolType.GetMethod("CreateFreeThreaded").Invoke(null,
            new object[]{device,Enum.ToObject(format,87),1,size})) {
            MethodInfo next=poolType.GetMethod("TryGetNextFrame");
            IDisposable frame=null;
            try {
                using (IDisposable session=(IDisposable)poolType.GetMethod("CreateCaptureSession").Invoke(pool,new object[]{item})) {
                    Verify(hwnd,bounds);
                    Remaining(clock);
                    sessionType.GetMethod("StartCapture").Invoke(session,null);
                    while (frame==null) {
                        int delay=Math.Min(12,Remaining(clock));
                        frame=(IDisposable)next.Invoke(pool,null);
                        if (frame==null) Thread.Sleep(delay);
                    }
                }
                Match(Get(frameType,frame,"ContentSize"),bounds.Frame);
                using (IDisposable surface=(IDisposable)Get(frameType,frame,"Surface"))
                using (IDisposable copy=CopySurface(runtime,bitmap,surface,clock)) {
                    Verify(hwnd,bounds);
                    Remaining(clock);
                    return Crop(runtime,bitmap,copy,bounds);
                }
            } finally { if (frame!=null) frame.Dispose(); }
        }
    }

    internal static Bitmap CaptureClient(IntPtr hwnd, int width, int height) {
        uint pid;
        if (GetWindowThreadProcessId(hwnd,out pid)==0 || pid==0)
            throw new InvalidOperationException("窗口已关闭，无法捕获。");
        // Isolate graphics initialization from the caller's COM apartment.
        // The outer wait also bounds calls blocked by a graphics driver.
        Stopwatch clock=Stopwatch.StartNew();
        Bitmap image=null;
        Exception failure=null;
        bool expired=false;
        object gate=new object();
        Thread worker=new Thread(new ThreadStart(delegate {
            Bitmap local=null;
            try {
                IntPtr previous=SetThreadDpiAwarenessContext(new IntPtr(-4));
                if (previous==IntPtr.Zero) throw new InvalidOperationException("无法确认窗口的 DPI 坐标。");
                try {
                    Marshal.ThrowExceptionForHR(RoInitialize(1));
                    try {
                        Bounds bounds=Measure(hwnd,width,height,pid);
                        local=CaptureFrame(hwnd,bounds,clock);
                        Verify(hwnd,bounds);
                    } finally { RoUninitialize(); }
                } finally { SetThreadDpiAwarenessContext(previous); }
                lock (gate) { if (!expired) { image=local; local=null; } }
            } catch (Exception ex) { failure=ex; }
            finally { if (local!=null) local.Dispose(); }
        }));
        worker.IsBackground=true;
        worker.SetApartmentState(ApartmentState.MTA);
        worker.Start();
        if (!worker.Join(Math.Max(0,TimeoutMs-(int)clock.ElapsedMilliseconds))) {
            lock (gate) { expired=true; if (image!=null) image.Dispose(); }
            throw TimeoutError();
        }
        if (failure is InvalidOperationException) throw (InvalidOperationException)failure;
        if (failure!=null || image==null)
            throw new InvalidOperationException("Windows 无法捕获此窗口。请检查系统版本、图形支持与捕获权限。",failure);
        return image;
    }
}
