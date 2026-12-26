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

    // This strip belongs to the simulated user. It never takes keyboard focus.
    // Count delivery, including double-clicks, rather than trusting SendInput.
    sealed class ClickPad : Control {
        public int sent, down, up, wrong;
        public ClickPad() {
            Dock=DockStyle.Top;
            Height=36;
            SetStyle(ControlStyles.Selectable,false);
            BackColor=System.Drawing.Color.LightSkyBlue;
        }
        protected override void WndProc(ref Message m) {
            if(m.Msg==0x0201 || m.Msg==0x0203 || m.Msg==0x0202) {
                if(Grant.GetForegroundWindow()!=Parent.Handle) wrong++;
                if(m.Msg==0x0202) {
                    if(up+1!=down) wrong++;
                    up++;
                } else {
                    if(down!=up || down>=sent) wrong++;
                    down++;
                }
                m.Result=IntPtr.Zero;
                return;
            }
            base.WndProc(ref m);
        }
        public bool Matched { get {return wrong==0 && sent==down && down==up;} }
    }
    readonly bool simulateClicks=Environment.GetEnvironmentVariable("WB_MOUSE")=="true";
    readonly ClickPad firstPad=new ClickPad(), secondPad=new ClickPad();
    readonly System.Collections.Generic.List<string> trace=new System.Collections.Generic.List<string>();

    void Record(string reason) {
        lock(trace) if(trace.Count<12)
            trace.Add(reason+" at "+clock.ElapsedMilliseconds+" keys="+letters+" expected="+point+" actual="+Cursor.Position);
    }

    void UserClick(ClickPad pad) {
        lock(cursorGate) {
            if(Cursor.Position!=point) { moved++; return; }
            if(switching) {
                point=pad.PointToScreen(new System.Drawing.Point(25+letters%137,18));
                Cursor.Position=point;
            }
            if(Grant.GetForegroundWindow()!=pad.Parent.Handle || WindowFromPoint(point)!=pad.Handle ||
                !pad.Matched || Cursor.Position!=point) { Record("pad matched="+pad.Matched+" window="+(WindowFromPoint(point)==pad.Handle)); inputErrors++; return; }
            var press=new Input();
            var release=new Input();
            press.data.mouse.flags=2;
            release.data.mouse.flags=4;
            pad.sent++;
            if(SendInput(2,new[]{press,release},Marshal.SizeOf(typeof(Input)))!=2) inputErrors++;
        }
    }

    readonly TextBox input = new TextBox { Multiline=true, Dock=DockStyle.Fill };
    readonly StringBuilder expected = new StringBuilder();
    readonly Form peer = new Form { Text="WinBack second foreground editor" };
    readonly TextBox other = new TextBox { Multiline=true, Dock=DockStyle.Fill };
    readonly StringBuilder second = new StringBuilder();
    readonly object cursorGate=new object();
    readonly bool switching=Environment.GetEnvironmentVariable("WB_SWITCH")=="true";
    const string Marker="WB-paste";
    bool changing, alternate;
    int switches, pastes, letters;
    IntPtr peerWindow;
    long lastKey, maxKeyGap;
    readonly Stopwatch clock = new Stopwatch();
    readonly System.Windows.Forms.Timer keys = new System.Windows.Forms.Timer { Interval=45 };
    volatile bool stop, measuring, acknowledged;
    IntPtr host;
    System.Drawing.Point point;
    uint sequence;
    int samples, wrongFront, moved, clipboard, unknown, foreignEvents, lostFocus, inputErrors;
    int targetPid, targetSamples;
    long maxGap;

    public Foreground() {
        Text="WinBack simulated foreground user";
        Controls.Add(input);
        peer.Controls.Add(other);
        if(simulateClicks) { Controls.Add(firstPad); peer.Controls.Add(secondPad); }
        input.LostFocus += delegate { if(measuring && !changing) lostFocus++; };
        other.LostFocus += delegate { if(measuring && !changing) lostFocus++; };
        keys.Tick += delegate {
            var editor=alternate ? other : input;
            var body=alternate ? second : expected;
            if(!measuring || !editor.Focused || Grant.GetForegroundWindow()!=(alternate ? peerWindow : host) ||
                lostFocus!=0 || foreignEvents!=0 || inputErrors!=0) return;
            if(switching && letters>=18*(switches+1) && editor.Text==body.ToString()) {
                if(GetClipboardSequenceNumber()!=sequence) { inputErrors++; return; }
                editor.Paste();
                body.Append(Marker);
                pastes++;
                lock(cursorGate) {
                    if(Cursor.Position!=point) { moved++; return; }
                    point=editor.PointToScreen(new System.Drawing.Point(25+letters%137,35));
                    Cursor.Position=point;
                }
                changing=true;
                alternate=!alternate;
                (alternate ? peer : (Form)this).Activate();
                if(!(alternate ? other : input).Focus()) inputErrors++;
                changing=false;
                switches++;
                return;
            }
            long now=clock.ElapsedMilliseconds;
            if(lastKey>0) maxKeyGap=Math.Max(maxKeyGap,now-lastKey);
            lastKey=now;
            ushort code = (ushort)('a'+letters%26);
            Input down=new Input { type=1 };
            down.data.keyboard.scan=code;
            down.data.keyboard.flags=4; // KEYEVENTF_UNICODE
            Input up=down;
            up.data.keyboard.flags|=2;
            if(SendInput(2,new[]{down,up},Marshal.SizeOf(typeof(Input)))!=2) inputErrors++;
            body.Append((char)code);
            letters++;
            if(simulateClicks && letters%5==0) UserClick(alternate ? secondPad : firstPad);
        };
    }

    void Sample() {
        long last=clock.ElapsedMilliseconds;
        while(measuring) {
            IntPtr current=Grant.GetForegroundWindow();
            if(current==IntPtr.Zero) unknown++;
            if(current!=host && (!switching || current!=peerWindow)) {
                wrongFront++;
                if(Grant.Owner(current)==targetPid) targetSamples++;
            }
            System.Drawing.Point position;
            lock(cursorGate) {
                if(!GetCursorPos(out position)) unknown++;
                else if(position!=point) { moved++; Record("move"); }
            }
            if(GetClipboardSequenceNumber()!=sequence) clipboard++;
            long now=clock.ElapsedMilliseconds;
            maxGap=Math.Max(maxGap,now-last);
            last=now;
            samples++;
            Thread.Sleep(5);
        }
    }

    public static void Pump(int ms) {
        var until=Stopwatch.StartNew();
        do { Application.DoEvents(); Thread.Sleep(5); } while(until.ElapsedMilliseconds<ms);
    }

    public void Establish() {
        if(switching && !peer.Visible) {
            peer.Show();
            peerWindow=peer.Handle;
        }
        if(!Visible) Show();
        Activate();
        input.Focus();
        Pump(400);
        host=Handle;
        // Earlier typing can make Windows reject Activate() in the next case.
        // Establish the next baseline with a user click on our own edit only.
        // No promotion or focus repair while measuring. Switching mode only
        // switches among the two known editors in response to scripted input.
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
    }

    public int Measure(Grant target,string app) {
        targetPid=target.Pid;
        Establish();
        // A synthetic marker is created on this disposable VM before sampling.
        Clipboard.SetText(Marker);
        if(simulateClicks) Cursor.Position=firstPad.PointToScreen(new System.Drawing.Point(28,18));
        sequence=GetClipboardSequenceNumber();
        if(sequence==0 || !GetCursorPos(out point)) throw new InvalidOperationException("no baseline");
        Notice notice=delegate(IntPtr hook, uint id, IntPtr window, int obj, int child, uint thread, uint time) {
            if(measuring && window!=host && (!switching || window!=peerWindow)) {
                foreignEvents++;
                var actual=Grant.GetForegroundWindow();
                string who="(gone)";
                try { using(var proc=Process.GetProcessById(Grant.Owner(window))) who=proc.ProcessName; } catch { }
                lock(trace) trace.Add("from="+who+" at="+clock.ElapsedMilliseconds+" zero="+(window==IntPtr.Zero)+" target="+(Grant.Owner(window)==target.Pid)+
                    " actual="+(actual==window)+" editing="+(actual==host||actual==peerWindow)+" focused="+(input.Focused||other.Focused)+" obj="+obj+" child="+child);
            }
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
            int startKeys=letters, startSwitch=switches, startSamples=Volatile.Read(ref samples);
            int startClicks=firstPad.up+secondPad.up;
            long started=clock.ElapsedMilliseconds;
            Console.WriteLine("READY " + Grant.Slot + " " + target.Pid);
            Console.Out.Flush();
            new Thread(delegate() { acknowledged=Console.ReadLine()=="stop"; stop=true; }) { IsBackground=true }.Start();
            while(!stop && clock.ElapsedMilliseconds<150000) Pump(20);
            object experiment=null;
            if(acknowledged && app=="wechat" && lostFocus==0 && foreignEvents==0 && inputErrors==0) {
                var trial=new Thread(delegate() { experiment=WeixinTrial.Run(target); });
                trial.SetApartmentState(ApartmentState.MTA);
                trial.IsBackground=true;
                trial.Start();
                while(!trial.Join(5) && clock.ElapsedMilliseconds<started+30000) Pump(10);
            }
            int activeKeys=letters-startKeys, activeSwitch=switches-startSwitch;
            int activeClicks=firstPad.up+secondPad.up-startClicks;
            int activeSamples=Volatile.Read(ref samples)-startSamples;
            long activeMs=clock.ElapsedMilliseconds-started;
            string marker=null;
            if(acknowledged && (app=="word" || app=="excel" || app=="powerpoint")) {
                var inspector=new Thread(delegate() { marker=OfficeFixture.Verify(target,app); });
                inspector.SetApartmentState(ApartmentState.STA);
                inspector.IsBackground=true;
                inspector.Start();
                while(!inspector.Join(5) && clock.ElapsedMilliseconds<started+activeMs+8000) Pump(10);
                if(inspector.IsAlive) marker="timeout";
            }
            Pump(850); // include late focus changes after the response
            keys.Stop();
            Pump(150);
            measuring=false;
            monitor.Join();
            bool matched=input.Text==expected.ToString() && other.Text==second.ToString();
            bool clean=acknowledged && matched && activeKeys>=1 && activeSamples>0 &&
                (!simulateClicks || (firstPad.Matched && secondPad.Matched && activeClicks>0)) &&
                (!switching || activeSwitch>=1) &&
                wrongFront+foreignEvents+lostFocus+inputErrors+moved+clipboard+unknown==0;
            Console.WriteLine(new JavaScriptSerializer().Serialize(new {
                clean=clean, elapsed_ms=clock.ElapsedMilliseconds, samples=samples, max_gap_ms=maxGap,
                target_samples=targetSamples,
                foreground_mismatches=wrongFront, foreign_events=foreignEvents, lost_focus=lostFocus,
                pointer_changes=moved, clipboard_changes=clipboard, unknown=unknown, input_errors=inputErrors,
                switching=switching, switches=switches, marker_pastes=pastes, key_events=letters, max_key_gap_ms=maxKeyGap,
                task_keys=activeKeys, task_switches=activeSwitch, task_samples=activeSamples, task_ms=activeMs,
                task_clicks=activeClicks, click_attempts=firstPad.sent+secondPad.sent, click_down=firstPad.down+secondPad.down,
                click_up=firstPad.up+secondPad.up, wrong_clicks=firstPad.wrong+secondPad.wrong,
                office_marker=marker, experiment=experiment, trace=trace,
                sent=expected.Length+second.Length, received=input.Text.Length+other.Text.Length, exact=matched
            }));
            return clean ? 0 : 1;
        } finally {
            measuring=false;
            keys.Stop();
            UnhookWinEvent(events);
            peer.Dispose();
            GC.KeepAlive(notice);
        }
    }
}
