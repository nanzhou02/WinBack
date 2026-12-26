using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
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
    public bool FollowWindows, FollowDialogs, FollowTitle;
    public Guid Id;
    private static MemoryMappedFile holder;
    public static string Slot = "main";
    public static bool SelectSlot(string name) {
        if (holder!=null || name==null || !Regex.IsMatch(name,@"\A[a-z][a-z0-9-]{0,39}\z")) return false;
        Slot=name;
        return true;
    }
    private static string Map {get {return @"Local\WinBack-v3-" + WindowsIdentity.GetCurrent().User.Value+"-"+Slot;}}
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
    [DllImport("user32.dll")] private static extern IntPtr GetWindow(IntPtr h, uint relation);
    [DllImport("user32.dll", EntryPoint="GetWindowLongW")] private static extern int GetWindowLong(IntPtr h,int index);
    public static bool Multiline(int handle) {
        IntPtr h=new IntPtr(handle);
        string cls=Text(h,false);
        return (cls.Equals("Edit",StringComparison.OrdinalIgnoreCase) ||
            cls.StartsWith("RichEdit",StringComparison.OrdinalIgnoreCase)) && (GetWindowLong(h,-16)&4)!=0;
    }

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
                || (!FollowTitle && Title != Text(h,true))) return false;
            using (Process p = Process.GetProcessById(Pid)) {
                return p.StartTime.ToUniversalTime().Ticks == Started && p.ProcessName == App;
            }
        } catch (Exception) { return false; }
    }
    // Some windows have an owned, visible drop shadow. Only this exact
    // non-interactive leaf can be excluded. Unknown styles still block.
    static bool PassiveShadow(IntPtr h,Grant item) {
        const uint popup=0x80000000,visible=0x10000000,disabled=0x08000000,clipSiblings=0x04000000;
        const int noActivate=0x08000000,layered=0x80000,toolWindow=0x80,transparent=0x20;
        return item.ClassName=="popupshadow" && item.Title.Length==0 &&
            unchecked((uint)GetWindowLong(h,-16))==(popup|visible|disabled|clipSiblings) &&
            GetWindowLong(h,-20)==(noActivate|layered|toolWindow|transparent) &&
            !IsWindowEnabled(h) && GetWindow(h,5)==IntPtr.Zero; // GW_CHILD
    }
    // This process has already been selected by HWND, executable and start time.
    // Other regular top levels require the additional same-class panel grant.
    // Only a visible, direct owner edge can extend a disabled window to a modal.
    public Grant[] Related(bool owned) {
        var result=new List<Grant>();
        IntPtr anchor=new IntPtr(Hwnd);
        bool safe=true;
        if (!EnumWindows(delegate(IntPtr h,IntPtr ignored) {
            try {
                if (!IsWindowVisible(h)) return true;
                IntPtr parent=GetWindow(h,4); // GW_OWNER
                // A preselected owned top level must not bypass the dialog
                // grant by being presented as an independent main window.
                if (!owned && h==anchor && parent!=IntPtr.Zero) {safe=false; return false;}
                if (owned ? parent!=anchor : (h!=anchor && (parent!=IntPtr.Zero || !FollowWindows))) return true;
                if (Owner(h)!=Pid) {
                    if(owned || h==anchor) safe=false;
                    return true;
                }
                string cls=Text(h,false);
                if(!owned && cls!=ClassName) return true;
                if(cls.Length==0 || cls.Length>=1023 || cls=="#32768") {safe=false; return true;}
                var item=(Grant)MemberwiseClone();
                item.Hwnd=h.ToInt64();
                item.ClassName=cls;
                item.Title=Text(h,true);
                if(item.Title.Length>=1023 || (!owned && String.IsNullOrWhiteSpace(item.Title))) safe=false;
                if(h==anchor && !FollowTitle && Title!=item.Title) safe=false;
                if(!item.ValidWindow() || GetWindow(h,4)!=parent || Text(h,true)!=item.Title) safe=false;
                if(safe && owned && PassiveShadow(h,item)) return true;
                result.Add(item);
            } catch {safe=false;}
            return safe;
        },IntPtr.Zero) || !safe)
            throw new InvalidOperationException("窗口归属、标题或进程无法确认。请人工检查。");
        result.Sort(delegate(Grant a,Grant b) {
            if(a.Hwnd==b.Hwnd) return 0;
            if(a.Hwnd==Hwnd) return -1;
            if(b.Hwnd==Hwnd) return 1;
            return a.Hwnd.CompareTo(b.Hwnd);
        });
        return result.ToArray();
    }
    // Only the panel keeps the mapping open. The CLI reopens it for each check.
    public static void BeginPanel() {
        holder = MemoryMappedFile.CreateNew(Map, Capacity);
        if (Slot=="main") SessionGuard.PanelStarted();
    }
    public static void EndPanel() {
        if (holder == null) return;
        try { Publish(null); } finally { holder.Dispose(); holder = null; if(Slot=="main") SessionGuard.PanelEnded(); }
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
    public static void Publish(Grant grant, byte ended=0) {
        if (holder == null) throw new InvalidOperationException("授权面板未开启。");
        Access(true, delegate(MemoryMappedViewStream view) {
            // A non-active marker lets a later read-only check explain why the panel stopped.
            view.WriteByte(grant==null && (ended==2 || ended==3) ? ended : (byte)0);
            if (grant == null) return;
            grant.Id = Guid.NewGuid();
            grant.UntilTicks = DateTime.UtcNow.AddMinutes(30).Ticks;
            using (var data = new BinaryWriter(view, Encoding.UTF8, true)) {
                data.Write(grant.Id.ToByteArray()); data.Write(grant.UntilTicks); data.Write(grant.CanAct);
                data.Write(grant.CanSee); data.Write(grant.CanClick); data.Write(grant.AllowChild);
                data.Write(grant.FollowWindows); data.Write(grant.FollowDialogs); data.Write(grant.FollowTitle);
                data.Write(grant.Hwnd); data.Write(grant.Pid); data.Write(grant.Started);
                data.Write(grant.Title); data.Write(grant.ClassName); data.Write(grant.App); data.Flush();
            }
            view.Position = 0;
            view.WriteByte(1);
        });
        if (grant!=null && grant.AllowChild && SessionGuard.IsChild()) Bridge.Serve(grant.Id);
    }
    public static Grant Current() {
        string ignored;
        return Inspect(out ignored);
    }
    public static Grant Inspect(out string reason) {
        reason="unavailable";
        try {
            Grant g = null;
            int state=0;
            Access(false, delegate(MemoryMappedViewStream view) {
                state=view.ReadByte();
                if (state != 1) return;
                using (var data = new BinaryReader(view, Encoding.UTF8, true)) {
                    g = new Grant {Id=new Guid(data.ReadBytes(16)), UntilTicks=data.ReadInt64(),
                        CanAct=data.ReadBoolean(), CanSee=data.ReadBoolean(), CanClick=data.ReadBoolean(), AllowChild=data.ReadBoolean(),
                        FollowWindows=data.ReadBoolean(), FollowDialogs=data.ReadBoolean(), FollowTitle=data.ReadBoolean(), Hwnd=data.ReadInt64(), Pid=data.ReadInt32(),
                        Started=data.ReadInt64(), Title=data.ReadString(), ClassName=data.ReadString(),
                        App=data.ReadString()};
                }
            });
            if(g==null) reason=state==2?"expired":state==3?"window_changed":"not_authorized";
            else if(g.UntilTicks<=DateTime.UtcNow.Ticks) reason="expired";
            else if(!g.ValidWindow()) reason="window_changed";
            else {reason="authorized"; return g;}
            return null;
        } catch (FileNotFoundException) { reason="panel_closed"; return null;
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
