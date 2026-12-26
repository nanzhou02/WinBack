using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Windows.Automation;

// The foreground policy is shared by probe, planning and every submission.
// Reading a selected window never grants permission to activate it.
internal static partial class WinBack
{
    // A real classic WeChat login button activated the process even through
    // LegacyIAccessible. Never probe that behaviour by clicking on the user’s
    // desktop. Restrict just that window, not the signed-in application.
    internal const string LoginWarning="经典微信登录窗口的按钮会抢占前台，主桌面仅允许读取。";
    internal static bool RiskyLogin(Grant target) {
        return target!=null && String.Equals(target.App,"WeChat",StringComparison.OrdinalIgnoreCase) &&
            target.ClassName=="WeChatLoginWndForPC";
    }
    // Also applied to grants from older panels and to every subsequent
    // authorization check, so the epoch and all owned windows agree.
    static Grant EffectiveGrant() {
        var live=Grant.Current();
        if(!child && RiskyLogin(live) && !live.AllowChild) live.CanAct=false;
        return live;
    }

    // Reads only the local slot, window identity and foreground. No UIA tree,
    // pixels, titles, credentials, focus changes, child forwarding or tickets.
    static object Readiness() {
        string state;
        Grant bound=Grant.Inspect(out state);
        bool extended=false;
        int seconds=0;
        if(bound!=null) {
            extended=bound.FollowWindows || bound.FollowDialogs || bound.FollowTitle;
            seconds=(int)Math.Max(0,(bound.UntilTicks-DateTime.UtcNow.Ticks)/TimeSpan.TicksPerSecond);
            IntPtr h=new IntPtr(bound.Hwnd);
            if(seconds==0) state="expired";
            else if(SessionGuard.Here<=0 || SessionGuard.Here!=SessionGuard.ConsoleId ||
                !SessionGuard.Active(SessionGuard.Here)) state="wrong_desktop";
            else if(bound.AllowChild) state="child_probe_required";
            else if(Grant.IsIconic(h)) state="minimized";
            else if(!Grant.IsWindowEnabled(h) && !bound.FollowDialogs) state="popup";
            else {
                Focus f=Foreground(bound,false);
                if(!f.allowed) state=f.state=="unknown"?"unknown_foreground":"foreground";
                else if(!bound.CanAct || RiskyLogin(bound)) state="read_only";
                else state="authorized";
            }
        }
        return new {ok=true,strictBackground=true,state=state,extended=extended,
            remaining_seconds=seconds,canAct=state=="authorized",foreground_fallback=false};
    }

    sealed class Focus {
        public IntPtr hwnd;
        public int owner;
        public string state, reason;
        public bool allowed;
    }

    static Focus Foreground() {
        return Foreground(g,child);
    }

    static Focus Foreground(Grant bound,bool insideChild) {
        var f=new Focus {state="unknown",
            reason="无法确认前台窗口或进程，已停止操作。不会尝试激活目标。" };
        IntPtr h=Grant.GetForegroundWindow();
        // A user can switch between unrelated foreground programs. Check every
        // sampled HWND (including the one read while the old owner was queried).
        // Never debounce away a takeover by the target, or an unknown owner.
        for(int i=0; i<3; i++) {
            int pid=h==IntPtr.Zero ? 0 : Grant.Owner(h);
            bool target=h==new IntPtr(bound.Hwnd);
            if (pid<=0 || (target && pid!=bound.Pid)) return f;
            IntPtr next=Grant.GetForegroundWindow();
            bool allowed=insideChild ? target : pid!=bound.Pid;
            if (allowed && next!=h) { h=next; continue; }
            if (Grant.Owner(h)!=pid) return f;
            f.hwnd=h; f.owner=pid;
            f.state=target ? "target" : pid==bound.Pid ? "same-process" : "other";
            f.allowed=allowed;
            f.reason=allowed ? null : insideChild
                ? "请只在子桌面内将授权的目标窗口放在前台。不会切换主桌面窗口。"
                : "目标程序正在使用主桌面前台。请先切换到其他程序，让目标软件留在后台。";
            break;
        }
        return f;
    }

    static Focus RequireWriteFocus() {
        Focus f=Foreground();
        Check(f.allowed,f.reason);
        return f;
    }

