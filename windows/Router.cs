using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Automation;

// Plans never modify a window. Execution must reproduce the uniquely matched
// plan in the same permission scope. Never fall back after trying an action.
internal static partial class WinBack
{
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr hwnd,ref Point p);
    static string Hash(byte[] bytes) {
        using(var h=SHA256.Create())
            return BitConverter.ToString(h.ComputeHash(bytes),0,16).Replace("-","").ToLowerInvariant();
    }
    static string HashText(params object[] parts) { return Hash(Encoding.UTF8.GetBytes(json.Serialize(parts))); }
    static string Norm(string s) {
        return String.Join(" ", (s??"").Trim().Split((char[])null,StringSplitOptions.RemoveEmptyEntries)).ToUpperInvariant();
    }
    static string Location() {return child?"child":"main";}
    static byte[] Encode(Bitmap image) {
        using(var s=new MemoryStream()) {
            image.Save(s,ImageFormat.Png);
            Check(s.Length<=15000000,"图像超过预览限制，请缩小窗口。");
            return s.ToArray();
        }
    }
    static string Stamp(Bitmap image, int x, int y) {
        var rect=Rectangle.Intersect(new Rectangle(x-32,y-16,65,33),new Rectangle(0,0,image.Width,image.Height));
        using(var crop=image.Clone(rect,PixelFormat.Format32bppRgb)) return Hash(Encode(crop));
    }
    static Bitmap Capture() {
        CheckGrant(false);
        Check(g.CanSee,"未获窗口识别权限。请确认窗口不含敏感信息后手动授权。");
        Check(SessionGuard.PhysicalPixels(),"无法启用物理像素坐标，暂停视觉操作。");
        IntPtr hwnd=new IntPtr(g.Hwnd);
        var root=AutomationElement.FromHandle(hwnd);
        Check(NoPasswordControl(root),
            "发现密码控件或无法确认窗口，拒绝采集图像。");
        if(child) verifyParent(false);
        CheckGrant(false);
        var image=Vision.Capture(hwnd);
        try { CheckGrant(false); return image; } catch { image.Dispose(); throw; }
    }
    // Only explicitly requested preview produces a file. Its name cannot
    // come from the model, a UIA label, or the other process.
    static object SavePreview(Dictionary<string,object> response) {
        Grant current=Grant.Current();
        Check(g.CanSee && current!=null && current.Id==g.Id && current.CanSee,"预览权限已结束。");
        byte[] bytes=Convert.FromBase64String((string)response["png"]);
        Check(bytes.Length>=8 && bytes.Length<=15000000 && Hash(bytes)==(string)response["frame"] &&
            bytes[0]==137 && bytes[1]==80 && bytes[2]==78 && bytes[3]==71,"预览数据无效。");
        string path=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"Window-"+Guid.NewGuid().ToString("N")+".png");
        using (var file=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            file.Write(bytes,0,bytes.Length);
        response.Remove("png");
        response["file"]=path;
        response["privacy"]="已保存本机 PNG，用后请删除。";
        return response;
    }
    static object Observe(string method) {
        using(var image=Capture()) {
            if(method=="preview") {
                byte[] bytes=Encode(image);
                CheckGrant(false);
                var info=new Dictionary<string,object> {{"ok",true},{"session",Location()},{"app",g.App},
                    {"title",Clip(g.Title)},{"width",image.Width},{"height",image.Height},
                    {"frame",Hash(bytes)},{"png",Convert.ToBase64String(bytes)}};
                if(child) return info;
                return SavePreview(info);
            }
            var words=Vision.Read(image);
            CheckGrant(false);
            return new {ok=true,session=Location(),app=g.App,title=Clip(g.Title),width=image.Width,height=image.Height,
                words=words.Take(600).ToArray(),partial=words.Length>600};
        }
    }

    // A unique OCR word or a complete adjacent phrase on one line.
    internal static Rectangle[] Matches(Vision.Word[] words,string label) {
        string target=Norm(label).Replace(" ","");
        if(target.Length==0) return new Rectangle[0];
        var list=new List<Rectangle>();
        for(int i=0;i<words.Length;i++) {
            string found="";
            Rectangle box=new Rectangle(words[i].x,words[i].y,words[i].w,words[i].h);
            for(int j=i;j<Math.Min(words.Length,i+64) && words[i].line==words[j].line;j++) {
                var word=words[j];
                if(j>i && word.x-box.Right>Math.Max(16,word.h*2)) break;
                found+=Norm(word.text).Replace(" ","");
                if(!target.StartsWith(found,StringComparison.Ordinal)) break;
                box=Rectangle.Union(box,new Rectangle(word.x,word.y,word.w,word.h));
                if(found==target) { list.Add(box); break; }
            }
        }
        return list.ToArray();
    }
    sealed class Plan {
        public string route,op,target,state,signature,key,method,before;
        public int x,y,w,h,endX,endY;
        public Row row;
    }
    static string Provider(Plan p) {
        if(p.row==null || p.op=="find") return null;
        if(p.route=="win32-edit") return "EM_REPLACESEL";
        if(p.route==WeixinRoute) return WeixinProvider;
        if(child) return "UIAutomation";
        return "LegacyIAccessible."+(p.method=="set" ? "SetValue" :
            p.method=="select" ? "Select" : "DoDefaultAction");
    }
    static Plan FromUI(Inventory inv,Row r,string op,string target,string method,string source) {
        Check(r.enabled && !r.offscreen && r.actions.Contains(method),"控件不可操作，未切换为其他点击方式。");
        if(inv.weixinRestricted) {
            Check(source=="uia" && op=="click" && method=="invoke" && r.weixinPage!=null,WeixinWarning);
            var button=WeixinButton(r,inv);
            return new Plan {route=WeixinRoute,op=op,target=target,key=r.key,method=method,row=r,
                signature=button.signature};
        }
        if(r.nativeEdit && method=="set") {
            Check(source=="uia" && scoped!=null,"原生编辑框需要通过会话明确指定。");
            source="win32-edit";
        }
        return new Plan {route=source,op=op,target=target,key=r.key,method=method,row=r,state=r.state,
            signature=HashText(r.key,r.state,r.name,r.type,r.id)};
    }
    static Plan FindPlan(string operation,string label) {
        Check(label.Length<=160 && !String.IsNullOrWhiteSpace(label),"需要长度为 1 至 160 的目标。");
        bool drag=operation=="drag" && scoped!=null;
        Check(operation=="click" || operation=="set" || operation=="select" || operation=="toggle" || drag ||
              operation=="find" || operation=="point","支持 click、set、select、toggle、find、point。");
        string method=operation=="click"?"invoke":operation;
        bool point=operation=="point" || drag, byId=label.StartsWith("#",StringComparison.Ordinal);
        Check(scoped==null || !scoped.modal || !point,"弹窗不得按坐标操作。");
        if (point) Check(child && g.CanClick,"图像坐标点击仅限显式授权的子会话，请先绑定子窗口。");
        var inv=Scan();
        Check(scoped==null || (!inv.partial && !inv.password),"含密码或不完整的窗口不得自动操作。");
        Check(!inv.partial || point || operation=="find","控件列表不完整，停止按名称或识别文字操作。");
        if(!point) {
            if (scoped!=null && label.StartsWith("@",StringComparison.Ordinal)) {
                var direct=Unique(inv,label.Substring(1));
                return FromUI(inv,direct,operation,label,method,"uia");
            }
            var named=inv.rows.Where(r=>byId ? r.id==label.Substring(1) :
                        (r.name.Length<120 && Norm(r.name)==Norm(label))).ToList();
            Check(!byId || label.Length>1,"需要完整的 AutomationId。");
            var actionable=named.Where(r=>operation=="find" || r.actions.Contains(method)).ToList();
            Check(actionable.Count<=1,"有多个同名控件，无法唯一定位。请改用 #AutomationId。");
            if(actionable.Count==1) {
                Row row=actionable[0];
                if(operation=="find") return new Plan{route="uia",row=row,key=row.key,op=operation,target=label};
                Check(!byId || named.Count==1,"控件 ID 重复，请缩小范围。");
                return FromUI(inv,row,operation,label,method,"uia");
            }
            Check(!byId,"指定 ID 不存在或不支持所需动作。请尝试界面上实际可见的文字。");
            Check(!named.Any(r=>!r.enabled || r.offscreen),"目标已禁用或在可视区外，停止操作。");
        }
        Check(!inv.weixinRestricted || operation=="find",WeixinWarning);
        Check(scoped==null || !scoped.modal,"不在弹窗中使用图像推断。");
        Check(g.CanSee && !inv.password, "控件未命中。需要窗口识别授权，且目标不能含密码控件。");
        using(var image=Capture()) {
            int x=0,y=0,endX=0,endY=0;
            if(point) {
                string[] parts=label.Split(',', '@');
                Check(parts.Length==(drag?5:3) && Int32.TryParse(parts[0],NumberStyles.None,CultureInfo.InvariantCulture,out x)
                     && Int32.TryParse(parts[1],NumberStyles.None,CultureInfo.InvariantCulture,out y)
                     && x>=0 && y>=0 && x<image.Width && y<image.Height && parts[parts.Length-1]==Hash(Encode(image)),
                     "坐标或图像版本不符，请重新 preview，按原图使用 x,y@frame。");
                if(drag) Check(Int32.TryParse(parts[2],NumberStyles.None,CultureInfo.InvariantCulture,out endX)
                     && Int32.TryParse(parts[3],NumberStyles.None,CultureInfo.InvariantCulture,out endY)
                     && endX>=0 && endY>=0 && endX<image.Width && endY<image.Height && (x!=endX || y!=endY),
                     "拖动终点无效。");
            } else {
                var found=Matches(Vision.Read(image),label);
                Check(found.Length==1,found.Length>1?"文字匹配不唯一，已停止。":"未识别到完整目标文字。可按需申请 preview 后人工核对。");
                x=found[0].Left+found[0].Width/2;
                y=found[0].Top+found[0].Height/2;
                if(operation=="find") return new Plan{route="ocr",op=operation,target=label,x=x,y=y,w=image.Width,h=image.Height};
                var screen=new Point(x,y);
                Check(ClientToScreen(new IntPtr(g.Hwnd),ref screen),"无法确认客户区坐标。");
                var overlap=inv.rows.Where(r=>r.actions.Count>0 &&
                    r.element.Current.BoundingRectangle.Contains(screen.X,screen.Y)).ToList();
                if(overlap.Count>0) {
                    Check(overlap.Count==1 && (String.IsNullOrEmpty(overlap[0].name) || Norm(overlap[0].name)==Norm(label)),
                        "识别结果与控件不一致，请手动核实。");
                    return FromUI(inv,overlap[0],operation,label,method,"ocr-uia");
                }
                Check(operation=="click","识别到文字，但没有支持该动作的控件。不会将文字发送给其他窗口。");
            }
            Check(child && g.CanClick && g.CanSee && g.AllowChild,
                "需要绑定子会话并单独允许子会话点击。不会在主桌面按坐标点击。");
            Check(Grant.GetForegroundWindow()==new IntPtr(g.Hwnd),"请在子桌面内将目标窗口放在前台。");
            return new Plan {route=drag?"child-drag":point?"child-image":"child-ocr",op=operation,target=label,
                x=x,y=y,endX=endX,endY=endY,w=image.Width,h=image.Height,signature=point?Hash(Encode(image)):Stamp(image,x,y)};
        }
    }
    static string Ticket(Plan p,long until) {
        string message=null;
        if(scoped!=null && scoped.modal) {
            var dialog=Scan();
            Check(!dialog.partial && !dialog.password,"弹窗内容无法核实。");
            message=HashText(dialog.rows.Select(r=>new {r.key,r.enabled,r.offscreen,r.state}).ToArray());
        }
        p.before=scoped!=null && p.op=="set" && p.row!=null ? Read(p.row) : null;
        return until.ToString(CultureInfo.InvariantCulture)+"-"+HashText(until,g.Id,parentId,Location(),
            p.route,p.op,p.target,p.key,p.state,p.signature,p.x,p.y,p.w,p.h,scoped==null?null:scoped.pin,message,
            Provider(p),p.before);
    }
    static object DemoLayers() {
        DemoOnly();
        Check(g.CanSee,"本自测需要在面板勾选允许窗口识别。");
        Check(!child || g.CanClick,"在子会话自测还需勾选允许子会话点击。");
        Thread.Sleep(4000);
        Check(DemoRow("Result").name=="等待查询","请先在演示窗口点重置。");
        Plan text=FindPlan("find","BLUE");
        Check(text.route=="ocr","未能用 OCR 定位自绘文字，已停止。");
        Plan edit=FindPlan("set","#Query");
        Route(new[]{"run","set","#Query", Ticket(edit,DateTime.UtcNow.AddSeconds(60).Ticks),"WB-001"});
        Check(Read(DemoRow("Query"))=="WB-001","演示输入未生效。");
        Plan button=FindPlan("click","#Search");
        Route(new[]{"run","click","#Search",Ticket(button,DateTime.UtcNow.AddSeconds(60).Ticks)});
        Check(DemoRow("Result").name=="已找到 WB-001","演示查询未通过。");
        if(child) {
            Plan target=FindPlan("click","BLUE");
            Check(target.route=="child-ocr","没有得到唯一的子会话目标。");
            Route(new[]{"run","click","BLUE",Ticket(target,DateTime.UtcNow.AddSeconds(60).Ticks)});
            Check(DemoRow("Result").name=="BLUE OK","未观察到子会话中的 BLUE OK，请人工检查。");
        }
        return new {ok=true,session=Location(),uia="WB-001",ocr="BLUE",childClick=child?"BLUE OK":"未绑定子会话，没有点击图像"};
    }
    static object Route(string[] args) {
        if(args[0]=="preview" || args[0]=="vision") {
            Check(args.Length==1,"此命令不需要其他参数。");
            return Observe(args[0]);
        }
        bool go=args[0]=="run";
        Check((args[0]=="auto" || go) && args.Length>=3 && args.Length==(go?(args[1]=="set"?5:4):3),
            "请用 auto 动作 目标，确认后用 run 动作 目标 ticket [文字]。");
        Check(!go || args[1]!="find","find 只用于观察。");
        CheckGrant(go);
        if (!go && args[1]!="find") RequireWriteFocus();
        var p=FindPlan(args[1],args[2]);
        CheckGrant(go);
        if (!go && p.op!="find") RequireWriteFocus();
        if(!go) {
            // A nominal UIA action does not guarantee the target exposes a
            // background-safe interface. Resolve without invoking it.
            string ticket=g.CanAct && p.op!="find"?Ticket(p,DateTime.UtcNow.AddSeconds(60).Ticks):null;
            if(ticket!=null && p.row!=null) {
                if(p.route=="win32-edit")
                    NativeEdit.Bind(g,p.row.element.Current.NativeWindowHandle,p.before,"",delegate { CheckGrant(true); });
                else if(!child && p.route!=WeixinRoute) NoFocus.Bind(g,p.row.element,p.method,p.state);
                CheckGrant(true);
            }
            return new {ok=true,session=Location(),binding=WindowKey(g),app=g.App,title=Clip(g.Title),route=p.route,provider=Provider(p),
                operation=p.op,target=p.target,control=p.row,x=p.x,y=p.y,endX=p.endX,endY=p.endY,width=p.w,height=p.h,
                ticket=ticket,note="仅定位，未执行。操作前请核对账号、窗口和目标。凭据 60 秒有效。"};
        }
        long until;
        Check(Int64.TryParse(args[3].Split('-')[0],out until) && until>DateTime.UtcNow.Ticks &&
            until<=DateTime.UtcNow.AddSeconds(61).Ticks && Ticket(p,until)==args[3],
            "定位结果、授权或图像已变化，或凭据超时，请重新核对。");
        if(p.route==WeixinRoute) {
            NavigateWeixin(p);
            return new {ok=true,session=Location(),submitted=true,verified=true,route=p.route,provider=Provider(p),
                page=p.row.weixinPage=="login" ? "proxy" : "login",note="已核实微信页面切换，未修改代理配置。"};
        }
        if(p.row!=null) {
            Act(p.row,p.method,p.op=="set"?args[4]:p.state,p.before);
        } else {
            Check(child && g.CanClick && g.CanSee && g.AllowChild,"只允许子会话内的已授权点击。");
            using(var image=Capture()) {
                Check(p.w==image.Width && p.h==image.Height &&
                       (p.route=="child-ocr"?Stamp(image,p.x,p.y):Hash(Encode(image)))==p.signature,
                       "目标图像已变化，已停止。");
            }
            SubmitGuarded(delegate(Action confirm) {
                if(p.op=="drag") ChildClick.Drag(g,p.x,p.y,p.endX,p.endY,p.w,p.h,confirm);
                else ChildClick.Click(g,p.x,p.y,p.w,p.h,confirm);
            });
        }
        return new {ok=true,session=Location(),submitted=true,route=p.route,provider=Provider(p),
            note="调用已发出。请通过 scan 或 vision 核对实际结果，避免重复。"};
    }
}
