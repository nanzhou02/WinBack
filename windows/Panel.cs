using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

internal sealed class WinBackPanel : Form
{
    [DllImport("user32.dll")]
    private static extern bool SetProcessDPIAware();

    private static readonly Color Ink = Color.FromArgb(24, 45, 66);
    private static readonly Color Muted = Color.FromArgb(72, 94, 115);
    private static readonly Color Teal = Color.FromArgb(4, 106, 94);
    private static readonly Color Alert = Color.FromArgb(164, 48, 45);
    private readonly ComboBox windows = new ComboBox();
    private readonly CheckBox consent = new CheckBox();
    private readonly CheckBox capture = new CheckBox();
    private readonly CheckBox pointer = new CheckBox();
    private readonly CheckBox relay = new CheckBox();
    private readonly CheckBox peers = new CheckBox(), dialogs = new CheckBox(), titles = new CheckBox();
    private readonly bool child;
    private readonly Timer timer = new Timer { Interval = 500 };
    private readonly ToolTip tips = new ToolTip { AutoPopDelay = 12000 };
    private readonly Button demo, openChild, reload, start, stop;
    private readonly Label detail, status, hint;
    private readonly float scale;
    private Grant active;
    private Process launching;
    private int attempts;

    [STAThread]
    private static void Main(string[] args)
    {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
        try
        {
            if (args.Length!=0 && (args.Length!=2 || args[0]!="--slot" || !Grant.SelectSlot(args[1])))
                throw new InvalidOperationException("请使用 --slot 名称。名称由小写英文字母开头，限 40 位字母、数字或短横线。");
            if (Grant.Slot!="main" && SessionGuard.Here!=SessionGuard.ConsoleId)
                throw new InvalidOperationException("额外的授权面板仅用于本机主会话。");
            if (SessionGuard.Here!=SessionGuard.ConsoleId && !SessionGuard.IsChild())
                throw new InvalidOperationException("当前桌面没有通过子会话检测。请先运行本机主面板，确认子会话已连接，几秒后重开此面板。");
            Grant.BeginPanel();
            try { using (WinBackPanel form = new WinBackPanel()) Application.Run(form); }
            finally { Grant.EndPanel(); }
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, "WinBack", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    private int Px(int x) { return (int)Math.Round(x * scale); }

    private T Place<T>(Control parent, T view, int x, int y, int width, int height) where T : Control
    {
        view.SetBounds(Px(x), Px(y), Px(width), Px(height));
        parent.Controls.Add(view);
        return view;
    }

    private Label Note(Control parent, string text, int x, int y, int width, int height,
                       Color color, float size, bool bold)
    {
        return Place(parent, new Label {
            Text = text, ForeColor = color, UseMnemonic = false, AutoEllipsis = true,
            Font = new Font(Font.FontFamily, size, bold ? FontStyle.Bold : FontStyle.Regular),
            TextAlign = ContentAlignment.MiddleLeft
        }, x, y, width, height);
    }

    private Button MakeButton(Control parent, string text, int x, int y, int width, int height, Color color)
    {
        Button b = Place(parent, new Button {
            Text = text, ForeColor = color, BackColor = Color.White, FlatStyle = FlatStyle.Flat,
            Cursor = Cursors.Hand, UseVisualStyleBackColor = false
        }, x, y, width, height);
        b.FlatAppearance.BorderColor = Color.FromArgb(182, 203, 208);
        return b;
    }

    private void Permission(Panel card, CheckBox check, string label, int line, string description)
    {
        check.Text = label;
        check.Font = new Font(Font.FontFamily, 10.5f, FontStyle.Bold);
        check.ForeColor = Ink;
        check.AccessibleDescription = description;
        Place(card, check, 20, line, 228, 36);
        Note(card, description, 251, line, 354, 36, Muted, 9.5f, false);
        tips.SetToolTip(check, description);
    }

    private WinBackPanel()
    {
        AutoScaleMode = AutoScaleMode.None;
        using (Graphics g = Graphics.FromHwnd(IntPtr.Zero)) scale = g.DpiX / 96f;
        Font = new Font("Microsoft YaHei UI", 10.5f);
        child = SessionGuard.IsChild();
        Text = (child ? "WinBack  ·  子会话" : "WinBack  ·  主会话") + "窗口授权  ·  "+Grant.Slot;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(241, 245, 248);
        ForeColor = Ink;
        AutoScroll = true;
        Rectangle area = Screen.PrimaryScreen.WorkingArea;
        int bodyHeight=child ? 754 : 804;
        int height = Math.Min(Px(bodyHeight), area.Height - Px(60));
        int width = Math.Min(Px(664) + (height < Px(bodyHeight) ? SystemInformation.VerticalScrollBarWidth : 0),
                             area.Width - Px(32));
        ClientSize = new Size(width, height);
        AutoScrollMinSize = new Size(Px(664), Px(bodyHeight));
        Panel body = Place(this, new Panel(), 0, 0, 664, bodyHeight);
        Note(body, "WinBack", 21, 12, 128, 35, Ink, 18, true);
        Label session = Note(body, child ? "子会话" : "主会话", 155, 16, 78, 28,
                             child ? Color.FromArgb(44, 76, 146) : Teal, 10, true);
        session.BackColor = child ? Color.FromArgb(222, 232, 252) : Color.FromArgb(214, 237, 232);
        session.TextAlign = ContentAlignment.MiddleCenter;
        Note(body, "授权名 "+Grant.Slot+"   ·   最长 30 分钟", 22, 48, 381, 25, Muted, 10.5f, false);
        if (!child) {
            Button guide=MakeButton(body,"Codex 指引",256,12,128,32,Teal);
            guide.Click += delegate { ShowGuide(); };
        }
        demo = MakeButton(body, "打开演示", child ? 536 : 407, 21, 106, 38, Teal);
        if (!child && Grant.Slot=="main")
        {
            openChild = MakeButton(body, "打开子会话", 525, 21, 117, 38, Teal);
            openChild.Click += delegate { OpenChild(); };
        }

        Panel box = Place(body, new Panel { BackColor = Color.White }, 22, 86, 620, 118);
        Note(box, "选择已打开的窗口", 18, 8, 400, 30, Ink, 12, true);
        windows.DropDownStyle = ComboBoxStyle.DropDownList;
        windows.MaxDropDownItems = 9;
        windows.AccessibleName = "目标窗口";
        windows.DropDownWidth = Math.Min(Px(720), area.Width - Px(50));
        Place(box, windows, 20, 48, 486, 32);
        reload = MakeButton(box, "刷新", 516, 44, 84, 35, Teal);
        detail = Note(box, "", 18, 81, 584, 26, Muted, 9.5f, false);

        Panel options = Place(body, new Panel { BackColor = Color.White }, 22, 216, 620, 350);
        Note(options, "附加权限", 18, 8, 112, 31, Ink, 12, true);
        Note(options, "默认只读。控件信息会返回给 AI，可能含有业务数据。", 136, 8, 464, 31, Muted, 10, false);
        Permission(options, consent, "允许填写和点击", 49, "可修改字段、触发按钮、选项和开关。");
        Permission(options, capture, "允许窗口识别", 91, "可识别文字并获取窗口图片，可能含敏感信息。");
        Permission(options, pointer, "允许子会话点击和拖动", 133,
                   child ? "先启用上面两项。允许在子窗口内点击和拖动。" : "仅在子会话面板中可用。主桌面不执行坐标操作。");
        Permission(options, relay, child ? "允许主会话转发命令" : "绑定子会话中的同一程序", 175,
                   child ? "仅限同一用户。两边须授权同一程序和所需权限。" : "子会话也须授权，双方共同许可的操作才会执行。");
        Permission(options, peers, "允许同类窗口", 217, "包含本进程下所有同窗口类的主窗口，含新开的窗口。");
        Permission(options, dialogs, "允许所属模态弹窗", 259, "仅跟随同进程、父窗口已禁用的唯一模态弹窗。");
        Permission(options, titles, "允许标题变化", 301, "窗口和进程身份仍须一致。可能切换到其他文档。");
        for (int y = 44; y <= 296; y += 42)
            Place(options, new Panel { BackColor = BackColor }, 20, y, 580, 1);

        status = Note(body, "未授权", 22, 575, 620, 32, Teal, 12, true);
        hint = Note(body, "", 22, 608, 620, 28, Muted, 10, false);
        start = MakeButton(body, "授权只读", 22, 645, 304, 43, Color.White);
        start.FlatAppearance.BorderSize = 0;
        stop = MakeButton(body, "停止授权", 338, 645, 304, 43, Alert);
        Note(body, "请勿最小化目标窗口。可切到其他应用，个别程序仍可能抢焦点。",
             22, 694, 620, 25, Muted, 10, false);
        Note(body, "停止授权或关闭面板会阻止后续请求，已经发出的操作无法撤回。",
             22, 719, 620, 25, Muted, 10, false);
        if (!child) {
            Note(body,"其他程序的授权名",22,753,168,32,Ink,10,false);
            var slot=Place(body,new TextBox { Text="app2", MaxLength=40, AccessibleName="新面板授权名" },190,756,242,32);
            var add=MakeButton(body,"打开其他授权面板",444,750,198,38,Teal);
            add.Click+=delegate {
                if (!System.Text.RegularExpressions.Regex.IsMatch(slot.Text,@"\A[a-z][a-z0-9-]{0,39}\z") ||
                    slot.Text==Grant.Slot) { hint.Text="请输入另一个授权名，如 calc 或 notes。"; return; }
                try {
                    using(var process=Process.Start(new ProcessStartInfo(Application.ExecutablePath,
                        "--slot "+slot.Text){UseShellExecute=false})) {}
                } catch(Exception ex) { hint.Text=ex.Message; }
            };
        }

        windows.SelectedIndexChanged += delegate { ResetPermissions(); Sync(); };
        consent.CheckedChanged += delegate { Sync(); };
        capture.CheckedChanged += delegate { Sync(); };
        relay.CheckedChanged += delegate { Sync(); };
        reload.Click += delegate { LoadWindows(0); };
        demo.Click += delegate { OpenDemo(); };
        start.Click += delegate { Authorize(); };
        stop.Click += delegate { Revoke("已停止授权"); };
        timer.Tick += delegate { CheckState(); };
        Shown += delegate { LoadWindows(0); timer.Start(); };
    }

    private void ShowGuide()
    {
        // No titles, field values, process IDs or credentials in the prompt.
        string intro="$winback 请检查本机 WinBack";
        Grant live=Grant.Current();
        string prompt=live==null ? intro+" 环境，不打开或修改应用。" :
            intro+" 授权面板 "+Grant.Slot+" 对应的窗口。"+
            (live.CanAct && !WinBack.RiskyLogin(live) ? "已允许填写与点击，" : "仅允许读取，")+
            "请先核对当前能力并报告，暂不执行修改。";
        using(var guide=new Form {Text="WinBack  ·  Codex 指引",StartPosition=FormStartPosition.CenterParent,
            ClientSize=new Size(Px(520),Px(200)),MinimizeBox=false,MaximizeBox=false,FormBorderStyle=FormBorderStyle.FixedDialog}) {
            Note(guide,"用本地 Codex 打开 WinBack 根目录，在对话框使用下面的提示。",18,10,488,35,Ink,10,false);
            TextBox box=Place(guide,new TextBox {ReadOnly=true,Multiline=true,Text=prompt,
                AccessibleName="给 Codex 的提示"},18,55,484,78);
            Note(guide,"按 Ctrl+C 手动复制。此面板不会自动读取或更改剪贴板。",18,146,484,36,Muted,10,false);
            guide.Shown+=delegate {box.SelectAll();};
            guide.ShowDialog(this);
        }
    }

    private void ResetPermissions()
    {
        peers.Checked=dialogs.Checked=titles.Checked=false;
        consent.Checked = capture.Checked = pointer.Checked = relay.Checked = false;
    }

    private void Sync()
    {
        Grant selected = windows.SelectedItem as Grant;
        bool idle = active == null && launching == null;
        windows.Enabled = reload.Enabled = demo.Enabled = idle;
        consent.Enabled = capture.Enabled = peers.Enabled=dialogs.Enabled=titles.Enabled=idle && selected != null;
        relay.Enabled = Grant.Slot=="main" && idle && selected!=null;
        bool canPoint = child && consent.Checked && capture.Checked;
        pointer.Enabled = canPoint && idle && selected != null;
        if (!canPoint) pointer.Checked = false;
        start.Enabled = idle && selected != null;
        start.BackColor = start.Enabled ? Teal : Color.FromArgb(218, 229, 234);
        start.Text = active != null ? "已授权" : consent.Checked ? "授权操作" : "授权只读";
        stop.Enabled = active != null;
        detail.Text = selected == null ? "从列表选择目标。找不到时，打开软件并点击刷新。" :
            string.Format("PID {0}   ·   0x{1:X}   ·   {2}", selected.Pid, selected.Hwnd, selected.Title);
        tips.SetToolTip(detail, detail.Text);
        if (idle)
            hint.Text = selected == null ? "第一次使用可先打开演示，用虚构记录测试。" : relay.Checked ?
                "请在两个会话中分别核对账号和窗口。程序相同不保证登录账号相同。" :
                child ? "若要从主会话调用此窗口，请勾选“允许主会话转发命令”。" :
                "核对窗口和权限，授权后到主会话的 Codex 发出任务。";
    }

    private bool LoadWindows(int pid)
    {
        if (active != null) return false;
        windows.BeginUpdate();
        bool found = false;
        try
        {
            ResetPermissions();
            windows.Items.Clear();
            windows.SelectedIndex = -1;
            foreach (Grant item in Grant.Windows())
            {
                int index = windows.Items.Add(item);
                if (pid != 0 && item.Pid == pid && item.Title == "WinBack Demo")
                {
                    windows.SelectedIndex = index;
                    found = true;
                }
            }
        }
        finally { windows.EndUpdate(); }
        Sync();
        return found;
    }

    private void OpenChild()
    {
        if (child || SessionGuard.IsChild()) return;
        try
        {
            string exe = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "WinBackChild.exe");
            using (Process host = Process.Start(new ProcessStartInfo(exe) { UseShellExecute = false }))
            {
                if (host == null) throw new InvalidOperationException("未能启动子会话程序。");
            }
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, ex.Message, "子会话启动失败", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    private void OpenDemo()
    {
        if (active != null || launching != null) return;
        try
        {
            string exe = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "WinBackDemo.exe");
            launching = Process.Start(new ProcessStartInfo(exe) { UseShellExecute = false });
            if (launching == null) throw new InvalidOperationException("未能打开演示程序。");
            attempts = 0;
            status.Text = "正在打开演示…";
            hint.Text = "找到演示窗口后会自动选中，仍需你手动授权。";
            Sync();
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, ex.Message, "演示启动失败", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    private void Authorize()
    {
        Grant g = windows.SelectedItem as Grant;
        if (active != null || launching != null || g == null) return;
        if (!g.ValidWindow() || child != SessionGuard.IsChild())
        {
            LoadWindows(0);
            status.Text = "窗口已变化，请重新选择";
            return;
        }
        g.CanAct = consent.Checked && (child || relay.Checked || !WinBack.RiskyLogin(g));
        g.CanSee = capture.Checked;
        g.CanClick = child && g.CanAct && g.CanSee && pointer.Checked;
        g.AllowChild = relay.Checked;
        g.FollowWindows=peers.Checked;
        g.FollowDialogs=dialogs.Checked;
        g.FollowTitle=titles.Checked;
        Grant.Publish(g);
        active = g;
        Sync();
        CheckState();
    }

    private void Revoke(string message, byte ended=0)
    {
        Grant.Publish(null, ended);
        active = null;
        ResetPermissions();
        windows.SelectedIndex = -1;
        status.Text = message;
        Sync();
    }

    private void CheckState()
    {
        if (launching != null)
        {
            bool ok = !launching.HasExited && LoadWindows(launching.Id);
            if (!ok && !launching.HasExited && ++attempts < 20) return;
            launching.Dispose();
            launching = null;
            status.Text = ok ? "演示已选中，尚未授权" : "未找到演示窗口，请刷新后手动选择";
            Sync();
            if (ok && !child) hint.Text = "要试填 WB-001，请勾选“允许填写和点击”，再点击“授权操作”。";
            return;
        }
        if (active == null) return;
        Grant current = Grant.Current();
        if (current == null || (child && !SessionGuard.IsChild()) || current.Id != active.Id || current.Pid != active.Pid || current.Hwnd != active.Hwnd ||
            current.CanAct != active.CanAct || current.CanSee != active.CanSee ||
            current.CanClick != active.CanClick || current.AllowChild != active.AllowChild ||
            current.FollowWindows!=active.FollowWindows || current.FollowDialogs!=active.FollowDialogs ||
            current.FollowTitle!=active.FollowTitle ||
            current.UntilTicks <= DateTime.UtcNow.Ticks)
        {
            bool expired=active.UntilTicks<=DateTime.UtcNow.Ticks;
            Revoke(expired?"授权已到期，请重新选择窗口":"授权已结束，请核对窗口后重新选择", (byte)(expired?2:3));
            return;
        }
        TimeSpan left = new TimeSpan(Math.Max(0L, current.UntilTicks - DateTime.UtcNow.Ticks));
        string rights = current.CanAct ? "可操作控件" : "只读控件";
        if (current.CanSee) rights += " · 窗口识别";
        if (current.CanClick) rights += " · 点击和拖动";
        if (current.AllowChild) rights += " · 已允许转发";
        if (current.FollowWindows) rights += " · 多窗";
        if (current.FollowDialogs) rights += " · 弹窗";
        if (current.FollowTitle) rights += " · 变标题";
        status.Text = string.Format("{0}   ·   剩余 {1:00}:{2:00}", rights, (int)left.TotalMinutes, left.Seconds);
        hint.Text = child && !current.AllowChild ?
            "主会话无法调用此窗口。如需转发，请停止授权，重新选择窗口和权限。" :
            !child && !current.AllowChild && WinBack.RiskyLogin(current) ? WinBack.LoginWarning :
            "保持面板运行。MCP 授权名为 "+Grant.Slot+"。"+(current.FollowTitle?"标题变化后需重新核对文档。":"标题变化会结束授权。");
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            timer.Dispose();
            tips.Dispose();
            if (launching != null) { launching.Dispose(); launching = null; }
        }
        base.Dispose(disposing);
    }
}
