using System;
using System.Runtime.InteropServices;
using System.Text;

// Scoped Document/Edit with a real, multiline Win32 EDIT and no UIA value
// provider. Never send a key, pointer, focus request or caller-supplied message.
// Use the control's own undoable replace operation. WM_SETTEXT can clear undo
// and fail to mark a multiline document as modified.
internal static class NativeEdit
{
    const uint GetText=0x000D, GetLength=0x000E, GetSelection=0x00B0,
        SetSelection=0x00B1, ReplaceSelection=0x00C2, GetLimit=0x00D5;
    const uint Flags=0x23; // BLOCK | ABORTIFHUNG | ERRORONEXIT
    [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowUnicode(IntPtr h);
    [DllImport("user32.dll",EntryPoint="GetWindowLongW")] static extern int Style(IntPtr h,int index);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)]
    static extern int GetClassName(IntPtr h,StringBuilder value,int size);
    [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW",ExactSpelling=true)]
    static extern IntPtr Request(IntPtr h,uint op,IntPtr first,IntPtr last,uint flags,uint ms,out IntPtr result);
    [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW",ExactSpelling=true,CharSet=CharSet.Unicode)]
    static extern IntPtr CopyText(IntPtr h,uint op,IntPtr first,StringBuilder buffer,uint flags,uint ms,out IntPtr result);
    [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW",ExactSpelling=true,CharSet=CharSet.Unicode)]
    static extern IntPtr Replace(IntPtr h,uint op,IntPtr first,string text,uint flags,uint ms,out IntPtr result);

    static void Need(bool ok,string reason) {
        if(!ok) throw new InvalidOperationException("已停止多行编辑。"+reason);
    }
    public static bool Supported(Grant grant,int handle) {
        var h=new IntPtr(handle);
        if(handle==0 || Grant.Owner(h)!=grant.Pid || GetParent(h)!=new IntPtr(grant.Hwnd) ||
            !IsWindowUnicode(h) || !IsWindowVisible(h) || !Grant.IsWindowEnabled(h)) return false;
        var name=new StringBuilder(64);
        int style=Style(h,-16);
        // Only WS_CHILD + ES_MULTILINE. Exclude password, read-only, numeric
        // and case-converting controls, and all RichEdit / custom providers.
        return (style & 0x40000004)==0x40000004 && (style & 0x2838)==0 &&
            GetClassName(h,name,name.Capacity)==4 &&
            String.Equals(name.ToString(),"Edit",StringComparison.OrdinalIgnoreCase);
    }
    static long Ask(IntPtr h,uint id,int last) {
        IntPtr result;
        Need(Request(h,id,IntPtr.Zero,new IntPtr(last),Flags,1200,out result)!=IntPtr.Zero,
            "编辑框没有及时响应。");
        return result.ToInt64();
    }
    static void CheckText(IntPtr h,string original) {
        Need(Ask(h,GetLength,0)==original.Length,"文本长度已变化。");
        var buffer=new StringBuilder(original.Length+1);
        IntPtr copied;
        Need(CopyText(h,GetText,new IntPtr(buffer.Capacity),buffer,Flags,1200,out copied)!=IntPtr.Zero &&
            copied.ToInt64()==original.Length && buffer.ToString()==original,"编辑框和读回的原文不一致。");
    }
    static void CheckTarget(Grant grant,int handle,string original,string text) {
        var h=new IntPtr(handle);
        Need(Supported(grant,handle),"编辑框身份或属性变化。");
        Need(original.Length<=65534 && text.Length<=Ask(h,GetLimit,0),"原文或新文本超出范围。");
        CheckText(h,original);
    }
    public static Action Bind(Grant grant,int handle,string before,string text,Action validate) {
        var h=new IntPtr(handle);
        string original=before.Replace("\n","\r\n");
        CheckTarget(grant,handle,original,text);
        return delegate {
            validate();
            CheckTarget(grant,handle,original,text);
            Ask(h,SetSelection,-1);
            // If the control, foreground, authorization, buffer or selection
            // changed after selecting, stop without replacing any text.
            validate();
            CheckTarget(grant,handle,original,text);
            Need(unchecked((uint)Ask(h,GetSelection,0))==((uint)original.Length<<16),"未能核实选区。");
            IntPtr result;
            Need(Replace(h,ReplaceSelection,new IntPtr(1),text,Flags,1200,out result)!=IntPtr.Zero,
                "替换结果未知，请人工检查。");
        };
    }
}
