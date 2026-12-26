using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Windows.Automation;

// The service can select only opaque references from the current local grant.
// "Active" below is the logical target. No native focus or Z-order operation.
internal static partial class WinBack
{
    sealed class WindowInfo {
        public string key,title,parent;
        public bool dialog,modal;
        public long hwnd;
    }

    sealed class Binding {
        public Grant target;
        public string epoch,pin,selected,current;
        public List<WindowInfo> windows=new List<WindowInfo>();
        public bool modal;
    }
    static Binding scoped;

    static string WindowKey(Grant w) {
        return HashText(w.Id,parentId,Location(),w.Pid,w.Started,w.ClassName,w.Hwnd);
    }
    static Binding Resolve(Grant root,string requested) {
        var state=new Binding();
        state.epoch=HashText(WindowKey(root),root.CanAct,root.CanSee,root.CanClick,root.AllowChild,
            root.FollowTitle,root.FollowWindows,root.FollowDialogs);
        Grant[] roots=root.Related(false);
        Check(roots.Length>=1 && roots.Length<=12 && roots[0].Hwnd==root.Hwnd,"授权窗口已丢失或数量超限。");
        if(requested=="root") requested=WindowKey(root);
        Check(roots.Count(r=>WindowKey(r)==requested)==1,"选择的窗口已变化。");
        var seen=new HashSet<long>();
        foreach(var start in roots) {
            string parent=null;
            Grant row=start;
            bool popup=false;
            for(int depth=0; ;depth++) {
                Check(row.Pid==root.Pid && row.Started==root.Started && row.Id==root.Id &&
                    seen.Add(row.Hwnd) && depth<=4 && row.ValidWindow(),"窗口身份或弹窗归属已变化。");
                string key=WindowKey(row);
                state.windows.Add(new WindowInfo {key=key,parent=parent,title=row.Title,hwnd=row.Hwnd,
                    modal=popup,dialog=popup});
                var owned=row.Related(true);
                if(Grant.IsWindowEnabled(new IntPtr(row.Hwnd))) {
                    Check(owned.Length==0,"发现非模态附属窗口，请先人工检查。");
                    break;
                }
                Check(root.FollowDialogs && owned.Length==1,"存在未授权或不唯一的模态弹窗，已停止。");
                parent=key;
                row=owned[0];
                popup=true;
            }
            if(popup) Check(!state.modal,"多个窗口同时弹出对话框，请人工检查。");
            if(popup || (!state.modal && WindowKey(start)==requested)) {
                state.modal=popup;
                state.selected=WindowKey(start);
                state.target=row;
                state.current=WindowKey(row);
            }
        }
        Check(state.target!=null && !Grant.IsIconic(new IntPtr(state.target.Hwnd)),"目标窗口已最小化或不可用。");
        state.pin=HashText(state.epoch,state.selected,state.current,state.windows);
        return state;
    }

    static Grant Intersect(Grant live) {
        if(child) {
            live.CanSee &= g.CanSee;
            live.CanAct &= g.CanAct;
            live.FollowDialogs &= g.FollowDialogs;
            live.FollowWindows &= g.FollowWindows;
            live.FollowTitle &= g.FollowTitle;
        }
        return live;
    }

    // A submitted action may itself close the dialog, disable the owner or
    // change the title. A fresh, valid same-grant topology is still required.
    static void CheckScope(Grant live,bool after) {
        Binding now=Resolve(Intersect(live),scoped.selected);
        Check(now.epoch==scoped.epoch && (after || now.pin==scoped.pin),"窗口列表、标题或目标已变化。");
    }

    static void InvokeOwned(InvokePattern button) {
        if(scoped==null || child || !g.FollowDialogs) {button.Invoke();return;}
        // Some UIA providers wait synchronously for a modal to be dismissed.
        // Only a newly bound modal permits returning early. The pending call
        // is never resent. This path runs in the single-command main CLI.
        Exception failure=null;
        var thread=new Thread(delegate() {try {button.Invoke();} catch(Exception ex) {failure=ex;}});
        thread.SetApartmentState(ApartmentState.MTA);
        thread.IsBackground=true;
        thread.Start();
        while(!thread.Join(70)) {
            var live=Grant.Current();
            Check(live!=null && live.Id==g.Id,"操作期间授权已失效。");
            if(!Grant.IsWindowEnabled(new IntPtr(g.Hwnd))) {
                var next=Resolve(live,scoped.selected);
                if(next.epoch==scoped.epoch && next.modal && next.current!=scoped.current) return;
            }
        }
        if(failure!=null) throw failure;
    }

    static object LiveImage() {
        Check(!scoped.modal,"弹窗不允许图像操作。");
        using(var first=Capture()) {
            byte[] png=Encode(first);
            Check(png.Length<=3200000,"窗口图像过大。");
            var words=Vision.Read(first);
            Check(words.Length<=600,"文字识别结果过多。");
            using(var second=Capture()) {
                string frame=Hash(png);
                Check(frame==Hash(Encode(second)),"窗口图像不稳定。");
                return new {width=first.Width,height=first.Height,frame=frame,
                    png=Convert.ToBase64String(png),words=words};
            }
        }
    }

    // scope ROOT PIN OP ...  Only inventory permits "-" in place of a pin.
    static object ScopedCommand(string[] args) {
        Check(args.Length>=4,"缺少窗口引用、版本或动作。");
        string op=args[3];
        Binding bound=Resolve(g,args[1]);
        Check((op=="windows" && args[2]=="-") || args[2]==bound.pin,"目标窗口、标题或授权已变化。");
        scoped=bound;
        g=bound.target;
        try {
            CheckGrant(false);
            object result=null;
            if(op=="windows" && args.Length==4) { }
            else if(op=="scan" && args.Length==4) {
                var inv=Scan();
                Check(!inv.partial && !inv.password,"发现密码框或控件树不完整，停止读取和操作。");
                result=new {controls=inv.rows};
            } else if(op=="read" && args.Length==5) {
                var inv=Scan();
                Check(!inv.partial && !inv.password,"拒绝读取含密码或不完整的窗口。");
                var row=Unique(inv,args[4]);
                Check(!row.offscreen && row.enabled,"控件未显示或已禁用。");
                result=new {text=Read(row)};
            } else if(op=="image" && args.Length==4) result=LiveImage();
            else if(op=="auto" || op=="run") result=Route(args.Skip(3).ToArray());
            else throw new InvalidOperationException("不支持该窗口操作。");
            CheckGrant(false,submitted);
            Focus focus=Foreground();
            return new {ok=true,strictBackground=true,session=Location(),version=1,
                grant=bound.epoch,pin=bound.pin,selected=bound.selected,current=bound.current,
                windows=bound.windows,pid=g.Pid,program=g.App,canAct=CanUseControls,writeBlock=WriteBlock,canSee=g.CanSee,
                canClick=child && g.AllowChild && g.CanAct && g.CanSee && g.CanClick,
                followWindows=g.FollowWindows,followDialogs=g.FollowDialogs,followTitle=g.FollowTitle,
                foreground=new {focus.state,focus.allowed},result=result};
        } finally {scoped=null;}
    }
}
