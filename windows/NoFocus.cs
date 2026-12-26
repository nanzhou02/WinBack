using System;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows.Automation;

// System.Windows.Automation has no AutoSetFocus switch. Its patterns are
// suitable for discovery and reads, but the default UIA client can activate
// another program BEFORE SetValue/Invoke/etc. Even when AutoSetFocus is
// disabled, the standard patterns on tested providers can still take focus.
// Validate the semantic pattern, then use its LegacyIAccessible counterpart
// on the SAME element. Do not retry on a different path.
//
// Partial declarations in Windows SDK UIAutomationClient.h vtable order.
// Only the methods with full signatures below are called. No SDK, tlbimp or
// extra interop assembly is needed on an end user's .NET Framework system.
internal static class NoFocus
{
    [ComImport, Guid("34723aff-0c9d-49d0-9896-7ab52df8cd8a"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Client {
        void Unused00(); void Unused01(); void Unused02();
        Element ElementFromHandle(IntPtr hwnd);
        void Unused04(); void Unused05(); void Unused06(); void Unused07();
        void Unused08(); void Unused09(); void Unused10(); void Unused11();
        void Unused12(); void Unused13(); void Unused14(); void Unused15();
        void Unused16(); void Unused17(); void Unused18(); void Unused19();
        Condition CreatePropertyCondition(int property,[MarshalAs(UnmanagedType.Struct)] object value);
        void Unused21(); void Unused22(); void Unused23(); void Unused24();
        void Unused25(); void Unused26(); void Unused27(); void Unused28();
        void Unused29(); void Unused30(); void Unused31(); void Unused32();
        void Unused33(); void Unused34(); void Unused35(); void Unused36();
        void Unused37(); void Unused38(); void Unused39(); void Unused40();
        void Unused41(); void Unused42(); void Unused43(); void Unused44();
        void Unused45(); void Unused46(); void Unused47(); void Unused48();
        void Unused49(); void Unused50(); void Unused51(); void Unused52();
        void Unused53(); void Unused54();
        int GetAutoSetFocus();
        void PutAutoSetFocus(int enabled);
    }
    [ComImport, Guid("352ffba8-0973-437c-a61f-f64cafd81df9"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Condition {}
    [ComImport, Guid("14314595-b4bc-4055-95f2-58f2e42c9855"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Elements { int Length(); Element GetElement(int index); }
    [ComImport, Guid("d22108aa-8ac5-49a5-837b-37bbb3d7591e"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Element {
        void Unused00();
        [return:MarshalAs(UnmanagedType.SafeArray,SafeArraySubType=VarEnum.VT_I4)] int[] GetRuntimeId();
        void Unused02();
        Elements FindAll(int scope,Condition filter);
        void Unused04(); void Unused05(); void Unused06();
        [return:MarshalAs(UnmanagedType.Struct)] object Property(int id);
        void Unused08(); void Unused09(); void Unused10();
        IntPtr GetCurrentPatternAs(int id,ref Guid iid);
    }
    [ComImport, Guid("a94cd8b1-0844-4cd6-9d2d-640537ab39e9"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Value {
        void SetValue([MarshalAs(UnmanagedType.BStr)] string text);
        [return:MarshalAs(UnmanagedType.BStr)] string CurrentValue();
        int IsReadOnly();
    }
    [ComImport, Guid("fb377fbe-8ea6-46d5-9c73-6499642d3059"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Button { void Invoke(); }
    [ComImport, Guid("828055ad-355b-4435-86d5-3b51c14a9b1b"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Legacy {
        void Select(int flags);
        void DoDefaultAction();
        void SetValue([MarshalAs(UnmanagedType.LPWStr)] string text);
    }
    [ComImport, Guid("a8efa66a-0fda-421a-9194-38021f3578ea"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Item { void Select(); void Unused01(); void Unused02(); int Selected(); }
    [ComImport, Guid("94cf8058-9b8d-4ab9-8bfd-4cd0a33c8c70"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Toggle { void ToggleState(); int CurrentState(); }

    static void Need(bool ok) {
        if(!ok) throw new InvalidOperationException("无法核实无焦点 UIA 客户端、控件身份或状态，已停止。");
    }

    static T Pattern<T>(Element element,int id) where T:class {
        Guid iid=typeof(T).GUID;
        IntPtr handle=element.GetCurrentPatternAs(id,ref iid);
        Need(handle!=IntPtr.Zero);
        try { return (T)Marshal.GetObjectForIUnknown(handle); }
        finally { Marshal.Release(handle); }
    }
    public static Action Bind(Grant g, AutomationElement selected, string operation, string text) {
        var client=(Client)Activator.CreateInstance(Type.GetTypeFromCLSID(
            new Guid("e22ad333-b25f-460c-83d0-0581107395c9"),true));
        client.PutAutoSetFocus(0);
        Need(client.GetAutoSetFocus()==0);
        var root=client.ElementFromHandle(new IntPtr(g.Hwnd));
        Need(root!=null && Object.Equals(root.Property(30002),g.Pid));
        var id=selected.GetRuntimeId();
        var c=selected.Current;
        Need(id!=null && id.Length>0 && c.ProcessId==g.Pid && c.IsEnabled && !c.IsOffscreen && !c.IsPassword);
        // Never resolve by label, position or HWND alone. Runtime IDs are
        // compared in full and only inside the current authorized window.
        var hits=root.FindAll((int)TreeScope.Descendants,
            client.CreatePropertyCondition(30003,c.ControlType.Id));
        int count=hits.Length();
        Need(count>0 && count<=4096);
        Element target=null;
        for(int i=0;i<count;i++) {
            var hit=hits.GetElement(i);
            var runtime=hit.GetRuntimeId();
            if(runtime!=null && id.SequenceEqual(runtime)) {
                Need(target==null);
                target=hit;
            }
        }
        Need(target!=null && Object.Equals(target.Property(30002),g.Pid) &&
            Object.Equals(target.Property(30003),c.ControlType.Id) &&
            Object.Equals(target.Property(30019),false) && Object.Equals(target.Property(30010),true) &&
            Object.Equals(target.Property(30022),false) && Object.Equals(target.Property(30005),c.Name) &&
            Object.Equals(target.Property(30011),c.AutomationId));
        var legacy=Pattern<Legacy>(target,10018);
        Action send;
        switch(operation) {
            case "set":
                var value=Pattern<Value>(target,10002);
                Need(value!=null && value.IsReadOnly()==0);
                send=delegate { legacy.SetValue(text); };
                break;
            case "invoke":
                var button=Pattern<Button>(target,10000);
                Need(button!=null);
                send=legacy.DoDefaultAction;
                if(g.App=="Weixin" && c.Name=="Network proxy settings" &&
                    g.ClassName=="Qt51514QWindowIcon" && Environment.GetEnvironmentVariable("WB_LAB")=="github-hosted") {
                    var label=target.Property(30100) as string;
                    var framework=target.Property(30024) as string;
                    var native=target.Property(30012) as string;
                    var detail=String.Format("qt={0} framework={1} default={2} role={3} state={4} custom={5}",
                        framework=="Qt",framework=="Win32",!String.IsNullOrEmpty(label),target.Property(30095),
                        target.Property(30096),!String.IsNullOrEmpty(native));
                    System.IO.File.WriteAllText(System.IO.Path.Combine(Environment.GetEnvironmentVariable("RUNNER_TEMP"),
                        "qt-probe.txt"),detail);
                    send=button.Invoke;
                }
                break;
            case "select":
                var item=Pattern<Item>(target,10010);
                Need(item!=null && item.Selected()==0);
                send=delegate { legacy.Select(2); }; // SELFLAG_TAKESELECTION, no SELFLAG_TAKEFOCUS
                break;
            case "toggle":
                var toggle=Pattern<Toggle>(target,10015);
                Need(toggle!=null && ((ToggleState)toggle.CurrentState()).ToString()==text);
                send=legacy.DoDefaultAction;
                break;
            default: throw new InvalidOperationException("不支持的控件操作。");
        }
        Need(client.GetAutoSetFocus()==0);
        return delegate { try { send(); } finally { GC.KeepAlive(client); } };
    }
}