    // A provider can open a modal window and block inside Invoke. Sample while
    // the provider runs, not only after it returns. Polling is not an OS lock.
    static void SubmitGuarded(Action<Action> dispatch) {
        CheckGrant(true);
        RequireWriteFocus();
        Grant bound=g;
        bool insideChild=child;
        int changed=0;
        TimerCallback sample=delegate {
            if (!Foreground(bound,insideChild).allowed)
                Interlocked.Exchange(ref changed,1);
        };
        Action stable=delegate {
            sample(null);
            Check(Volatile.Read(ref changed)==0,"检测到前台窗口变化，已停止。请人工检查结果，不要重试。");
        };
        bool attempted=false;
        using (var monitor=new Timer(sample,null,25,25)) {
            try {
                dispatch(delegate {
                    Check(!attempted,"已提交过此操作，拒绝再次发送。");
                    CheckGrant(true);
                    stable();
                    if (child) {
                        verifyParent(true);
                        CheckGrant(true);
                    }
                    stable();
                    attempted=submitted=true;
                });
                Check(attempted,"尚未确认此次操作。");
                stable();
                for (int i=0;i<10;i++) { Thread.Sleep(45); stable(); }
                CheckGrant(true,true);
                stable();
            } catch {
                if (attempted || submitted) Grant.Revoke(g.Id);
                throw;
            }
        }
    }

    static bool NoPasswordControl(AutomationElement root) {
        return root!=null && root.Current.ProcessId==g.Pid && !root.Current.IsPassword &&
            root.FindFirst(TreeScope.Descendants,
                new PropertyCondition(AutomationElement.IsPasswordProperty,true))==null;
    }

    static Dictionary<string,int> Counts() {
        return new Dictionary<string,int> {{"read",0},{"set",0},{"invoke",0},{"select",0},{"toggle",0}};
    }

    // Aggregate only. Do not read control names, identifiers or ValuePattern.Value,
    // capture pixels, mint tickets, or execute an action to test for support.
    static object Probe() {
        Inventory inv=Scan(true);
        bool dpi=SessionGuard.PhysicalPixels();
        bool? ocr=CheckPc.OcrAvailable(), wgc=CheckPc.WgcAvailable();
        bool? privacy=null;
        if (g.CanSee) {
            try { privacy=!inv.password && NoPasswordControl(AutomationElement.FromHandle(new IntPtr(g.Hwnd))); }
            catch (Exception) { privacy=null; }
        }
        CheckGrant(false);
        Focus focus=Foreground();
        bool captureCandidate=g.CanSee && dpi && privacy==true;
        bool clickGranted=child && g.AllowChild && g.CanAct && g.CanSee && g.CanClick;
        bool mayAct=focus.allowed && g.CanAct;
        bool point=clickGranted && captureCandidate && focus.allowed;
        var patterns=Counts();
        var eligible=Counts();
        foreach (Row row in inv.rows) {
            foreach (string action in row.actions) {
                patterns[action]++;
                if (action=="read" || (mayAct && !inv.partial && row.enabled && !row.offscreen &&
                    !(action=="select" && row.state=="selected"))) eligible[action]++;
            }
        }
        var operations=new List<string>();
        if (inv.rows.Count>0 || (captureCandidate && ocr==true)) operations.Add("find");
        if (eligible["read"]>0) operations.Add("read");
        if (eligible["invoke"]>0 || (point && ocr==true && !inv.partial)) operations.Add("click");
        foreach (string op in new[]{"set","select","toggle"})
            if (eligible[op]>0) operations.Add(op);
        if (point) operations.Add("point");
        var tips=new List<string>();
        if (!focus.allowed) tips.Add(focus.reason);
        if (!child && RiskyLogin(g)) tips.Add(LoginWarning);
        else if (!g.CanAct) tips.Add("仅允许读取。修改需要在授权面板中单独确认。");
        if (!child && IsWeixin(g)) tips.Add("微信登录页面的按钮以 scan 和 auto 的实际检查为准，探测仅统计控件模式。");
        if (inv.partial) tips.Add("控件树不完整。请缩小范围，暂停根据控件或文字执行操作。");
        if (eligible.Any(pair=>pair.Key!="read" && pair.Value>0))
            tips.Add("先用 scan 核对目标，再用 auto 取得操作计划。");
        else if (mayAct && !inv.partial)
            tips.Add(point ? "可在子会话内核对预览图后定位。" :
                "未发现可直接修改的控件。不会在主桌面改用键鼠。");
        if (g.CanSee && privacy!=true) tips.Add("发现密码控件或无法排除密码控件。请勿采集图像。");
        if (g.CanSee && !dpi) tips.Add("无法确认物理像素坐标，视觉功能暂停。");
        if (captureCandidate && ocr!=true) tips.Add("未确认 Windows OCR 可用。请检查用户语言和 OCR 组件。");
        if (tips.Count==0) tips.Add("可使用 scan 检查已授权的窗口。");
        return new {
            ok=true, strictBackground=true, session=Location(), canAct=g.CanAct, canSee=g.CanSee, canClick=clickGranted,
            foreground=new {focus.state,focus.allowed,focus.reason},
            uia=new {inv.visited,inv.skipped,inv.partial,patterns,eligible},
            vision=new {authorized=g.CanSee, physicalPixels=dpi, passwordCheckPassed=privacy,
                ocrAvailable=ocr,wgcAvailable=wgc,captureCandidate,captureTested=false},
            operations,recommendations=tips
        };
    }
}
