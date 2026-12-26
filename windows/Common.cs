using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Threading;

// A grant is a short-lived selection in this user's interactive session.
// It is a guard against accidental actions, not a security boundary against
// other programs (including an agent with arbitrary local command execution).
public sealed class Grant
{
    public int Pid;
    public long Hwnd;
    public string Title;
    public string App;
    public string ClassName;
    public long Started;
    public long UntilTicks;
    public bool CanAct, CanSee, CanClick, AllowChild;
    public Guid Id;
    private static MemoryMappedFile holder;
    private static readonly string Map = @"Local\WinBack-v2-" + WindowsIdentity.GetCurrent().User.Value;
    private const int Capacity = 32768;

    public override string ToString() {
        return App + "  ·  " + Title + "  [PID " + Pid + ", #" + Hwnd + "]";
    }
    private delegate bool Visitor(IntPtr h, IntPtr unused);
    [DllImport("user32.dll")] private static extern bool EnumWindows(Visitor callback, IntPtr unused);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] private static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetWindowText(IntPtr h, StringBuilder b, int length);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr h, StringBuilder b, int length);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr h);

    public static int Owner(IntPtr h) {
        int pid = 0;
        GetWindowThreadProcessId(h, out pid);
        return pid;
    }
    private static string Text(IntPtr h, bool caption) {
        StringBuilder b = new StringBuilder(1024);
        if (caption) GetWindowText(h,b,b.Capacity); else GetClassName(h,b,b.Capacity);
        return b.ToString();
    }
    public static Grant[] Windows() {
        var windows = new List<Grant>();
        int me = Process.GetCurrentProcess().Id;
        EnumWindows(delegate(IntPtr h, IntPtr unused) {
            try {
                if (!IsWindowVisible(h)) return true;
                int pid = Owner(h);
                if (pid <= 0 || pid == me) return true;
                string caption = Text(h,true);
                if (String.IsNullOrWhiteSpace(caption)) return true;
                using (Process p = Process.GetProcessById(pid)) {
                    if (String.Equals(p.ProcessName,"WinBackChild",StringComparison.OrdinalIgnoreCase)) return true;
                    windows.Add(new Grant { Hwnd=h.ToInt64(), Title=caption, ClassName=Text(h,false),
                        Pid=pid, App=p.ProcessName, Started=p.StartTime.ToUniversalTime().Ticks });
                }
            } catch (Exception) { /* window closed, protected process, or access denied */ }
            return true;
        }, IntPtr.Zero);
        windows.Sort(delegate(Grant a, Grant b) {
            return String.Compare(a.ToString(), b.ToString(), StringComparison.CurrentCultureIgnoreCase);
        });
        return windows.ToArray();
    }
    public bool ValidWindow() {
        try {
            IntPtr h = new IntPtr(Hwnd);
            if (Owner(h) != Pid || !IsWindowVisible(h) || ClassName != Text(h,false)
                || Title != Text(h,true)) return false;
            using (Process p = Process.GetProcessById(Pid)) {
                return p.StartTime.ToUniversalTime().Ticks == Started && p.ProcessName == App;
            }
        } catch (Exception) { return false; }
    }
    // Only the panel keeps the mapping open. The CLI reopens it for each check.
    public static void BeginPanel() {
        holder = MemoryMappedFile.CreateNew(Map, Capacity);
        SessionGuard.PanelStarted();
    }
    public static void EndPanel() {
        if (holder == null) return;
        try { Publish(null); } finally { holder.Dispose(); holder = null; SessionGuard.PanelEnded(); }
    }
    private static void Access(bool write, Action<MemoryMappedViewStream> action) {
        using (var mutex = new Mutex(false, Map+"-lock")) {
            bool locked;
            try { locked = mutex.WaitOne(1000); } catch (AbandonedMutexException) { locked = true; }
            if (!locked) throw new IOException("窗口授权忙，请稍后再试。");
            try {
                var rights = write ? MemoryMappedFileRights.ReadWrite : MemoryMappedFileRights.Read;
                var access = write ? MemoryMappedFileAccess.ReadWrite : MemoryMappedFileAccess.Read;
                using (var map = MemoryMappedFile.OpenExisting(Map, rights))
                using (var view = map.CreateViewStream(0, Capacity, access)) { action(view); }
            } finally { mutex.ReleaseMutex(); }
        }
    }
    public static void Publish(Grant grant) {
        if (holder == null) throw new InvalidOperationException("授权面板未开启。");
        Access(true, delegate(MemoryMappedViewStream view) {
            view.WriteByte(0);
            if (grant == null) return;
            grant.Id = Guid.NewGuid();
            grant.UntilTicks = DateTime.UtcNow.AddMinutes(30).Ticks;
            using (var data = new BinaryWriter(view, Encoding.UTF8, true)) {
                data.Write(grant.Id.ToByteArray()); data.Write(grant.UntilTicks); data.Write(grant.CanAct);
                data.Write(grant.CanSee); data.Write(grant.CanClick); data.Write(grant.AllowChild);
                data.Write(grant.Hwnd); data.Write(grant.Pid); data.Write(grant.Started);
                data.Write(grant.Title); data.Write(grant.ClassName); data.Write(grant.App); data.Flush();
            }
            view.Position = 0;
            view.WriteByte(1);
        });
        if (grant!=null && grant.AllowChild && SessionGuard.IsChild()) Bridge.Serve(grant.Id);
    }
    public static Grant Current() {
        try {
            Grant g = null;
            Access(false, delegate(MemoryMappedViewStream view) {
                if (view.ReadByte() != 1) return;
                using (var data = new BinaryReader(view, Encoding.UTF8, true)) {
                    g = new Grant {Id=new Guid(data.ReadBytes(16)), UntilTicks=data.ReadInt64(),
                        CanAct=data.ReadBoolean(), CanSee=data.ReadBoolean(), CanClick=data.ReadBoolean(), AllowChild=data.ReadBoolean(), Hwnd=data.ReadInt64(), Pid=data.ReadInt32(),
                        Started=data.ReadInt64(), Title=data.ReadString(), ClassName=data.ReadString(),
                        App=data.ReadString()};
                }
            });
            return g != null && g.UntilTicks > DateTime.UtcNow.Ticks && g.ValidWindow() ? g : null;
        } catch (Exception) { return null; }
    }
    public static void Revoke(Guid expected) {
        try {
            Access(true, delegate(MemoryMappedViewStream view) {
                if (view.ReadByte() != 1) return;
                byte[] b = new byte[16];
                if (view.Read(b,0,b.Length)==b.Length && new Guid(b)==expected) {
                    view.Position = 0;
                    view.WriteByte(0);
                }
            });
        } catch (Exception) { /* already gone */ }
    }
}
