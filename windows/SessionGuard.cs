using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Threading;

// The parent queries WTS for the real child ID. Never infer a child merely
// because a process is running over RDP or on a non-default desktop.
public static class SessionGuard
{
    [DllImport("kernel32.dll")] static extern uint WTSGetActiveConsoleSessionId();
    [DllImport("wtsapi32.dll")] static extern bool WTSGetChildSessionId(out uint id);
    [DllImport("wtsapi32.dll")] static extern bool WTSQuerySessionInformation(IntPtr server, int id, int info, out IntPtr data, out int length);
    [DllImport("wtsapi32.dll")] static extern void WTSFreeMemory(IntPtr ptr);
    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr mode);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    public static void InitDpi() {
        try { SetProcessDPIAware(); } catch {}
    }
    public static bool PhysicalPixels() {
        try { return SetThreadDpiAwarenessContext(new IntPtr(-4))!=IntPtr.Zero; } catch { return false; }
    }
    public static readonly int Here=Process.GetCurrentProcess().SessionId;
    public static readonly SecurityIdentifier User=WindowsIdentity.GetCurrent().User;
    public static int ConsoleId { get { return unchecked((int)WTSGetActiveConsoleSessionId()); } }
    static string Label(int target) { return @"Global\WinBack2-" + User.Value + "-" + ConsoleId + "-" + target; }
    public static bool Active(int id) {
        IntPtr p=IntPtr.Zero;
        try {
            int len;
            return id>0 && WTSQuerySessionInformation(IntPtr.Zero,id,8,out p,out len) &&
                len>=4 && p!=IntPtr.Zero && Marshal.ReadInt32(p)==0;
        } catch { return false; }
        finally { if (p!=IntPtr.Zero) WTSFreeMemory(p); }
    }
    public static int ChildId() {
        try {
            uint id;
            if (ConsoleId!=Here || !Active(Here) || !WTSGetChildSessionId(out id) ||
                id==0 || id>=Int32.MaxValue || (int)id==Here || !Active((int)id)) return -1;
            return (int)id;
        } catch { return -1; }
    }
    public static bool IsChild() {
        if (Here<=0 || ConsoleId<=0 || Here==ConsoleId || !Active(Here)) return false;
        try {
            using (var e=EventWaitHandle.OpenExisting(Label(Here),System.Security.AccessControl.EventWaitHandleRights.Synchronize))
                return e.WaitOne(0);
        } catch { return false; }
    }
    // An event, never a remote listener. It identifies the session pair in
    // the panel. Each request additionally verifies both process endpoints.
    static Timer timer;
    static EventWaitHandle mark;
    static int current=-1;
    static readonly object gate=new object();
    static void Refresh(object state) {
        lock (gate) {
            if (timer==null) return;
            int id=ChildId();
            if (id==current) return;
            Drop();
            if (id>0) {
                try {
                    var rules=new System.Security.AccessControl.EventWaitHandleSecurity();
                    rules.AddAccessRule(new System.Security.AccessControl.EventWaitHandleAccessRule(User,
                        System.Security.AccessControl.EventWaitHandleRights.FullControl,
                        System.Security.AccessControl.AccessControlType.Allow));
                    bool created;
                    mark=new EventWaitHandle(true,EventResetMode.ManualReset,Label(id),out created,rules);
                    mark.Set(); current=id;
                } catch { Drop(); }
            }
        }
    }
    static void Drop() {
        if (mark!=null) { try { mark.Reset(); } catch {} mark.Dispose(); mark=null; }
        current=-1;
    }
    public static void PanelStarted() {
        if (Here==ConsoleId) timer=new Timer(Refresh,null,50,500);
    }
    public static void PanelEnded() {
        lock(gate) { if(timer!=null) timer.Dispose(); timer=null; Drop(); }
    }
    public static string ProgramPath(int pid) {
        using (var p=Process.GetProcessById(pid))
            return Path.GetFullPath(p.MainModule.FileName);
    }
    internal static string ProgramVersion(int pid) {
        return FileVersionInfo.GetVersionInfo(ProgramPath(pid)).FileVersion;
    }
    public static bool SameExecutable(int pid, int sid, string file) {
        try {
            using (var p=Process.GetProcessById(pid)) {
                return p.SessionId==sid && String.Equals(ProgramPath(pid),
                    Path.Combine(AppDomain.CurrentDomain.BaseDirectory,file),StringComparison.OrdinalIgnoreCase);
            }
        } catch { return false; }
    }
}
