using System;
using System.ComponentModel;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Windows.Forms;

[assembly: DefaultDllImportSearchPaths(DllImportSearchPath.System32)]

// A user-operated viewer for a Windows child session. This process doesn't start
// programs in that session, provide credentials, or establish normal RDP sessions.
// https://learn.microsoft.com/windows/win32/termserv/child-sessions
internal sealed class ChildHost : Form
{
    [DllImport("user32.dll")] private static extern bool SetProcessDPIAware();
    [DllImport("kernel32.dll")] private static extern uint WTSGetActiveConsoleSessionId();
    [DllImport("kernel32.dll")] private static extern bool ProcessIdToSessionId(uint pid, out uint session);
    [DllImport("kernel32.dll")] private static extern uint GetCurrentProcessId();
    [DllImport("wtsapi32.dll", SetLastError = true)]
    private static extern bool WTSIsChildSessionsEnabled(out bool enabled);
    [DllImport("wtsapi32.dll", SetLastError = true)]
    private static extern bool WTSEnableChildSessions(bool enable);
    [DllImport("wtsapi32.dll", SetLastError = true)]
    private static extern bool WTSGetChildSessionId(out uint id);
    [DllImport("wtsapi32.dll", SetLastError = true)]
    private static extern bool WTSQuerySessionInformationW(IntPtr server, uint id, int info,
        out IntPtr buffer, out uint bytes);
    [DllImport("wtsapi32.dll")] private static extern void WTSFreeMemory(IntPtr buffer);

