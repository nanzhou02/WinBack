using System;
using System.Drawing;
using System.Collections.Generic;
internal static class Bridge {
    internal sealed class Request {
        public string[] args {get;set;}
        public string program {get;set;}
        public Guid main {get;set;}
        public bool act {get;set;}
        public bool see {get;set;}
        public bool dialogs {get;set;}
        public bool titles {get;set;}
        public bool windows {get;set;}
    }
    public static string Forward(Grant parent,string[] args) {
        Grant.action="forward:"+String.Join(" ",args);
        if(Grant.mode=="childerror")return "{\"ok\":false,\"maybeSubmitted\":true,\"error\":\"child-stopped\"}";
        return "{\"ok\":true,\"forwarded\":true}"; }
}
internal static class SessionGuard {
    public static int Here=3;
    public static int ConsoleId=>3;
    public static bool Active(int n)=>n==Here && Grant.mode!="inactive";
    public static bool IsChild()=>Grant.mode.StartsWith("child");
    public static int ChildId()=>-1;
    public static bool PhysicalPixels()=>!Grant.mode.Contains("nodpi");
    public static void InitDpi(){}
    public static string ProgramVersion(int pid)=>Grant.mode.Contains("version") ? "4.2.2.14" : "4.2.2.13";
    public static string ProgramPath(int pid)=>"C:\\Demo.exe";
    public static bool SameExecutable(int pid,int sid,string file)=>false;
}
internal static class Vision {
    public sealed class Word { public string text; public int x, y, w, h, line;}
    public static int captures=0;
    public static Bitmap Capture(IntPtr hwnd) {captures++;return new Bitmap(300,350);}
    public static Word[] Read(Bitmap b) {var w=new Word{text="查找",x=18,y=25,w=80,h=11,line=1}; return Grant.mode.Contains("twice")?new Word[]{w,w}:new Word[]{w};}
}
namespace System.Drawing {
 public sealed class Bitmap : IDisposable {
   public Bitmap Clone(Rectangle r,Imaging.PixelFormat fmt)=>new Bitmap(r.Width,r.Height); public int Width {get;} public int Height {get;}
   public Size Size=>new Size(Width,Height);
   public Bitmap(int w,int h){Width=w;Height=h;}
   public Color GetPixel(int x,int y)=>Color.FromArgb((x%256),(y%256),((x+y)%256));
   public void Dispose(){}
   public void Save(System.IO.Stream s, Imaging.ImageFormat fmt){s.WriteByte((byte)((Grant.mode.Contains("changed")||Grant.mode.Contains("late")&&Vision.captures>1)?30:10));}
   public void Save(string path, Imaging.ImageFormat fmt){throw new InvalidOperationException("No files");}
 }
}
namespace System.Drawing.Imaging {
 public enum PixelFormat{Format32bppRgb}
 public sealed class ImageFormat { public static ImageFormat Png=new ImageFormat(); }
}
static class ChildClick {
 public static void Drag(Grant g,int x,int y,int endX,int endY,int w,int h,Action callback) {callback();Grant.action="drag:"+x+","+y+"-"+endX+","+endY;}
 public static void Click(Grant g,int x,int y,int w,int h,Action callback) {callback();Grant.action="point:"+x+","+y;}
}
namespace System.Windows.Automation {
 public enum TreeScope { Descendants }
 public class PropertyCondition {public PropertyCondition(object p,bool flag){}}
}
internal static class CheckPc {
    public static void Report(){}
    public static bool? OcrAvailable()=>!Grant.mode.Contains("noocr");
    public static bool? WgcAvailable()=>null;
}
