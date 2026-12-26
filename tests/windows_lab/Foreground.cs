// Compiled only in the disposable GitHub desktop job. This is the simulated
// user, never part of WinBack.exe or Panel.exe. The target gets no keystrokes.
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal sealed class Foreground : Form
{
    [StructLayout(LayoutKind.Sequential)]
    struct Keyboard {
        public ushort key, scan;
        public uint flags, time;
        public IntPtr extra;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Mouse {
        public int x, y;
        public uint data, flags, time;
        public IntPtr extra;
    }
    [StructLayout(LayoutKind.Explicit)]
    struct Payload {
        [FieldOffset(0)] public Keyboard keyboard;
        [FieldOffset(0)] public Mouse mouse; // native INPUT union size
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Input { public uint type; public Payload data; }

    delegate void Notice(IntPtr hook, uint id, IntPtr window, int obj, int child, uint thread, uint time);
    [DllImport("user32.dll")] static extern IntPtr SetWinEventHook(uint start, uint end, IntPtr module,
        Notice callback, uint pid, uint thread, uint flags);
    [DllImport("user32.dll")] static extern bool UnhookWinEvent(IntPtr hook);
    [DllImport("user32.dll")] static extern uint GetClipboardSequenceNumber();
    [DllImport("user32.dll")] static extern bool GetCursorPos(out System.Drawing.Point position);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(System.Drawing.Point position);
    [DllImport("user32.dll")] static extern uint SendInput(uint count, Input[] inputs, int size);

    readonly TextBox input = new TextBox { Multiline=true, Dock=DockStyle.Fill };
    readonly StringBuilder expected = new StringBuilder();
    readonly Stopwatch clock = new Stopwatch();
    readonly System.Windows.Forms.Timer keys = new System.Windows.Forms.Timer { Interval=45 };
    volatile bool stop, measuring;
    IntPtr host;
    System.Drawing.Point point;
    uint sequence;
    int samples, wrongFront, moved, clipboard, unknown, foreignEvents, lostFocus, inputErrors;
    int targetPid, targetSamples;
    long maxGap;

    public Foreground() {
        Text="WinBack simulated foreground user";
        Controls.Add(input);
        input.LostFocus += delegate { if(measuring) lostFocus++; };
        keys.Tick += delegate {
            if(!measuring || !input.Focused || Grant.GetForegroundWindow()!=host ||
                lostFocus!=0 || foreignEvents!=0 || inputErrors!=0) return;
            ushort code = (ushort)('a'+expected.Length%26);
            Input down=new Input { type=1 };
            down.data.keyboard.scan=code;
            down.data.keyboard.flags=4; // KEYEVENTF_UNICODE
            Input up=down;
            up.data.keyboard.flags|=2;
            if(SendInput(2,new[]{down,up},Marshal.SizeOf(typeof(Input)))!=2) inputErrors++;
            expected.Append((char)code);
        };
    }

    void Sample() {
        long last=clock.ElapsedMilliseconds;
        while(measuring) {
            IntPtr current=Grant.GetForegroundWindow();
            if(current==IntPtr.Zero) unknown++;
            if(current!=host) {
                wrongFront++;
                if(Grant.Owner(current)==targetPid) targetSamples++;
            }
            System.Drawing.Point position;
            if(!GetCursorPos(out position)) unknown++;
            else if(position!=point) moved++;
            if(GetClipboardSequenceNumber()!=sequence) clipboard++;
            long now=clock.ElapsedMilliseconds;
            maxGap=Math.Max(maxGap,now-last);
            last=now;
            samples++;
            Thread.Sleep(5);
        }
    }

    static void Pump(int ms) {
        var until=Stopwatch.StartNew();
        do { Application.DoEvents(); Thread.Sleep(5); } while(until.ElapsedMilliseconds<ms);
    }

    public int Measure(Grant target) {
        targetPid=target.Pid;
        Show();
        Activate();
        input.Focus();
        Pump(400);
        host=Handle;
        // Earlier typing can make Windows reject Activate() in the next case.
        // Establish the next baseline with a user click on our own edit only.
        // No window promotion, mouse events or focus repair while measuring.
        if(!input.Focused || Grant.GetForegroundWindow()!=host) {
            TopMost=true;
            Pump(250);
            Cursor.Position=input.PointToScreen(new System.Drawing.Point(30,30));
            Pump(100);
            var press=new Input();
            var release=new Input();
            press.data.mouse.flags=2;
            release.data.mouse.flags=4;
            if(WindowFromPoint(Cursor.Position)!=input.Handle ||
                SendInput(2,new[]{press,release},Marshal.SizeOf(typeof(Input)))!=2)
                throw new InvalidOperationException("test window not under simulated pointer");
            Pump(200);
            TopMost=false;
            Pump(250);
        }
        if(!input.Focused || Grant.GetForegroundWindow()!=host)
            throw new InvalidOperationException("test foreground unavailable");
        // A synthetic marker is created on this disposable VM before sampling.
        Clipboard.SetText("winback-lab-marker");
        sequence=GetClipboardSequenceNumber();
        if(sequence==0 || !GetCursorPos(out point)) throw new InvalidOperationException("no baseline");
        Notice notice=delegate(IntPtr hook, uint id, IntPtr window, int obj, int child, uint thread, uint time) {
            if(measuring && window!=host) foreignEvents++;
        };
        IntPtr events=SetWinEventHook(3,3,IntPtr.Zero,notice,0,0,0); // EVENT_SYSTEM_FOREGROUND
        if(events==IntPtr.Zero) throw new InvalidOperationException("foreground events unavailable");
        try {
            measuring=true;
            clock.Start();
            var monitor=new Thread(Sample) { IsBackground=true };
            monitor.Start();
            keys.Start();
            Pump(700);
            if(input.Text.Length<3 || inputErrors!=0 || lostFocus!=0 || foreignEvents!=0)
                throw new InvalidOperationException("keyboard baseline failed sends="+expected.Length+
                    " received="+input.Text.Length+" lost="+lostFocus+" foreign="+foreignEvents);
            Grant.Publish(target);
            Console.WriteLine("READY " + Grant.Slot + " " + target.Pid);
            Console.Out.Flush();
            new Thread(delegate() { Console.ReadLine(); stop=true; }) { IsBackground=true }.Start();
            while(!stop && clock.ElapsedMilliseconds<150000) Pump(20);
            Pump(850); // include late focus changes after the response
            keys.Stop();
            Pump(150);
            measuring=false;
            monitor.Join();
            bool matched=input.Text==expected.ToString();
            bool clean=stop && matched && expected.Length>=10 && samples>10 &&
                wrongFront+foreignEvents+lostFocus+inputErrors+moved+clipboard+unknown==0;
            Console.WriteLine(new JavaScriptSerializer().Serialize(new {
                clean=clean, elapsed_ms=clock.ElapsedMilliseconds, samples=samples, max_gap_ms=maxGap,
                target_samples=targetSamples,
                foreground_mismatches=wrongFront, foreign_events=foreignEvents, lost_focus=lostFocus,
                pointer_changes=moved, clipboard_changes=clipboard, unknown=unknown, input_errors=inputErrors,
                sent=expected.Length, received=input.Text.Length, exact=matched
            }));
            return clean ? 0 : 1;
        } finally {
            measuring=false;
            keys.Stop();
            UnhookWinEvent(events);
            GC.KeepAlive(notice);
        }
    }
}
