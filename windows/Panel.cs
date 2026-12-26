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
    private static void Main()
    {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
        try
        {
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
        Text = (child ? "WinBack  ·  子会话" : "WinBack  ·  主会话") + "窗口授权";
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(241, 245, 248);
        ForeColor = Ink;
        AutoScroll = true;
        Rectangle area = Screen.PrimaryScreen.WorkingArea;
        int height = Math.Min(Px(628), area.Height - Px(60));
        int width = Math.Min(Px(664) + (height < Px(628) ? SystemInformation.VerticalScrollBarWidth : 0),
                             area.Width - Px(32));
        ClientSize = new Size(width, height);
        AutoScrollMinSize = new Size(Px(664), Px(628));
        Panel body = Place(this, new Panel(), 0, 0, 664, 628);
        Note(body, "WinBack", 21, 12, 128, 35, Ink, 18, true);
        Label session = Note(body, child ? "子会话" : "主会话", 155, 16, 78, 28,
                             child ? Color.FromArgb(44, 76, 146) : Teal, 10, true);
        session.BackColor = child ? Color.FromArgb(222, 232, 252) : Color.FromArgb(214, 237, 232);
        session.TextAlign = ContentAlignment.MiddleCenter;
        Note(body, "授权本机会话中的一个窗口，最长 30 分钟", 22, 48, 381, 25, Muted, 10.5f, false);
        demo = MakeButton(body, "打开演示", child ? 536 : 407, 21, 106, 38, Teal);
        if (!child)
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

        Panel options = Place(body, new Panel { BackColor = Color.White }, 22, 216, 620, 224);
        Note(options, "附加权限", 18, 8, 112, 31, Ink, 12, true);
        Note(options, "默认只读。控件信息会返回给 AI，可能含有业务数据。", 136, 8, 464, 31, Muted, 10, false);
        Permission(options, consent, "允许填写和点击", 49, "可修改字段、触发按钮、选项和开关。");
        Permission(options, capture, "允许窗口识别", 91, "可识别文字并获取窗口图片，可能含敏感信息。");
        Permission(options, pointer, "允许子会话点击", 133,
                   child ? "先启用上面两项。允许按图中位置实际点击。" : "仅在子会话面板中可用。主桌面不执行坐标点击。");
        Permission(options, relay, child ? "允许主会话转发命令" : "绑定子会话中的同一程序", 175,
                   child ? "仅限同一用户。两边须授权同一程序和所需权限。" : "子会话也须授权，双方共同许可的操作才会执行。");
        for (int y = 44; y <= 170; y += 42)
            Place(options, new Panel { BackColor = BackColor }, 20, y, 580, 1);

        status = Note(body, "未授权", 22, 449, 620, 32, Teal, 12, true);
        hint = Note(body, "", 22, 482, 620, 28, Muted, 10, false);
        start = MakeButton(body, "授权只读", 22, 519, 304, 43, Color.White);
        start.FlatAppearance.BorderSize = 0;
        stop = MakeButton(body, "停止授权", 338, 519, 304, 43, Alert);
        Note(body, "请勿最小化目标窗口。可切到其他应用，个别程序仍可能抢焦点。",
             22, 568, 620, 25, Muted, 10, false);
        Note(body, "停止授权或关闭面板会阻止后续请求，已经发出的操作无法撤回。",
             22, 593, 620, 25, Muted, 10, false);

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

    private void ResetPermissions()
    {
        consent.Checked = capture.Checked = pointer.Checked = relay.Checked = false;
    }

    private void Sync()
    {
        Grant selected = windows.SelectedItem as Grant;
        bool idle = active == null && launching == null;
        windows.Enabled = reload.Enabled = demo.Enabled = idle;
        consent.Enabled = capture.Enabled = relay.Enabled = idle && selected != null;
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
        g.CanAct = consent.Checked;
        g.CanSee = capture.Checked;
        g.CanClick = child && g.CanAct && g.CanSee && pointer.Checked;
        g.AllowChild = relay.Checked;
        Grant.Publish(g);
        active = g;
        Sync();
        CheckState();
    }

    private void Revoke(string message)
    {
        Grant.Publish(null);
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
            current.UntilTicks <= DateTime.UtcNow.Ticks)
        {
            Revoke("授权已结束，请重新选择窗口");
            return;
        }
        TimeSpan left = new TimeSpan(Math.Max(0L, current.UntilTicks - DateTime.UtcNow.Ticks));
        string rights = current.CanAct ? "可操作控件" : "只读控件";
        if (current.CanSee) rights += " · 窗口识别";
        if (current.CanClick) rights += " · 坐标点击";
        if (current.AllowChild) rights += " · 已允许转发";
        status.Text = string.Format("{0}   ·   剩余 {1:00}:{2:00}", rights, (int)left.TotalMinutes, left.Seconds);
        hint.Text = child && !current.AllowChild ?
            "主会话无法调用此窗口。如需转发，请停止授权，重新选择窗口和权限。" :
            "保持面板运行，在主会话的 Codex 中指定任务。目标窗口标题变化会结束授权。";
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
