using System;
using System.Collections;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading.Tasks;

// Local client-area capture and Windows OCR. The caller must validate its
// grant and privacy checks before capture and before returning any data.
public static class Vision
{
    public sealed class Word {
        public string text;
        public int x, y, w, h, line;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int left, top, right, bottom; }

    [DllImport("user32.dll")] private static extern bool GetClientRect(IntPtr window, out Rect bounds);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] private static extern IntPtr GetDesktopWindow();
    [DllImport("user32.dll")] private static extern IntPtr GetShellWindow();
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32.dll")] private static extern bool GetWindowDisplayAffinity(IntPtr window, out uint affinity);
    [DllImport("user32.dll")] private static extern bool PrintWindow(IntPtr window, IntPtr dest, uint flags);
    private const uint ClientOnly=1, RenderFullContent=2;

    private static Size Client(IntPtr window, out uint pid) {
        Rect r;
        uint affinity;
        pid=0;
        if (window==IntPtr.Zero || window==GetDesktopWindow() || window==GetShellWindow() ||
            !IsWindowVisible(window) || IsIconic(window) ||
            GetWindowThreadProcessId(window,out pid)==0 || pid==0 || !GetClientRect(window,out r))
            throw new InvalidOperationException("目标窗口不可见或已最小化，无法读取客户区。");
        if (GetWindowDisplayAffinity(window,out affinity) && affinity!=0)
            throw new InvalidOperationException("目标窗口限制捕获，已停止。");
        if (r.right<8 || r.bottom<8 || r.right>8192 || r.bottom>8192 || (long)r.right*r.bottom>18000000)
            throw new InvalidOperationException("客户区尺寸不合适，请调整窗口大小。");
        return new Size(r.right,r.bottom);
    }

    // Returned bitmap belongs to the caller. PrintWindow asks only this HWND
    // to draw into our memory DC. Never fall back to copying screen pixels.
    public static Bitmap Capture(IntPtr hwnd) {
        uint pid, after;
        Size size=Client(hwnd,out pid);
        Bitmap bitmap=new Bitmap(size.Width,size.Height,PixelFormat.Format32bppRgb);
        try {
            bool drawn;
            using (Graphics g=Graphics.FromImage(bitmap)) {
                g.Clear(Color.Black);
                IntPtr dc=g.GetHdc();
                try { drawn=PrintWindow(hwnd,dc,ClientOnly|RenderFullContent); }
                finally { g.ReleaseHdc(dc); }
            }
            if (Client(hwnd,out after)!=size || after!=pid)
                throw new InvalidOperationException("捕获时窗口或尺寸发生变化，请重新检查。");
            if(drawn) {
                try { Pixels(bitmap,false); }
                catch(InvalidOperationException) { drawn=false; }
            }
            if(!drawn) {
                bitmap.Dispose();
                bitmap=Wgc.CaptureClient(hwnd,size.Width,size.Height);
                if (Client(hwnd,out after)!=size || after!=pid)
                    throw new InvalidOperationException("捕获时窗口或尺寸发生变化，请重新检查。");
                Pixels(bitmap,false);
            }
            return bitmap;
        } catch {
            bitmap.Dispose();
            throw;
        }
    }

    // Also reject uniform/near-uniform frames common with unsupported GPU views.
    // Read 32-bit color in top-down BGRA order, ignoring the unused alpha channel.
    private static byte[] Pixels(Bitmap b,bool keep) {
        int width=b.Width, height=b.Height, stride=checked(width*4);
        byte[] data=new byte[keep?checked(stride*height):stride];
        bool success=false;
        try {
            BitmapData bits=b.LockBits(new Rectangle(0,0,width,height),ImageLockMode.ReadOnly,PixelFormat.Format32bppRgb);
            int varied=0;
            try {
                int blue=0, green=0, red=0;
                for (int y=0;y<height;y++) {
                    int start=keep?stride*y:0;
                    Marshal.Copy(IntPtr.Add(bits.Scan0,bits.Stride*y),data,start,stride);
                    if (y==0) { blue=data[0]; green=data[1]; red=data[2]; }
                    for (int i=start;i<start+stride && varied<16;i+=4) {
                        if (Math.Abs(data[i]-blue)+Math.Abs(data[i+1]-green)+Math.Abs(data[i+2]-red)>24) varied++;
                    }
                    if (!keep && varied==16) break;
                }
            } finally { b.UnlockBits(bits); }
            if (varied<16)
                throw new InvalidOperationException("窗口返回空白或近乎纯色的画面。该应用可能不支持后台捕获。");
            success=true;
            return keep?data:null;
        } finally {
            if (!success || !keep) Array.Clear(data,0,data.Length);
        }
    }

    // Resolve the OS WinRT projections at runtime so the Windows SDK and
    // WinMD reference files are not required by the inbox Framework compiler.
    private static Type WinRT(string ns,string name) {
        return Type.GetType(ns+"."+name+", "+ns+", ContentType=WindowsRuntime",true);
    }
    private static object Property(Type type,object instance,string key) {
        return type.GetProperty(key).GetValue(instance,null);
    }
    private static object AwaitOcr(Assembly runtime, object op, Type resultType) {
        Type extensions=runtime.GetType("System.WindowsRuntimeSystemExtensions",true);
        foreach (MethodInfo method in extensions.GetMethods(BindingFlags.Public|BindingFlags.Static)) {
            if (method.Name!="AsTask" || !method.IsGenericMethodDefinition ||
                method.GetGenericArguments().Length!=1) continue;
            ParameterInfo[] args=method.GetParameters();
            if (args.Length!=1 || args[0].ParameterType.Name!="IAsyncOperation`1") continue;
            var task=(Task)method.MakeGenericMethod(resultType).Invoke(null,new object[]{op});
            task.GetAwaiter().GetResult();
            return Property(typeof(Task<>).MakeGenericType(resultType),task,"Result");
        }
        throw new InvalidOperationException("找不到 Windows OCR 异步接口。");
    }

    // Line numbers start at 1. Rectangles are client pixels with an exclusive
    // right and bottom edge. No resize, scaling or desktop offsets are applied.
    private static Word[] Extract(object result,Type resultType,Size size) {
        Type lineType=WinRT("Windows.Media.Ocr","OcrLine");
        Type wordType=WinRT("Windows.Media.Ocr","OcrWord");
        var words=new List<Word>();
        int n=0;
        foreach(object line in (IEnumerable)Property(resultType,result,"Lines")) {
            n++;
            foreach(object token in (IEnumerable)Property(lineType,line,"Words")) {
                string name=(string)Property(wordType,token,"Text");
                if (String.IsNullOrWhiteSpace(name)) continue;
                object box=Property(wordType,token,"BoundingRect");
                Type t=box.GetType();
                double x=Convert.ToDouble(Property(t,box,"X")), y=Convert.ToDouble(Property(t,box,"Y"));
                double w=Convert.ToDouble(Property(t,box,"Width")), h=Convert.ToDouble(Property(t,box,"Height"));
                int left=Math.Max(0,(int)Math.Floor(x)), top=Math.Max(0,(int)Math.Floor(y));
                int right=Math.Min(size.Width,(int)Math.Ceiling(x+w)), bottom=Math.Min(size.Height,(int)Math.Ceiling(y+h));
                if (right>left && bottom>top)
                    words.Add(new Word {text=name, x=left,y=top,w=right-left,h=bottom-top,line=n});
            }
        }
        return words.ToArray();
    }

    public static Word[] Read(Bitmap image) {
        if (image==null) throw new InvalidOperationException("缺少窗口图像。");
        try {
            Assembly runtime=Assembly.Load("System.Runtime.WindowsRuntime, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089");
            Type engineType=WinRT("Windows.Media.Ocr","OcrEngine");
            object engine=engineType.GetMethod("TryCreateFromUserProfileLanguages",Type.EmptyTypes).Invoke(null,null);
            if (engine==null)
                throw new InvalidOperationException("Windows 缺少用户语言的 OCR 支持。请检查系统语言和可选功能。");
            uint max=Convert.ToUInt32(Property(engineType,null,"MaxImageDimension"));
            if (image.Width>max || image.Height>max)
                throw new InvalidOperationException("图像超过系统 OCR 尺寸限制，请将窗口宽高调整到 "+max+" 像素以内。");

            Type softwareBitmap=WinRT("Windows.Graphics.Imaging","SoftwareBitmap");
            Type fmt=WinRT("Windows.Graphics.Imaging","BitmapPixelFormat");
            Type alpha=WinRT("Windows.Graphics.Imaging","BitmapAlphaMode");
            Type extensions=runtime.GetType("System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions",true);
            MethodInfo asBuffer=extensions.GetMethod("AsBuffer",new Type[]{typeof(byte[])});
            MethodInfo create=softwareBitmap.GetMethod("CreateCopyFromBuffer",
                new Type[]{asBuffer.ReturnType,fmt,typeof(int),typeof(int),alpha});
            byte[] bytes=Pixels(image,true);
            object frame;
            try {
                object buffer=asBuffer.Invoke(null,new object[]{bytes});
                frame=create.Invoke(null,new object[]{buffer,Enum.Parse(fmt,"Bgra8"),image.Width,image.Height,Enum.Parse(alpha,"Ignore")});
            } finally { Array.Clear(bytes,0,bytes.Length); }
            using ((IDisposable)frame) {
                object op=engineType.GetMethod("RecognizeAsync").Invoke(engine,new object[]{frame});
                Type resultType=WinRT("Windows.Media.Ocr","OcrResult");
                return Extract(AwaitOcr(runtime,op,resultType),resultType,image.Size);
            }
        } catch (InvalidOperationException) { throw; }
        catch (Exception ex) {
            throw new InvalidOperationException("本机 Windows OCR 不可用，请检查系统 OCR 语言组件和 .NET Framework 4.8。错误类型为 "
                +ex.GetBaseException().GetType().Name+"。",ex);
        }
    }
}
