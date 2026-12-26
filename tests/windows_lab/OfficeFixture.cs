// Independent read-only check for the three lab files. Get Word / Excel objects
// from a child of the exact window. Some PowerPoint viewers have no paneClassDC.
// Verify the HWND, PID and single file before checking that slide. No activation.
// https://learn.microsoft.com/windows/win32/api/oleacc/nf-oleacc-accessibleobjectfromwindow
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;

internal static class OfficeFixture
{
    delegate bool Visitor(IntPtr h,IntPtr unused);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr h,Visitor visitor,IntPtr unused);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)]
    static extern int GetClassName(IntPtr h,StringBuilder name,int size);
    [DllImport("user32.dll")] static extern bool IsChild(IntPtr parent,IntPtr child);
    [DllImport("oleacc.dll")]
    static extern int AccessibleObjectFromWindow(IntPtr hwnd,uint id,ref Guid iid,
        [MarshalAs(UnmanagedType.Interface)] out object result);

    static object Get(object obj,string property,params object[] args) {
        var flags=BindingFlags.GetProperty;
        if(property=="Item") flags|=BindingFlags.InvokeMethod;
        return obj.GetType().InvokeMember(property,flags,null,obj,args);
    }

    static string CheckSlide(Grant target,string expected) {
        string stage="running";
        try {
            // Reads an already running instance only on this disposable desktop.
            // Never instantiate or activate an application to verify a fixture.
            stage="identity";
            var processes=Process.GetProcessesByName("POWERPNT");
            try {
                if(processes.Length!=1 || processes[0].Id!=target.Pid ||
                    processes[0].MainWindowHandle!=new IntPtr(target.Hwnd) ||
                    !target.ValidWindow()) return "wrong-owner";
            } finally { foreach(var p in processes) p.Dispose(); }
            stage="running";
            var ppt=Marshal.GetActiveObject("PowerPoint.Application");
            stage="presentations";
            var files=Get(ppt,"Presentations");
            if(Convert.ToInt32(Get(files,"Count"))!=1) return "wrong-file-count";
            stage="filename";
            var file=Get(files,"Item",1);
            if(!String.Equals((string)Get(file,"FullName"),expected,StringComparison.OrdinalIgnoreCase))
                return "path-mismatch";
            stage="slide";
            var slide=Get(Get(file,"Slides"),"Item",1);
            var title=Get(Get(slide,"Shapes"),"Title");
            var text=Get(Get(Get(title,"TextFrame"),"TextRange"),"Text");
            return Convert.ToString(text).Trim()=="WB-Office-17" && target.ValidWindow()
                ? "verified" : "marker-mismatch";
        } catch(Exception ex) {
            return stage+"-"+ex.GetBaseException().GetType().Name+"-"+ex.GetBaseException().HResult.ToString("X8");
        }
    }

    public static string Verify(Grant target,string app) {
        string cls,extension;
        switch(app) {
            case "word": cls="_WwG"; extension="docx"; break;
            case "excel": cls="EXCEL7"; extension="xlsx"; break;
            case "powerpoint": cls=null; extension="pptx"; break;
            default: return null;
        }
        string expected=Path.Combine(Environment.GetEnvironmentVariable("RUNNER_TEMP"),
            "wb-programs","winback."+extension);
        IntPtr root=new IntPtr(target.Hwnd);
        string result="no-matching-child";
        if(!target.ValidWindow() || !Grant.IsWindowEnabled(root)) return "unavailable";
        if(app=="powerpoint") return CheckSlide(target,expected);
        EnumChildWindows(root,delegate(IntPtr h,IntPtr unused) {
            var name=new StringBuilder(96);
            GetClassName(h,name,name.Capacity);
            if(name.ToString()!=cls || Grant.Owner(h)!=target.Pid || !IsChild(root,h)) return true;
            string stage="native-object";
            try {
                Guid dispatch=new Guid("00020400-0000-0000-C000-000000000046");
                object window;
                int hr=AccessibleObjectFromWindow(h,0xfffffff0,ref dispatch,out window); // OBJID_NATIVEOM
                if(hr<0 || window==null) {result="no-object"; return true;}
                stage="document";
                var sheet=app=="excel" ? Get(window,"ActiveSheet") : null;
                var file=sheet!=null ? Get(sheet,"Parent") : Get(window,"Document");
                stage="filename";
                if(!String.Equals((string)Get(file,"FullName"),expected,StringComparison.OrdinalIgnoreCase)
                    || !target.ValidWindow() || !IsChild(root,h)) { result="path-mismatch"; return true; }
                stage="content";
                object text;
                if(app=="word") text=Get(Get(file,"Content"),"Text");
                else text=Get(Get(sheet,"Range","A1"),"Value2");
                bool ok=String.Equals(Convert.ToString(text).Trim(),"WB-Office-17",StringComparison.Ordinal)
                    && target.ValidWindow();
                result=ok ? "verified" : "marker-mismatch";
                return !ok;
            } catch(Exception ex) {
                result=stage+"-"+ex.GetType().Name;
                return true;
            }
        },IntPtr.Zero);
        return result;
    }
}
