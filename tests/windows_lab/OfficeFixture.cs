// Independent read-only check for the three lab files. Never locate a running
// application globally. Get the object model from a child of our exact window.
// https://learn.microsoft.com/windows/win32/api/oleacc/nf-oleacc-accessibleobjectfromwindow
using System;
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
        return obj.GetType().InvokeMember(property,BindingFlags.GetProperty,null,obj,args);
    }

    public static string Verify(Grant target,string app) {
        string cls,extension;
        switch(app) {
            case "word": cls="_WwG"; extension="docx"; break;
            case "excel": cls="EXCEL7"; extension="xlsx"; break;
            case "powerpoint": cls="paneClassDC"; extension="pptx"; break;
            default: return null;
        }
        string expected=Path.Combine(Environment.GetEnvironmentVariable("RUNNER_TEMP"),
            "wb-programs","winback."+extension);
        IntPtr root=new IntPtr(target.Hwnd);
        string result="no-matching-child";
        if(!target.ValidWindow() || !Grant.IsWindowEnabled(root)) return "unavailable";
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
                var file=sheet!=null ? Get(sheet,"Parent") : Get(window,app=="word" ? "Document" : "Presentation");
                stage="filename";
                if(!String.Equals((string)Get(file,"FullName"),expected,StringComparison.OrdinalIgnoreCase)
                    || !target.ValidWindow() || !IsChild(root,h)) { result="path-mismatch"; return true; }
                stage="content";
                object text;
                if(app=="word") text=Get(Get(file,"Content"),"Text");
                else if(app=="excel") text=Get(Get(sheet,"Range","A1"),"Value2");
                else {
                    var slide=Get(Get(file,"Slides"),"Item",1);
                    var title=Get(Get(slide,"Shapes"),"Title");
                    text=Get(Get(Get(title,"TextFrame"),"TextRange"),"Text");
                }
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