    // IMsRdpExtendedSettings is an IUnknown interface, not an IDispatch property.
    // https://learn.microsoft.com/windows/win32/termserv/imsrdpextendedsettings-property
    [ComImport, Guid("302D8188-0052-4807-806A-362B628F9AC5")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IMsRdpExtendedSettings
    {
        [PreserveSig] int put_Property([MarshalAs(UnmanagedType.BStr)] string name,
            [In, MarshalAs(UnmanagedType.Struct)] ref object value);
        [PreserveSig] int get_Property([MarshalAs(UnmanagedType.BStr)] string name,
            [Out, MarshalAs(UnmanagedType.Struct)] out object value);
    }

    private sealed class ChildView : AxHost
    {
        // Microsoft MsRdpClient10NotSafeForScripting, available in desktop Windows 10+.
        public ChildView() : base("A0C63C30-F08D-4AB4-907C-34905D770C7D") {}

        private static object Dispatch(object target, string member, BindingFlags operation,
            params object[] args)
        {
            if (target == null) throw new InvalidOperationException("Windows 桌面控件未就绪。");
            return target.GetType().InvokeMember(member, BindingFlags.Public |
                BindingFlags.Instance | operation, null, target, args);
        }

        public int ConnectionState
        {
            get { return Convert.ToInt32(Dispatch(GetOcx(), "Connected", BindingFlags.GetProperty)); }
        }

        public int DisconnectDetail()
        {
            return Convert.ToInt32(Dispatch(GetOcx(), "ExtendedDisconnectReason", BindingFlags.GetProperty));
        }

        public void ConnectLocal()
        {
            object client = GetOcx();
            var extended = client as IMsRdpExtendedSettings;
            if (extended == null) throw new NotSupportedException("此组件未提供本机子会话接口。");
            object request = true, actual;
            const string key = "ConnectToChildSession";
            if (extended.put_Property(key, ref request) != 0)
                throw new NotSupportedException("无法指定本机子会话，已取消连接。");

            Dispatch(client, "Server", BindingFlags.SetProperty, "localhost");
            Dispatch(client, "DesktopWidth", BindingFlags.SetProperty, 1280);
            Dispatch(client, "DesktopHeight", BindingFlags.SetProperty, 800);
            object options = Dispatch(client, "AdvancedSettings6", BindingFlags.GetProperty);
            Dispatch(options, "SmartSizing", BindingFlags.SetProperty, true);
            Dispatch(options, "EnableAutoReconnect", BindingFlags.SetProperty, false);
            Dispatch(options, "RedirectClipboard", BindingFlags.SetProperty, false);
            Dispatch(options, "RedirectDrives", BindingFlags.SetProperty, false);

            // Mandatory read-back immediately before Connect. Never retry as ordinary RDP.
            if (extended.get_Property(key, out actual) != 0 || !(actual is bool) || !(bool)actual)
                throw new NotSupportedException("未能确认连接目标为本机子会话，已取消连接。");
            Dispatch(client, "Connect", BindingFlags.InvokeMethod);
        }

        public void DisconnectLocal()
        {
            if (ConnectionState != 0) Dispatch(GetOcx(), "Disconnect", BindingFlags.InvokeMethod);
        }
    }

    private static bool EnabledByWindows()
    {
        bool enabled;
        if (!WTSIsChildSessionsEnabled(out enabled)) throw new Win32Exception(Marshal.GetLastWin32Error());
        return enabled;
    }

    private static uint ChildId()
    {
        uint id;
        if (!WTSGetChildSessionId(out id)) throw new Win32Exception(Marshal.GetLastWin32Error());
        return id;
    }

    private static bool Active(uint id)
    {
        if (id == uint.MaxValue || id == 0) return false;
        IntPtr buffer;
        uint bytes;
        // WTSConnectState = 8, WTSActive = 0. The existence of an ID alone
        // does not prove the child session is still active.
        if (!WTSQuerySessionInformationW(IntPtr.Zero, id, 8, out buffer, out bytes))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        try { return buffer != IntPtr.Zero && bytes >= 4 && Marshal.ReadInt32(buffer) == 0; }
        finally { WTSFreeMemory(buffer); }
    }

    private static bool IsAdmin()
    {
        using (var identity = WindowsIdentity.GetCurrent())
            return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
    }

    private const string Caption = "WinBack  ·  本机子会话";
    private static void ChangeSetting(bool enable)
    {
        string action = enable ? "启用" : "停用";
        if (!IsAdmin()) throw new InvalidOperationException("此命令需要管理员权限。请核对程序和操作后，在管理员命令提示符中手动执行。");
        if (EnabledByWindows() == enable)
        {
            MessageBox.Show("本机子会话已" + action + "，无需更改。", Caption);
            return;
        }
        if (!enable && ChildId() != uint.MaxValue)
            throw new InvalidOperationException("请先在子会话中保存工作并注销该会话。仅断开连接可能保留会话。");
        string info = enable
            ? "启用后，本机应用可请求使用 Windows 子会话。子会话沿用当前用户的文件权限，不能单独锁定。\r\n"
            : "这可能影响在本机使用子会话的其他程序。请先确认所有相关会话已注销。\r\n";
        if (MessageBox.Show(info + "\r\n此更改对整台计算机持续生效。现在" + action + "本机子会话吗？",
            Caption, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
        if (!WTSEnableChildSessions(enable)) throw new Win32Exception(Marshal.GetLastWin32Error());
        if (EnabledByWindows() != enable) throw new InvalidOperationException("Windows 未确认更改，请检查系统策略。");
        MessageBox.Show("已" + action + "本机子会话。请返回普通权限窗口，点击“重新检测”。", Caption);
    }

    private static string Explain(Exception ex)
    {
        ex = ex.GetBaseException();
        if (ex is EntryPointNotFoundException || ex is DllNotFoundException)
            return "系统缺少 Windows 子会话组件。请检查 Windows 版本和组织策略。";
        return ex.Message + "  (0x" + ex.HResult.ToString("X8") + ")";
    }

    [STAThread]
    private static int Main(string[] args)
    {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            if (args.Length == 0)
            {
                if (IsAdmin()) throw new InvalidOperationException("请使用普通用户权限打开子会话窗口。");
                using (ChildHost form = new ChildHost()) Application.Run(form);
            }
            else if (args.Length == 1 && (args[0] == "--enable" || args[0] == "--disable"))
                ChangeSetting(args[0] == "--enable");
            else throw new ArgumentException("用法：WinBackChild.exe [--enable | --disable]");
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(Explain(ex), Caption, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }

    private static readonly Color Teal = Color.FromArgb(4, 106, 94);
    private static readonly Color Ink = Color.FromArgb(24, 45, 66);
    private static readonly Color Alert = Color.FromArgb(164, 48, 45);
    private readonly Label status = new Label(), guide = new Label();
    private readonly Button connect = new Button(), refresh = new Button(), disconnect = new Button();
    private readonly Panel surface = new Panel();
    private readonly Timer poll = new Timer { Interval = 700 };
    private ChildView view;
    private int ticks;
    private bool ready;
    private readonly float scale;
    private int Px(int x) { return (int)Math.Round(x * scale); }

    private void AddButton(Panel parent, Button button, string title, int x, int width, bool primary)
    {
        button.SetBounds(Px(x), Px(12), Px(width), Px(36));
        button.Text = title;
        button.FlatStyle = FlatStyle.Flat;
        button.FlatAppearance.BorderColor = primary ? Teal : Color.FromArgb(188, 202, 212);
        button.BackColor = primary ? Teal : Color.White;
        button.ForeColor = primary ? Color.White : Ink;
        button.Cursor = Cursors.Hand;
        parent.Controls.Add(button);
    }

    private ChildHost()
    {
        Text = Caption;
        AutoScaleMode = AutoScaleMode.None;
        Font = new Font("Microsoft YaHei UI", 10);
        BackColor = Color.White;
        ForeColor = Ink;
        StartPosition = FormStartPosition.CenterScreen;
        using (Graphics g = CreateGraphics()) scale = g.DpiX / 96f;
        Rectangle work = Screen.FromControl(this).WorkingArea;
        MinimumSize = new Size(Math.Min(work.Width, Px(720)), Math.Min(work.Height, Px(460)));
        ClientSize = new Size(Math.Min(work.Width - Px(40), Px(1120)), Math.Min(work.Height - Px(70), Px(854)));

        var bar = new Panel { Dock = DockStyle.Top, Height = Px(60) };
        AddButton(bar, connect, "连接子会话", 14, 122, true);
        AddButton(bar, disconnect, "断开", 146, 80, false);
        AddButton(bar, refresh, "重新检测", 236, 102, false);
        status.AutoEllipsis = true;
        status.SetBounds(Px(354), 0, Math.Max(0, bar.Width - Px(364)), bar.Height);
        status.TextAlign = ContentAlignment.MiddleLeft;
        bar.Controls.Add(status);
        bar.Resize += delegate { status.Width = Math.Max(0, bar.Width - Px(364)); };

        surface.Dock = DockStyle.Fill;
        surface.BackColor = Color.FromArgb(240, 246, 248);
        guide.Dock = DockStyle.Fill;
        guide.Padding = new Padding(Px(30));
        guide.TextAlign = ContentAlignment.MiddleCenter;
        guide.UseMnemonic = false;
        surface.Controls.Add(guide);
        var footer = new Panel { Dock = DockStyle.Bottom, Height = Px(74) };
        var hint = new Label {
            Text = "在子桌面打开下方程序，另开同一软件并授权新窗口。两边都要允许转发。请保持两个会话连接，勿最小化。",
            TextAlign = ContentAlignment.MiddleLeft, Dock = DockStyle.Top, Height = Px(36),
            Padding = new Padding(Px(14), 0, 0, 0), AutoEllipsis = true
        };
        var path = new TextBox { ReadOnly = true, BackColor = Color.White, ForeColor = Teal,
            BorderStyle = BorderStyle.None, Text = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Panel.exe") };
        path.SetBounds(Px(14), Px(39), ClientSize.Width - Px(28), Px(26));
        footer.Controls.Add(path);
        footer.Controls.Add(hint);
        footer.Resize += delegate { path.Width = Math.Max(0, footer.Width - Px(28)); };
        Controls.Add(surface);
        Controls.Add(bar);
        Controls.Add(footer);

        Shown += delegate { Inspect(); };
        refresh.Click += delegate { Inspect(); };
        connect.Click += delegate { OpenView(); };
        disconnect.Click += delegate { if (ConfirmClose()) ReleaseView("已断开连接", "可重新连接以查看仍在运行的子会话。"); };
        poll.Tick += delegate { CheckView(); };
        FormClosing += delegate(object sender, FormClosingEventArgs e) {
            if (e.CloseReason == CloseReason.UserClosing && !ConfirmClose()) { e.Cancel = true; return; }
            ReleaseView("", "");
            poll.Dispose();
        };
    }

    private void Report(string title, string text, bool error)
    {
        status.Text = title;
        status.ForeColor = error ? Alert : Teal;
        guide.Text = text;
    }

    private void Inspect()
    {
        disconnect.Enabled = connect.Enabled = false;
        refresh.Enabled = true;
        try
        {
            uint here;
            if (!ProcessIdToSessionId(GetCurrentProcessId(), out here) ||
                here != WTSGetActiveConsoleSessionId() || !Active(here))
            {
                Report("请在主桌面启动", "仅可从本机当前用户的主桌面打开本窗口。", true);
                return;
            }
            if (!EnabledByWindows())
            {
                Report("系统尚未启用子会话",
                    "如有权限，请在管理员命令提示符中进入本程序所在的 bin 目录，再运行\r\n\r\n" +
                    "WinBackChild.exe --enable\r\n\r\n核对并确认后，回到这里点击“重新检测”。\r\n" +
                    "停用前请在子桌面注销，再在管理员命令提示符中运行 WinBackChild.exe --disable。", true);
                return;
            }
            uint id = ChildId();
            if (Active(id))
            {
                Report("子会话 " + id + " 已有连接", "请使用现有连接。Windows 同一时间只支持一个已连接的子会话。", true);
                return;
            }
            Report("本机子会话已启用", "点击“连接子会话”打开或恢复本机的独立桌面。\r\n\r\n" +
                "应用窗口独立，文件和账号权限仍属于同一用户。请先保存工作。\r\n" +
                "断开连接后任务可能继续运行。需要结束时，请在子桌面内保存工作并注销。", false);
            connect.Enabled = true;
        }
        catch (Exception ex) { Report("无法检测本机子会话", Explain(ex), true); }
    }

    private void OpenView()
    {
        if (view != null) return;
        Inspect();
        if (!connect.Enabled) return;
        connect.Enabled = refresh.Enabled = false;
        Report("正在连接本机…", "", false);
        try
        {
            view = new ChildView();
            var init = (ISupportInitialize)view;
            init.BeginInit();
            view.Dock = DockStyle.Fill;
            surface.Controls.Add(view);
            view.BringToFront();
            init.EndInit();
            view.CreateControl();
            ticks = 0;
            ready = false;
            view.ConnectLocal();
            disconnect.Enabled = true;
            poll.Start();
        }
        catch (Exception ex)
        {
            ReleaseView("无法连接本机子会话", Explain(ex) +
                "\r\n\r\n请检查 Windows 版本、远程桌面 ActiveX 组件及组织策略。程序不会尝试普通远程桌面连接。");
        }
    }

    private void CheckView()
    {
        if (view == null) return;
        try
        {
            int state = view.ConnectionState;
            if (state == 1)
            {
                uint id = ChildId();
                if (Active(id))
                {
                    ready = true;
                    Report("本机子会话 " + id + " 已连接", "", false);
                    return;
                }
                Report("正在确认子会话…", "", false);
            }
            if (state == 0 && (ready || ticks >= 3))
            {
                int reason = view.DisconnectDetail();
                ReleaseView("连接已结束", "Windows 返回扩展断开代码 " + reason + "。\r\n" +
                    "如果尚未登录，请检查系统版本、登录条件及组织策略。点击“重新检测”后可重试。");
            }
            else if (++ticks >= 90)
                ReleaseView("子会话未就绪", "未在时限内确认活动的本机子会话。请检查系统状态，再点击“重新检测”。");
        }
        catch (Exception ex) { ReleaseView("连接状态检查失败", Explain(ex)); }
    }

    private bool ConfirmClose()
    {
        return view == null || MessageBox.Show(this,
            "断开后，子会话中的程序可能继续运行。若需结束任务，请先在子桌面中停止授权、保存工作并注销。\r\n\r\n现在断开吗？",
            Caption, MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
    }

    private void ReleaseView(string title, string detail)
    {
        poll.Stop();
        ChildView previous = view;
        view = null;
        if (previous != null)
        {
            try { previous.DisconnectLocal(); }
            catch (Exception ex) { detail += "\r\n关闭连接时 Windows 返回 " + Explain(ex); }
            finally { previous.Dispose(); }
        }
        refresh.Enabled = true;
        disconnect.Enabled = connect.Enabled = false;
        Report(title, detail, title != "已断开连接");
    }
}
