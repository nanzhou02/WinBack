using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Automation;

// One command at a time. Caller-specified points require a verified child session.
internal static partial class WinBack
{
    const int MaxNodes = 260;
    static volatile bool submitted;
    static volatile Grant g;
    static Action<bool> verifyParent;
    static Guid parentId;
    static bool child { get { return verifyParent!=null; } }
    internal static void MarkSubmitted() { submitted=true; }
    static readonly JavaScriptSerializer json = new JavaScriptSerializer {MaxJsonLength=24000000};
    static string Clip(string text) {
        text = text ?? "";
        if (text.Length <= 120) return text;
        int end = Char.IsHighSurrogate(text[119]) ? 119 : 120;
        return text.Substring(0, end) + "…";
    }
    static void Check(bool condition, string message) {
        if (!condition) throw new InvalidOperationException(message);
    }
    static void CheckGrant(bool write,bool after=false) {
        Grant live = EffectiveGrant();
        Check(live != null && live.Id == g.Id, "窗口、标题或授权已变化。请在面板中重新选择，再扫描。");
        if (child) Check(SessionGuard.IsChild() && live.AllowChild,"子会话已断开或未授权。");
        else Check(SessionGuard.Here>0 && SessionGuard.Here==SessionGuard.ConsoleId &&
            SessionGuard.Active(SessionGuard.Here),"主桌面会话不可用，已停止。");
        Check(!write || child || (!RiskyLogin(g) && !RiskyLogin(live)), LoginWarning);
        Check(!write || (g.CanAct && live.CanAct), "当前仅有读取权限。操作需要在面板中单独授权。");
        if (scoped!=null) {
            CheckScope(live,after);
            if(write) RequireWriteFocus();
            return;
        }
        IntPtr h = new IntPtr(g.Hwnd);
        Check(!Grant.IsIconic(h), "请将目标窗口从最小化恢复，再切回其他应用。");
        Check(Grant.IsWindowEnabled(h), "目标窗口不可用，可能存在弹窗。请手动检查。");
        if (write) RequireWriteFocus();
    }
    internal static string MakeKey(Guid grant, int[] runtime, string type, string id, string name) {
        Check(runtime != null && runtime.Length != 0, "缺少运行时标识。");
        string body = json.Serialize(new object[] { grant.ToString("N"),runtime,type,id,name });
        using (var hash = SHA256.Create()) {
            return BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(body)),0,10)
                .Replace("-","").ToLowerInvariant();
        }
    }
    sealed class Row
    {
        public string key, type, id, name;
        public bool enabled, offscreen, multiline, nativeEdit;
        public List<string> actions = new List<string>();
        public string state;
        public string weixinPage;
        [ScriptIgnore] public AutomationElement element;
        [ScriptIgnore] public string parentButton;
    }
    static T Pattern<T>(AutomationElement el, AutomationPattern p) where T : class {
        object result;
        return el.TryGetCurrentPattern(p,out result) ? result as T : null;
    }
    static Row Describe(AutomationElement element, bool aggregate=false) {
        var c = element.Current;
        Check(!c.IsPassword && c.ProcessId == g.Pid && c.ControlType!=ControlType.Window, "跳过密码、其他进程或子窗口。");
        string type = c.ControlType.ProgrammaticName.Replace("ControlType.","");
        string name = aggregate ? "" : (c.Name ?? "");
        string id = aggregate ? "" : (c.AutomationId ?? "");
        var row = new Row {key=aggregate ? null : MakeKey(g.Id,element.GetRuntimeId(),type,id,name), name=Clip(name),
            id=Clip(id), type=type, element=element, enabled=c.IsEnabled, offscreen=c.IsOffscreen};
        if (type=="Edit" || type=="ComboBox" || type=="Document") {
            row.multiline=type=="Document" || (scoped!=null && type=="Edit" &&
                Grant.Multiline(c.NativeWindowHandle));
            var value = Pattern<ValuePattern>(element,ValuePattern.Pattern);
            if (value != null) {
                row.actions.Add("read");
                if ((type!="Document" || scoped!=null) && !value.Current.IsReadOnly) row.actions.Add("set");
            } else if (scoped!=null && Pattern<TextPattern>(element,TextPattern.Pattern)!=null) {
                row.actions.Add("read");
                if(row.multiline && !scoped.modal && NativeEdit.Supported(g,c.NativeWindowHandle)) {
                    row.nativeEdit=true;
                    row.actions.Add("set");
                }
            }
        }
        if (type=="Button" || type=="Hyperlink" || type=="MenuItem" || type=="SplitButton") {
            if (Pattern<InvokePattern>(element,InvokePattern.Pattern) != null) row.actions.Add("invoke");
        }
        if (type=="ListItem" || type=="TabItem" || type=="RadioButton" || type=="TreeItem") {
            var item=Pattern<SelectionItemPattern>(element,SelectionItemPattern.Pattern);
            if (item!=null) { row.actions.Add("select"); row.state = item.Current.IsSelected?"selected":"unselected"; }
        }
        if (type=="CheckBox") {
            var check = Pattern<TogglePattern>(element,TogglePattern.Pattern);
            if (check!=null) { row.actions.Add("toggle"); if (!aggregate) row.state=check.Current.ToggleState.ToString(); }
        }
        return row;
    }
    sealed class Inventory
    {
        public List<Row> rows = new List<Row>();
        public int visited, skipped;
        public bool partial, password, weixinRestricted;
        readonly TreeWalker walker = TreeWalker.ControlViewWalker;
        public void Walk(AutomationElement parent, int depth, bool aggregate,string parentButton=null) {
            int limit=scoped==null ? MaxNodes : 4096;
            if (depth > 22 || visited>=limit) { partial=true; return; }
            var node=walker.GetFirstChild(parent);
            while (node!=null) {
                if (visited>=limit) { partial=true; return; }
                visited++;
                try {
                    if(node.Current.IsPassword) { password=true; skipped++; }
                    else if (node.Current.ProcessId==g.Pid && node.Current.ControlType!=ControlType.Window) {
                        Row row=Describe(node,aggregate);
                        row.parentButton=parentButton;
                        if (aggregate || row.name.Length!=0 || row.actions.Count!=0 || row.id.Length!=0) rows.Add(row);
                        if (row.type!="Edit") Walk(node,depth+1,aggregate,row.type=="Button" ? row.key : parentButton);
                    } else skipped++;
                } catch (Exception) { skipped++; partial=true; }
                node=walker.GetNextSibling(node);
            }
        }
    }
    static Inventory Scan(bool aggregate=false) {
        CheckGrant(false);
        var root = AutomationElement.FromHandle(new IntPtr(g.Hwnd));
        Check(root!=null && root.Current.ProcessId==g.Pid,"无法读取该窗口。");
        Inventory inv = new Inventory();
        inv.Walk(root,1,aggregate);
        if(!aggregate && !child && IsWeixin(g)) RestrictWeixin(inv);
        CheckGrant(false);
        return inv;
    }
    static Row Unique(Inventory scan, string key) {
        var hits = scan.rows.Where(x=>x.key==key).ToList();
        Check(hits.Count==1, "控件已变化、重复或未找到。请重新 scan 核对。");
        var fresh=Describe(hits[0].element);
        Check(fresh.key==key, "控件已变化，请重新扫描。");
        if(scan.weixinRestricted) {
            fresh.actions.RemoveAll(a=>!hits[0].actions.Contains(a));
            fresh.weixinPage=hits[0].weixinPage;
        }
        return fresh;
    }
    static Row DemoRow(string id) {
        var hits=Scan().rows.Where(x=>x.id==id).ToList();
        Check(hits.Count==1,"演示窗口未找到唯一控件 "+id);
        return hits[0];
    }
    static string Read(Row r) {
        CheckGrant(false);
        Check(r.actions.Contains("read"),"该控件不支持值读取，请查看 scan 中的 name。");
        var p = Pattern<ValuePattern>(r.element,ValuePattern.Pattern);
        Check(!r.element.Current.IsPassword,"无法读取。");
        string value;
        if (p!=null) value=p.Current.Value ?? "";
        else {
            var text=Pattern<TextPattern>(r.element,TextPattern.Pattern);
            Check(scoped!=null && text!=null,"无法读取。");
            value=text.DocumentRange.GetText(65537);
        }
        CheckGrant(false);
        if(scoped!=null) {
            Check(value!=null && value.Length<=65536,"文本过长，无法完整核对。");
            return value.Replace("\r\n","\n");
        }
        return value.Length<=1024 ? value : value.Substring(0,Char.IsHighSurrogate(value[1023]) ? 1023 : 1024)+"…";
    }
    static void Act(Row source,string op,string text,string before=null) {
        CheckGrant(true);
        Row row=Describe(source.element);
        Check(row.key==source.key && row.nativeEdit==source.nativeEdit && row.enabled && !row.offscreen,
            "控件变化、禁用或不在可见区域，请手动检查。");
        Check(row.actions.Contains(op), "当前控件不支持此操作。不会改用模拟键鼠。");
        var e=row.element;
        // Standard patterns are reserved for a separately authorized child
        // session where the target must already be the foreground window.
        Action send=null;
        switch(op) {
            case "set":
                if(scoped!=null)
                    Check(text!=null && text.Length<=10000 && !text.Contains("\r") && !text.Contains("\0") &&
                        !text.Any(ch=>Char.IsControl(ch) && ch!='\n' && ch!='\t'),"只支持有限长度的非敏感文本。");
                else Check(text!=null && text.Length<=1024 && !text.Contains("\n") && !text.Contains("\r"), "仅支持不超过 1024 个字符的单行非敏感文本。");
                var v = Pattern<ValuePattern>(e,ValuePattern.Pattern);
                Check(!e.Current.IsPassword && (row.nativeEdit ? v==null : v!=null && !v.Current.IsReadOnly),"不可写入。");
                if(scoped!=null) text=text.Replace("\n","\r\n");
                if(row.nativeEdit) {
                    Check(before!=null,"缺少编辑框原文。");
                    send=NativeEdit.Bind(g,e.Current.NativeWindowHandle,before,text,delegate { CheckGrant(true); });
                } else if(child) send=delegate { v.SetValue(text); };
                break;
            case "invoke":
                var button=Pattern<InvokePattern>(e,InvokePattern.Pattern);
                Check(button!=null,"按钮不可用。");
                if(child) send=button.Invoke;
                break;
            case "select":
                var item=Pattern<SelectionItemPattern>(e,SelectionItemPattern.Pattern);
                Check(item!=null && !item.Current.IsSelected,"选项不可用或已经选中。");
                if(child) send=item.Select;
                break;
            case "toggle":
                var check=Pattern<TogglePattern>(e,TogglePattern.Pattern);
                Check(check!=null && source.state==row.state && row.state==text,"必须提供最新状态 On、Off 或 Indeterminate，请重新检查。");
                if(child) send=check.Toggle;
                break;
            default: throw new InvalidOperationException("不支持的操作。");
        }
        if(send==null) send=NoFocus.Bind(g,e,op,text);
        SubmitGuarded(delegate(Action confirm) {
            Row last=Describe(e);
            Check(last.key==row.key && last.nativeEdit==row.nativeEdit && last.state==row.state &&
                last.enabled && !last.offscreen && last.actions.Contains(op),"提交前控件已变化。");
            if(scoped!=null && op=="set")
                Check(before!=null && Read(last)==before,"提交前原文已变化，停止覆盖。");
            confirm();
            if(op=="invoke") InvokeOwned(send);
            else send();
        });
    }
    static void DemoOnly() {
        using (var p=Process.GetProcessById(g.Pid)) {
            string exe=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"WinBackDemo.exe");
            Check(g.Title=="WinBack Demo" && String.Equals(p.MainModule.FileName,exe,StringComparison.OrdinalIgnoreCase),
                "自测仅能用于本工具包的 WinBack Demo。");
        }
        CheckGrant(true);
    }
    static object Demo() {
        DemoOnly();
        Thread.Sleep(4000);
        Check(DemoRow("Result").name=="等待查询","请先在演示窗口点重置，再切换到其他程序。");
        Act(DemoRow("Query"),"set","WB-001");
        Check(Read(DemoRow("Query"))=="WB-001","没有读到测试输入，已停止。");
        Act(DemoRow("Search"),"invoke",null);
        string result=DemoRow("Result").name;
        Check(result=="已找到 WB-001","未读到预期结果，请目视检查。");
        return new {ok=true, result=result, note="两次操作后抽查均未发现前台窗口变化。只代表这个演示，不代表其他程序。"};
    }
    static object Run(string[] args) {
        Check(args.Length>0,"用法见 README.md，先运行 scan。");
        string op=args[0].ToLowerInvariant();
        if (!child && op=="ready" && args.Length==1) return Readiness();
        if (!child) {
            g=EffectiveGrant();
            Check(g!=null,"未找到有效授权。请启动面板、选择一个窗口并授权。");
            Check(SessionGuard.Here==SessionGuard.ConsoleId && SessionGuard.Here>0 && SessionGuard.Active(SessionGuard.Here),
                 "请在本机主桌面运行命令。子会话只需打开面板。");
            if(g.AllowChild) {
                string reply=Bridge.Forward(g,args);
                var response=json.DeserializeObject(reply) as Dictionary<string,object>;
                Check(response!=null && response.ContainsKey("ok"),"未收到有效答复。");
                object maybe;
                if (response.TryGetValue("maybeSubmitted",out maybe) && Object.Equals(maybe,true))
                    MarkSubmitted();
                if(!Object.Equals(response["ok"],true))
                    throw new InvalidOperationException(response.ContainsKey("error")?(string)response["error"]:"请人工核对此次操作。");
                if(op=="preview") return SavePreview(response);
                return response;
            }
        }
        if(op=="scope") return ScopedCommand(args);
        Check(!g.FollowTitle && !g.FollowWindows && !g.FollowDialogs,"扩展窗口授权需通过 MCP 窗口会话使用。");
        if (op=="probe" && args.Length==1) return Probe();
        if (op=="test-layers" && args.Length==1) return DemoLayers();
        if (op=="auto" || op=="run" || op=="vision" || op=="preview") return Route(args);
        int expected=(op=="scan" || op=="demo") ? 1 :
            (op=="read" || op=="invoke" || op=="select") ? 2 : (op=="set" || op=="toggle") ? 3 : -1;
        Check(args.Length==expected,"命令或参数不正确，见 README.md。");

        if (op=="demo") return Demo();
        if (op=="scan") {
            var scan=Scan();
            return new {ok=true, binding=WindowKey(g), app=g.App, title=Clip(g.Title), pid=g.Pid, canAct=g.CanAct,
                session=child?"child":"main", canSee=g.CanSee, canClick=child && g.CanClick && g.CanSee && g.CanAct,
                partial=scan.partial, skipped=scan.skipped, controls=scan.rows};
        }
        if (op!="read") CheckGrant(true);
        var inventory=Scan();
        Check(op=="read" || !inventory.partial,"控件列表不完整，已停止操作。");
        Row target=Unique(inventory,args[1]);
        if (op=="read") return new {ok=true, binding=WindowKey(g), value=Read(target)};
        Check(!inventory.weixinRestricted,"微信登录页导航需要先使用 auto click 核对目标。");
        Act(target,op,args.Length==3 ? args[2] : null);
        return new {ok=true, submitted=true, note="已发出操作，尚未验证结果。重新 scan 核对，勿盲目重试。"};
    }
    internal static string ChildRequest(Bridge.Request req,Grant target,Action<bool> verify) {
        submitted=false;
        try {
            SessionGuard.PhysicalPixels();
            g=target;
            g.CanSee &= req.see;
            g.CanAct &= req.act;
            g.FollowDialogs &= req.dialogs;
            g.FollowTitle &= req.titles;
            g.FollowWindows &= req.windows;
            parentId=req.main;
            verifyParent=verify;
            if(req.args[0]!="scope") CheckGrant(false);
            var answer=Run(req.args);
            if(req.args[0]!="scope") CheckGrant(false);
            return json.Serialize(answer);
        } catch (Exception ex) {
            if (submitted) Grant.Revoke(target.Id);
            return json.Serialize(new {ok=false, maybeSubmitted=submitted,
                error=ex is InvalidOperationException ? ex.Message : ex.GetType().Name});
        } finally { verifyParent=null; g=null; parentId=Guid.Empty; }
    }
    internal static void ConfigureOutput() {
        // CREATE_NO_WINDOW callers have only a pipe. Changing the console code
        // page in that case can fail before the JSON response is written.
        var utf8=new UTF8Encoding(false);
        if (Console.IsOutputRedirected)
            Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),utf8) { AutoFlush=true });
        else Console.OutputEncoding=utf8;
    }
    internal static string[] Arguments(string[] args) {
        if (args.Length>0 && args[0]=="--slot") {
            if (args.Length<3 || !Grant.SelectSlot(args[1])) {
                throw new InvalidDataException("invalid panel slot");
            }
            args=args.Skip(2).ToArray();
        }
        bool classic=args.Length==4 && args[0]=="run-stdin" && args[1]=="set";
        if(classic || (args.Length==8 && args[0]=="scope" && args[3]=="run" && args[4]=="set" && args[7]=="--stdin-value")) {
            using(var input=new StreamReader(Console.OpenStandardInput(),new UTF8Encoding(false,true),false)) {
                char[] buffer=new char[10001];
                int count=input.ReadBlock(buffer,0,buffer.Length);
                if(count>10000) throw new InvalidDataException();
                string value=new String(buffer,0,count);
                if(classic) return new[]{"run","set",args[2],args[3],value};
                args[7]=value;
            }
        }
        return args;
    }
    static int Main(string[] args) {
        SessionGuard.InitDpi();
        ConfigureOutput();
        try {args=Arguments(args);}
        catch {
            Console.WriteLine("{\"ok\":false,\"error\":\"invalid panel slot or UTF-8 value\"}"); return 1;
        }
        if (args.Length==1 && args[0]=="doctor") { CheckPc.Report(); return 0; }
        using (var mutex=new Mutex(false,@"Local\WinBackOneActionV2")) {
            bool acquired;
            try { acquired=mutex.WaitOne(0); } catch (AbandonedMutexException) { acquired=true; }
            if(!acquired) { Console.WriteLine("{\"ok\":false,\"error\":\"busy\"}"); return 2; }
            try {
                string output=null;
                int code=0;
                var worker=new Thread(delegate() {
                    try { SessionGuard.PhysicalPixels(); output=json.Serialize(Run(args)); }
                    catch (Exception ex) {
                        if (submitted && g!=null) Grant.Revoke(g.Id);
                        output=json.Serialize(new {ok=false, maybeSubmitted=submitted,
                            error=ex is InvalidOperationException ? ex.Message : ex.GetType().Name,
                            next=submitted?"可能已执行。授权已撤销，请人工检查，不要重试。":"已停止，请核对当前窗口和面板。"});
                        code=1;
                    }
                });
                worker.SetApartmentState(ApartmentState.MTA);
                worker.IsBackground=true;
                worker.Start();
                if(!worker.Join(30000)) {
                    if (g!=null) Grant.Revoke(g.Id);
                    Console.WriteLine("{\"ok\":false,\"maybeSubmitted\":true,\"error\":\"操作超时，结果未知。请停止并人工检查，勿重试。\"}");
                    return 3;
                }
                Console.WriteLine(output); return code;
            } finally { mutex.ReleaseMutex(); }
        }
    }
}
