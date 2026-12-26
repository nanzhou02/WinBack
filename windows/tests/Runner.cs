using System;
using System.Reflection;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Serialization.Metadata;
using System.Windows.Automation;
// Test-only provider. The Windows build dispatches via NoFocus.cs instead.
internal static class NoFocus {
 public static Action Bind(Grant g, AutomationElement e, string op, string text) {
    if(Grant.mode=="group-noaccess") throw new InvalidOperationException("不提供后台接口");
    object p;
    switch(op) {
      case "set": e.TryGetCurrentPattern(ValuePattern.Pattern,out p); return ()=>((ValuePattern)p).SetValue(text);
      case "invoke": e.TryGetCurrentPattern(InvokePattern.Pattern,out p); return ((InvokePattern)p).Invoke;
      case "select": e.TryGetCurrentPattern(SelectionItemPattern.Pattern,out p); return ((SelectionItemPattern)p).Select;
      case "toggle": e.TryGetCurrentPattern(TogglePattern.Pattern,out p); return ((TogglePattern)p).Toggle;
      default: throw new InvalidOperationException();
    }
 }
}
public static partial class Runner {
 static Type T=typeof(WinBack);
 public static bool Submitted => (bool)T.GetField("submitted",BindingFlags.NonPublic|BindingFlags.Static).GetValue(null);
 static int n=0,failed=0;
 static string last;
 static void Check(bool pass,string title) {
     n++;if(!pass)failed++;
     Console.WriteLine("{0} {1}",pass?"PASS":"FAIL",title);
     if(!pass)Console.WriteLine(last);
 }
 static JsonElement Call(string mode, string[] args, bool success,string err="",string action="",bool revoke=false) {
     T.GetField("submitted", BindingFlags.NonPublic|BindingFlags.Static).SetValue(null,false);
     Grant.mode=mode;Grant.reads=0;Grant.valueReads=0;Grant.revoked=false;Grant.ct=0;Grant.action="";Vision.captures=0;
     if(mode.StartsWith("wx-")) SetWeixin(mode);
     var run=T.GetMethod("Run",BindingFlags.NonPublic|BindingFlags.Static);
     bool ok=false;
     try {
       var result=run.Invoke(null,new object[]{args});
       last=new System.Web.Script.Serialization.JavaScriptSerializer().Serialize(result);
       ok=!JsonDocument.Parse(last).RootElement.TryGetProperty("ok",out var flag)||flag.GetBoolean();
     } catch(TargetInvocationException e) { last=e.InnerException.Message; }
     Check(ok==success && (success||last.Contains(err)) && Grant.action==action && Grant.revoked==revoke, mode+" "+String.Join(" ",args.Take(3)));
     return JsonDocument.Parse(ok?last:"{}").RootElement;
 }
 static JsonElement Child(string mode, string[] args, bool ok,string action="",bool writeAllowed=true,int main=1) {
   Grant.action="";Grant.mode=mode;Grant.ct=0;Grant.revoked=false;Vision.captures=0;
   int verifyCount=0;
   var req=new Bridge.Request {main=new Guid(main,0,0,0,0,0,0,0,0,0,0),args=args,act=writeAllowed,see=true};
   last=WinBack.ChildRequest(req,Grant.Current(),v=>{if(v)verifyCount++;});
   var result=JsonDocument.Parse(last).RootElement;
   Check(result.GetProperty("ok").GetBoolean()==ok && Grant.action==action && verifyCount==(action==""?0:1),mode+" child request "+String.Join(" ",args.Take(3)));
   return result;
 }
 static bool Has(JsonElement node,string operation) {
   return node.GetProperty("operations").EnumerateArray().Any(x=>x.GetString()==operation);
 }
 static int Count(JsonElement node,string bucket,string action) {
   return node.GetProperty("uia").GetProperty(bucket).GetProperty(action).GetInt32();
 }
 static void ProbeTests(string invokeKey,string readKey) {
   foreach(var scenario in new[]{("base","authorized"),("expired","expired"),("minimized","minimized"),
           ("readonly","read_only"),("modal","popup"),("inactive","wrong_desktop"),("login","read_only"),
           ("child","child_probe_required"),("foreground","foreground")}) {
       var health=Call(scenario.Item1,new[]{"ready"},true);
       Check(health.GetProperty("state").GetString()==scenario.Item2 && Grant.reads==0 && Vision.captures==0 &&
             !Submitted && !last.Contains("mock") && !last.Contains("demo") && !last.Contains("ticket"),
             "readiness without UI content or action: "+scenario.Item1);
   }
   var probe=new[]{"probe"};
   var basic=Call("vision",probe,true);
   Check(basic.GetProperty("strictBackground").GetBoolean() && basic.GetProperty("session").GetString()=="main",
       "strict capability ABI identifies main session");
   Check(Grant.reads==0 && Vision.captures==0 && !Submitted && !last.Contains("demo") && !last.Contains("mock") &&
       !last.Contains("Query") && !last.Contains("Search") && !last.Contains("ticket") && !last.Contains("测试"),
       "probe reads no identifiers or field values, captures no frame and issues no ticket");
   Check(new[]{"read","invoke","select","toggle","set"}.All(a=>Count(basic,"patterns",a)==1 && Count(basic,"eligible",a)==1),
       "live pattern counts and eligible controls");
   Check(Has(basic,"click") && Has(basic,"set") && Has(basic,"toggle") && !Has(basic,"point") && !basic.GetProperty("canClick").GetBoolean(),
       "main session only offers UIA writes");
   var vision=basic.GetProperty("vision");
   Check(vision.GetProperty("authorized").GetBoolean() && vision.GetProperty("captureCandidate").GetBoolean() &&
       !vision.GetProperty("captureTested").GetBoolean() && vision.GetProperty("wgcAvailable").ValueKind==JsonValueKind.Null,
       "probe does not claim an untested capture");
   var limited=Call("readonly",probe,true);
   Check(!Has(limited,"set") && Has(limited,"find") && Has(limited,"read") && Count(limited,"eligible","invoke")==0 &&
       Count(limited,"patterns","invoke")==1 && !limited.GetProperty("canSee").GetBoolean(),"read-only permissions are not write capabilities");
   var login=Call("login",probe,true);
   Check(!login.GetProperty("canAct").GetBoolean() && !Has(login,"click") && Has(login,"read") &&
       login.GetProperty("recommendations").EnumerateArray().Any(r=>r.GetString()==WinBack.LoginWarning),
       "known activating login window downgraded to read-only");
   var blocked=Call("login",new[]{"auto","click","#Search"},true);
   Check(blocked.GetProperty("ticket").ValueKind==JsonValueKind.Null,"risky window cannot get a ticket");
   Call("login",new[]{"invoke",invokeKey},false,"登录窗口");
   var protectedWindow=Call("group-login",new[]{"scope","root","-","windows"},true);
   Check(!protectedWindow.GetProperty("canAct").GetBoolean(),"scoped grant also enforces the login restriction");
   Check(!WinBack.RiskyLogin(new Grant{App="WeChat",ClassName="WeChatMainWndForPC"}) &&
       !WinBack.RiskyLogin(new Grant{App="Other",ClassName="WeChatLoginWndForPC"}),
       "do not restrict other processes or a different client window");
   var privacy=Call("visionsecret",probe,true).GetProperty("vision");
   Check(!privacy.GetProperty("passwordCheckPassed").GetBoolean() && !privacy.GetProperty("captureCandidate").GetBoolean() &&
       Vision.captures==0 && Grant.reads==0,"password blocks image candidate without reading values");
   var noDpi=Call("visionnodpi",probe,true).GetProperty("vision");
   Check(!noDpi.GetProperty("captureCandidate").GetBoolean(),"unavailable physical coordinates block vision");
   var noOcr=Call("visionnoocr",probe,true).GetProperty("vision");
   Check(!noOcr.GetProperty("ocrAvailable").GetBoolean() && noOcr.GetProperty("captureCandidate").GetBoolean(),
       "capture and OCR capabilities are independent");
   foreach(string mode in new[]{"disabled","offscreen"}) {
      var p=Call(mode,probe,true);
      Check(!Has(p,"click") && Count(p,"patterns","invoke")==1 && Count(p,"eligible","invoke")==0,"exclude "+mode+" actions");
   }
   var partial=Call("incomplete",probe,true);
   Check(partial.GetProperty("uia").GetProperty("partial").GetBoolean() && !Has(partial,"click"),"incomplete traversal has no write capabilities");
   Call("incomplete",new[]{"invoke",invokeKey},false,"不完整");
   Call("incomplete",new[]{"auto","click","#Search"},false,"不完整");
   Call("expired",probe,false,"未找到有效授权");
   Call("inactive",probe,false,"主桌面");
   Call("normal",new[]{"probe","extra"},false,"参数");
   Call("allowchild",probe,true,"","forward:probe");
   var child=Child("childvisionclick",probe,true);
   Check(child.GetProperty("strictBackground").GetBoolean() && child.GetProperty("session").GetString()=="child" &&
       child.GetProperty("canAct").GetBoolean() && child.GetProperty("foreground").GetProperty("allowed").GetBoolean() &&
       Has(child,"point") && child.GetProperty("canClick").GetBoolean() && Vision.captures==0,
       "bound child is explicitly authorized, no pointer event");
   var reduced=Child("childvisionclick",probe,true,"",false);
   Check(!Has(reduced,"point") && !Has(reduced,"click") && !reduced.GetProperty("canClick").GetBoolean(),"child respects parent read-only grant");
   var unfocused=Child("childnofg",probe,true);
   Check(!unfocused.GetProperty("foreground").GetProperty("allowed").GetBoolean() && !Has(unfocused,"set"),
       "child must own foreground in its own session");
   foreach(string mode in new[]{"foreground","sameprocess","noactive","noowner"}) {
      var denied=Call(mode,probe,true);
      Check(!denied.GetProperty("foreground").GetProperty("allowed").GetBoolean() && !Has(denied,"click") && Has(denied,"read"),
          "unsafe foreground is inspectable, cannot act: "+mode);
      Call(mode,new[]{"invoke",invokeKey},false,"前台");
      Call(mode,new[]{"auto","click","#Search"},false,"前台");
   }
   Call("foreground",new[]{"read",readKey},true);
   Call("foreground",new[]{"auto","find","Search"},true);
   Call("visionforeground",new[]{"auto","click","查找"},false,"前台");
   Check(Vision.captures==0 && !Submitted,"unsafe foreground stops before OCR");
   Call("vision",new[]{"auto","point","1,2@bad"},false,"仅限显式授权");
   Check(Vision.captures==0,"main-session point fails before capture");
   Call("latefocus",new[]{"invoke",invokeKey},false,"前台");
   Check(!Submitted,"foreground rechecked immediately before submission");
   Call("borrowed",new[]{"invoke",invokeKey},false,"前台窗口变化","invoke",true);
   Check(Submitted,"temporary foreground takeover during invocation stopped and revoked");
   Call("childerror",new[]{"run","click","x","old"},false,"child-stopped","forward:run click x old");
   Check(Submitted,"child uncertainty retained by parent");
 }
 static void ScopeTests() {
    var windows=new[]{"scope","root","-","windows"};
    var group=Call("group",windows,true);
    var rows=group.GetProperty("windows").EnumerateArray().ToArray();
    Check(rows.Length==2 && group.GetProperty("current").GetString()==rows[0].GetProperty("key").GetString(),"two authorized windows, logical root");
    string second=rows[1].GetProperty("key").GetString();
    string pin=group.GetProperty("pin").GetString();
    Call("group",new[]{"scope","root","-","scan"},false,"变化");
    Call("group",new[]{"scope","arbitrary","-","windows"},false,"变化");
    Call("group",new[]{"scope",second,pin,"scan"},false,"变化");
    var other=Call("group",new[]{"scope",second,"-","windows"},true);
    Check(other.GetProperty("current").GetString()==second && !Submitted,"selecting another window does not send input");
    Call("group-title",new[]{"scope","root",pin,"scan"},false,"变化");
    Call("group",new[]{"scope","root",pin,"run","click","@stale","bad"},false,"控件");
    var scan=Call("group",new[]{"scope","root",pin,"scan"},true).GetProperty("result");
    var edit=scan.GetProperty("controls")[0];
    string key=edit.GetProperty("key").GetString();
    var value=Call("group",new[]{"scope","root",pin,"read",key},true);
    Check(value.GetProperty("result").GetProperty("text").GetString()=="测试","scoped read");
    var plan=Call("group",new[]{"scope","root",pin,"auto","set","@"+key},true).GetProperty("result");
    string ticket=plan.GetProperty("ticket").GetString();
    var exec=new[]{"scope","root",pin,"run","set","@"+key,ticket,"第一行\n第二行\n"};
    Call("group",exec,true,"","set:第一行\r\n第二行\r\n");
    Call("group-title",exec,false,"变化");
    Call("group-drift",exec,false,"变化");
    Call("group-latedrift",exec,false,"原文已变化");
    Check(!Submitted,"text drift between ticket validation and dispatch blocked");
    Call("group-noaccess",new[]{"scope","root",pin,"auto","set","@"+key},false,"后台接口");
    Call("group-noaccess",exec,false,"后台接口");
    Check(!Submitted,"no fallback if the main-session accessibility pattern is absent");
    var nested=Call("group-popup",windows,true);
    var modal=nested.GetProperty("windows")[1];
    Check(modal.GetProperty("modal").GetBoolean() && nested.GetProperty("current").GetString()==modal.GetProperty("key").GetString()
       && modal.GetProperty("parent").GetString()==nested.GetProperty("selected").GetString(),"disabled parent with one owned modal");
    Call("group-popup",new[]{"scope","root",pin,"scan"},false,"变化");
    Call("group-popup",new[]{"scope","root",nested.GetProperty("pin").GetString(),"image"},false,"弹窗");
    string popupPin=nested.GetProperty("pin").GetString();
    string popupTicket=Call("group-popup",new[]{"scope","root",popupPin,"auto","click","#Search"},true)
        .GetProperty("result").GetProperty("ticket").GetString();
    Call("group-popup-other",new[]{"scope","root",popupPin,"run","click","#Search",popupTicket},false,"变化");
    Call("group-foreign",windows,false,"归属");
    Call("group-ambiguous",windows,false,"不唯一");
    Call("group-nongrant",windows,false,"未授权");
    Call("group-nonmodal",windows,false,"非模态");
    Call("group-cycle",windows,false,"归属");
    Call("group",new[]{"scan"},false,"MCP");
    var child=Child("childvisionclick",windows,true);
    Check(child.GetProperty("canClick").GetBoolean() && child.GetProperty("session").GetString()=="child","scoped child inventory");
    string childPin=child.GetProperty("pin").GetString();
    var screen=Child("childvisionclick",new[]{"scope","root",childPin,"image"},true).GetProperty("result");
    string frame=screen.GetProperty("frame").GetString();
    string target="12,15,33,45@"+frame;
    var preview=Child("childvisionclick",new[]{"scope","root",childPin,"auto","drag",target},true).GetProperty("result");
    Check(preview.GetProperty("route").GetString()=="child-drag","child drag only with pinned full frame");
    string dragTicket=preview.GetProperty("ticket").GetString();
    Child("childvisionclick",new[]{"scope","root",childPin,"run","drag",target,dragTicket},true,"drag:12,15-33,45");
    Child("childvisionclick",new[]{"scope","root",childPin,"run","drag","12,15,34,45@"+frame,dragTicket},false);
    Child("childvisionclick",new[]{"scope","root",childPin,"auto","drag","12,15,300,350@"+frame},false);
    Child("childvisionclick",new[]{"scope","root",childPin,"auto","drag","12,15,12,15@"+frame},false);
    Child("childvisionclickchanged",new[]{"scope","root",childPin,"run","drag",target,dragTicket},false);
    Call("group",new[]{"scope","root",pin,"auto","drag",target},false,"仅限显式授权");
 }
 static int Contract(string[] args) {
    // Test-only UI provider. One process per native request, persisted value
    // for an independent UIA readback by the production Python broker.
    bool group=args.Length>=6 && args[0]=="--slot" && args[1]=="fixture" && args[2]=="scope";
    bool classic=args.Length>0 && (new[]{"scan","probe","read","auto","run-stdin"}).Contains(args[0]);
    bool ready=args.SequenceEqual(new[]{"--slot","main","ready"});
    if(!(group || classic || ready)) return 2;
    string path=System.IO.Path.Combine(AppContext.BaseDirectory,"test-document.txt");
    Grant.mode=group?"group":"normal";
    if(System.IO.File.Exists(path)) Grant.value=System.IO.File.ReadAllText(path);
    try {
       var result=T.GetMethod("Run",BindingFlags.NonPublic|BindingFlags.Static).Invoke(null,new object[]{WinBack.Arguments(args)});
       if(Submitted && (Grant.action??"").StartsWith("set:")) System.IO.File.WriteAllText(path,Grant.action.Substring(4));
       Console.WriteLine(new System.Web.Script.Serialization.JavaScriptSerializer().Serialize(result));
       return 0;
    } catch(Exception ex) {
       Console.WriteLine(JsonSerializer.Serialize(new {ok=false,error=ex.GetBaseException().Message,maybeSubmitted=Submitted}));
       return 1;
    }
 }
 public static int Main(string[] args){
    WinBack.ConfigureOutput();
    if(args.Length>0) return Contract(args);
    if (Console.IsOutputRedirected && (Console.Out.Encoding.CodePage!=65001 || Console.Out.Encoding.GetPreamble().Length!=0))
        throw new InvalidOperationException("Redirected output requires UTF-8 without a BOM");
    var rows=Call("base",new[]{"scan"},true).GetProperty("controls").EnumerateArray().ToDictionary(x=>x.GetProperty("id").GetString());
    Check(rows.Count==4 && !last.Contains("secret")&&!last.Contains("proxy")&&!last.Contains("nested")&&!last.Contains("blocked"),"skip password, cross process and child windows");
    string k=rows["Query"].GetProperty("key").GetString(), b=rows["Search"].GetProperty("key").GetString(), t=rows["Opt"].GetProperty("key").GetString();
    ProbeTests(b,k);
    Check(rows["Query"].GetProperty("actions").ToString()=="[\"read\",\"set\"]","capabilities");
    Check(Call("readonly",new[]{"read",k},true).GetProperty("value").GetString()=="测试","read value");
    Call("normal",new[]{"set",k,"中文文本"},true,"","set:中文文本");
    Call("normal",new[]{"invoke",b},true,"","invoke");
    Call("normal",new[]{"toggle",t,"Off"},true,"","toggle");
    Call("normal",new[]{"toggle",t,"On"},false,"必须提供最新状态");
    Call("normal",new[]{"select",rows["Item"].GetProperty("key").GetString()},true,"","select");
    Call("readonly",new[]{"invoke",b},false,"读取权限");
    Call("foreground",new[]{"invoke",b},false,"切换到其他程序");
    Call("expired",new[]{"scan"},false,"未找到有效授权");
    Call("midexpiry",new[]{"invoke",b},false,"授权已变化");
    Call("stale",new[]{"invoke",b},false,"控件已变化");
    Call("duplicate",new[]{"invoke",b},false,"控件已变化");
    Call("changedgrant",new[]{"invoke",b},false,"控件已变化");
    Call("minimized",new[]{"scan"},false,"最小化");
    Call("modal",new[]{"scan"},false,"存在弹窗");
    Call("offscreen",new[]{"invoke",b},false,"不在可见区域");
    Call("normal",new[]{"set",k,"x\ny"},false,"单行非敏感文本");
    Call("user-switch",new[]{"invoke",b},true,"","invoke");
    Check(Submitted && !Grant.revoked,"unrelated foreground changes do not revoke a background target");
    Call("peer-takeover",new[]{"invoke",b},false,"前台窗口变化","invoke",true);
    Call("unknown-after",new[]{"invoke",b},false,"前台窗口变化","invoke",true);
    Call("stolen",new[]{"invoke",b},false,"前台窗口变化","invoke",true);
    Call("allowchild",new[]{"scan"},true,"","forward:scan");
    Child("child",new[]{"scan"},true);
    Child("normal",new[]{"scan"},false);
    {
      var child=Child("child",new[]{"auto","click","#Search"},true);
      if(child.TryGetProperty("ticket",out var pTicket)) {
        string cTicket=pTicket.GetString();
        Child("child",new[]{"run","click","#Search",cTicket},true,"invoke");
        Child("child",new[]{"run","click","#Search",cTicket},false,"",false);
        Child("child",new[]{"run","click","#Search",cTicket},false,"",true,2);
        Child("childnofg",new[]{"run","click","#Search",cTicket},false);
      }
      var first=Call("normal",new[]{"auto","click","#Search"},true);
      Check(first.TryGetProperty("route",out var r1)&&r1.GetString()=="uia"&&Vision.captures==0,"UIA click planned without capture");
      var second=Call("normal",new[]{"auto","set","#Query"},true);
      Check(second.TryGetProperty("route",out var r2)&&r2.GetString()=="uia"&&Vision.captures==0,"UIA set planned without capture");
      if(first.TryGetProperty("ticket",out var t1)&&second.TryGetProperty("ticket",out var t2)) {
       string click=t1.GetString(), set=t2.GetString();
       Call("normal",new[]{"run","click","#Search",click},true,"","invoke");
       Call("normal",new[]{"run","set","#Query",set,"WB-001"},true,"","set:WB-001");
       Call("changedgrant",new[]{"run","click","#Search",click},false);
       Call("stale",new[]{"run","click","#Search",click},false);
       Call("normal",new[]{"run","click","#Search",set},false);
       Call("normal",new[]{"run","set","#Query",click,"WB-001"},false);
       Call("normal",new[]{"run","click","#Search","invalidticket"},false);
       Call("duplicate",new[]{"run","click","#Search",click},false);
       Call("readonly",new[]{"run","click","#Search",click},false);
       Call("foreground",new[]{"run","set","#Query",set,"WB-001"},false);
       Call("expired",new[]{"run","click","#Search",click},false);
       Call("offscreen",new[]{"run","click","#Search",click},false);
      }
    }
    var ro=Call("readonly",new[]{"auto","click","#Search"},true);
    Check(ro.GetProperty("ticket").ValueKind==JsonValueKind.Null,"readonly cannot get execution ticket");
    var find=Call("normal",new[]{"auto","find","Search"},true);
    Check(find.GetProperty("ticket").ValueKind==JsonValueKind.Null,"find cannot get execution ticket");
    Call("normal",new[]{"vision"},false,"识别权限");
    Call("visionsecret",new[]{"vision"},false,"密码控件");
    Check(Vision.captures==0,"password guard prevents any capture");
    Call("vision",new[]{"vision"},true);
    var ocr=Call("vision",new[]{"auto","find","查找"},true);
    Check(ocr.GetProperty("route").GetString()=="ocr" && ocr.GetProperty("x").GetInt32()==58 && ocr.GetProperty("y").GetInt32()==30,"OCR find maps client center");
    Call("vision",new[]{"auto","find","查"},false,"未识别到完整");
    Call("vision",new[]{"auto","point","20,30@123"},false,"仅限显式授权");
    var words=new Vision.Word[]{new Vision.Word{text="查",x=3,y=4,w=15,h=10,line=1},new Vision.Word{text="找",x=19,y=4,w=15,h=10,line=1}};
    var match=WinBack.Matches(words," 查找 ");
    Check(match.Length==1 && match[0].Left==3 && match[0].Width==31,"adjacent OCR line");
    Check(WinBack.Matches(words.Concat(words).ToArray(),"查找").Length==2,"ambiguous OCR yields two matches");
    words[1].line=2; Check(WinBack.Matches(words,"查找").Length==0,"OCR line break blocked");
    words[1].line=1; words[1].x=140; Check(WinBack.Matches(words,"查找").Length==0,"OCR gap blocked");
    var uia=Call("visionbound",new[]{"auto","click","查找"},true);
    Check(uia.GetProperty("route").GetString()=="ocr-uia"&&uia.GetProperty("control").GetProperty("id").GetString()=="Search","OCR to anonymous UIA button");
    string ut=uia.GetProperty("ticket").GetString();
    Call("visionbound",new[]{"run","click","查找",ut},true,"","invoke");
    Call("visionboundoverlap",new[]{"auto","click","查找"},false,"不一致");
    Call("visionboundconflict",new[]{"auto","click","查找"},false,"不一致");
    Call("visiontwice",new[]{"auto","click","查找"},false,"不唯一");
    Call("vision",new[]{"auto","click","查找"},false,"主桌面");
    var cp=Child("childvisionclick",new[]{"auto","click","查找"},true);
    Check(cp.GetProperty("route").GetString()=="child-ocr","OCR child plan");
    string ct=cp.GetProperty("ticket").GetString();
    Child("childvisionclick",new[]{"run","click","查找",ct},true,"point:58,30");
    var childStolen=Child("childvisionclickstolen",new[]{"run","click","查找",ct},false,"point:58,30");
    Check(childStolen.GetProperty("maybeSubmitted").GetBoolean() && Grant.revoked,"child click losing focus is not retried");
    Child("childvision",new[]{"run","click","查找",ct},false);
    Child("childvisionclick",new[]{"run","click","查找",ct},false,"",false);
    Child("childvisionclickchanged",new[]{"run","click","查找",ct},false);
    Child("childvisionclickbound",new[]{"run","click","查找",ct},false);
    Child("childvisionclick",new[]{"run","click","查找",ut},false);
    Child("childvisionclicktwice",new[]{"auto","click","查找"},false);
    var prev=Child("childvisionclick",new[]{"preview"},true);
    string frame=prev.GetProperty("frame").GetString();
    string label="15,20@"+frame;
    var img=Child("childvisionclick",new[]{"auto","point",label},true);
    Check(img.GetProperty("route").GetString()=="child-image","image child plan");
    string it=img.GetProperty("ticket").GetString();
    Child("childvisionclick",new[]{"run","point",label,it},true,"point:15,20");
    Child("childvisionclick",new[]{"run","point","16,20@"+frame,it},false);
    Child("childvisionclick",new[]{"run","point",label,it},false,"",true,3);
    Child("childvisionclick",new[]{"auto","point","300,20@"+frame},false);
    Child("childvisionclick",new[]{"auto","point","20,350@"+frame},false);
    Child("childvisionclick",new[]{"auto","point","20,30@bad"},false);
    Child("childvision",new[]{"auto","point",label},false);
    Child("childvisionclickchanged",new[]{"run","point",label,it},false);
    Child("childvisionclicklate",new[]{"run","point",label,it},false);
    Check(Vision.captures==2, "frame changed after second input check");
    ScopeTests();
    WeixinTests();
    Console.WriteLine("Total: {0}, failures: {1}",n,failed);return failed;
 }
}
public class Grant {
 public static string mode,action;
 public static string value="测试";
 public static bool revoked; public static int ct; public static int reads,valueReads; public static volatile bool borrowed;
 public static bool SelectSlot(string name)=>true;
 public static bool Multiline(int handle)=>mode.StartsWith("group");
 public bool FollowWindows=mode.StartsWith("group"), FollowDialogs=mode.StartsWith("group") && mode!="group-nongrant",FollowTitle=mode.StartsWith("group");
 public Grant[] Related(bool owned) {
    if(owned && mode=="wx-dialog") return new[]{new Grant{Hwnd=777}};
    if (!owned) {
       if(mode=="group-title") Title="Updated";
       return FollowWindows ? new[]{this,new Grant{Hwnd=888,Title="Other",Id=Id}} : new[]{this};
    }
    if(Hwnd!=999 || !FollowWindows || IsWindowEnabled(new IntPtr(Hwnd)) && mode!="group-nonmodal") return new Grant[0];
    var modal=new Grant{Hwnd=777,Title="Dialog",Id=Id};
    if(mode=="group-foreign") modal.Pid=42;
    if(mode=="group-cycle") return new[]{this};
    return mode=="group-ambiguous" ? new[]{modal,modal} : new[]{modal};
 }
 public Guid Id = mode=="changedgrant"?Guid.NewGuid():Guid.Empty;

 public string App="mock",Title="demo"; public int Pid=1; public long Hwnd=999;
 public bool CanAct=mode!="readonly";
 public bool CanSee=mode.Contains("vision");
 public bool CanClick=>mode.Contains("visionclick");
 public bool AllowChild=mode.Contains("child");
 public string ClassName="DemoClass"; public long Started=1,UntilTicks=DateTime.UtcNow.AddMinutes(30).Ticks;
 public bool ValidWindow()=>true;
 public static Grant Inspect(out string reason) {
    reason=mode=="expired"?"expired":"authorized";
    return Current();
 }
 public static Grant Current() {
   ct++;
   if(mode=="expired"||mode=="midexpiry"&&ct>4)return null;
   var current=new Grant();current.Id=mode=="changedgrant"?new Guid("00112233-0000-0000-0000-000000000000"):new Guid("91112233-0000-0000-0000-000000000000");
   if(mode.EndsWith("login")) {current.App="WeChat";current.ClassName="WeChatLoginWndForPC";}
   if(mode.StartsWith("wx-")) {
       current.App="Weixin";
       current.ClassName=mode=="wx-wrongclass"?"QtOther":"Qt51514QWindowIcon";
       current.CanAct=mode!="wx-readonly";
   }
   return current;
 }
 public static bool IsIconic(IntPtr h)=>mode=="minimized";
 public static bool IsWindowEnabled(IntPtr h)=>mode!="modal" && (h.ToInt64()!=999 ||
    !new[]{"group-popup","group-popup-other","group-foreign","group-ambiguous","group-cycle","group-nongrant"}.Contains(mode));
 public static IntPtr GetForegroundWindow() {
    if(mode=="wx-front" || (mode=="wx-takeover" && Runner.Submitted)) return new IntPtr(999);
    if (mode=="noactive") return IntPtr.Zero;
    if (mode=="unknown-after" && Runner.Submitted) return IntPtr.Zero;
    if ((mode=="user-switch" || mode=="peer-takeover") && Runner.Submitted) return new IntPtr(654);
    if (mode=="latefocus" && ct>=6 || mode=="stolen" && Runner.Submitted || borrowed) return new IntPtr(999);
    if (mode=="foreground" || mode=="visionforeground" || mode.StartsWith("child") && mode!="childnofg" &&
        !(mode=="childvisionclickstolen" && Runner.Submitted)) return new IntPtr(999);
    return new IntPtr(321);
 }
 public static int Owner(IntPtr h)=>h.ToInt64()==654?(mode=="peer-takeover"?1:4):
    mode=="noowner"?0:h.ToInt64()==999 || mode=="sameprocess"?1:3;
 public static void Revoke(Guid g){revoked=true;}
}
namespace System.Web.Script.Serialization {
 public class ScriptIgnore:Attribute {}
 public class JavaScriptSerializer {
  public int MaxJsonLength;
  public T Deserialize<T>(string s)=>JsonSerializer.Deserialize<T>(s);
  public object DeserializeObject(string s)=>JsonSerializer.Deserialize<Dictionary<string,JsonElement>>(s).ToDictionary(x=>x.Key,x=>x.Value.ValueKind==JsonValueKind.True?(object)true:x.Value.ValueKind==JsonValueKind.False?(object)false:(object)x.Value.ToString());
  public string Serialize(object o){
   var r=new DefaultJsonTypeInfoResolver();
   r.Modifiers.Add(info=>{
     if(info.Kind==JsonTypeInfoKind.Object)foreach(var p in info.Properties.Where(x=>x.Name=="element").ToArray())info.Properties.Remove(p);
   });
   return JsonSerializer.Serialize(o,new JsonSerializerOptions{IncludeFields=true,TypeInfoResolver=r});
  }
 }
}
namespace System.Windows.Automation {
 public class ControlType {
    public string ProgrammaticName;
    public ControlType(string t){ProgrammaticName="ControlType."+t;}
    public static ControlType Window=new ControlType("Window");
 }
 public class AutomationPattern {}
 public class SelectionItemPattern {public SelectionItemPattern Current=>this; public bool IsSelected=false;public static AutomationPattern Pattern=new AutomationPattern(); public void Select(){Grant.action="select";}}
 public class TogglePattern {public TogglePattern Current=>this;public string ToggleState="Off";public static AutomationPattern Pattern=new AutomationPattern();public void Toggle(){Grant.action="toggle";}}
 public class InvokePattern {public static AutomationPattern Pattern=new AutomationPattern(); public void Invoke(){
     Grant.action+="invoke";
     if(Grant.mode=="borrowed") {
         Grant.borrowed=true;
         try { System.Threading.Thread.Sleep(300); } finally { Grant.borrowed=false; }
     }
 }}
 public class TextPattern { public static AutomationPattern Pattern=new AutomationPattern(); public TextPattern DocumentRange=>this; public string GetText(int n)=>"Read Only"; }
 public class ValuePattern {
   public ValuePattern Current=>this;
   public string Value {get {
     Grant.reads++;
     Grant.valueReads++;
     return Grant.mode=="group-drift" || (Grant.mode=="group-latedrift" && Grant.valueReads>1) ? "外部修改" : Grant.value;
   }}
   public bool IsReadOnly=false;
   public static AutomationPattern Pattern=new AutomationPattern();
   public void SetValue(string s){Grant.action="set:"+s;}
 }
 public class AutomationElement {
   public AutomationElement Current=>this;
   public int NativeWindowHandle=19;
   public string ClassName="",FrameworkId="";
   public static object IsPasswordProperty=new object();
   public AutomationElement FindFirst(TreeScope t,PropertyCondition c)=>Grant.mode=="visionsecret"?this:null;
   public System.Drawing.Rectangle? Bounds;
   public System.Drawing.Rectangle BoundingRectangle=>Bounds ?? (Grant.mode.Contains("bound") && (AutomationId=="Search" || Grant.mode.Contains("overlap")) ? new System.Drawing.Rectangle(150,77,30,20) : new System.Drawing.Rectangle(10,15,200,18));
   public ControlType ControlType;
   private string name,id;
   public string Name {get {Grant.reads++; return name;} set {name=value;}}
   public string AutomationId {get {Grant.reads++; return id;} set {id=value;}} public int ProcessId=1; public bool IsPassword=false,IsEnabled=true,IsOffscreen;
   public AutomationElement First,Next;
   public int[] GetRuntimeId()=>new int[]{0,1};
   public AutomationElement(string t,string id){Name=id; AutomationId=id;ControlType=t=="Window"?ControlType.Window:new ControlType(t);}
   public bool TryGetCurrentPattern(AutomationPattern p,out object o){o=p==ValuePattern.Pattern?new ValuePattern():p==InvokePattern.Pattern?new InvokePattern():p==SelectionItemPattern.Pattern?new SelectionItemPattern():new TogglePattern();return true;}
   public static AutomationElement FromHandle(IntPtr h){
    if(Grant.mode.StartsWith("wx-")) return Runner.WeixinTree();
    var search=new AutomationElement("Button","Search"){Name=Grant.mode=="stale"?"changed":Grant.mode.Contains("bound") && !Grant.mode.Contains("conflict")?"":"Search",IsOffscreen=Grant.mode=="offscreen",IsEnabled=Grant.mode!="disabled"};
    var top=new AutomationElement("Window","top");
    var list=new []{new AutomationElement("Edit","Query"),search,new AutomationElement("CheckBox","Opt"),new AutomationElement("ListItem","Item"),new AutomationElement("Edit","secret"){IsPassword=true},new AutomationElement("Button","proxy"){ProcessId=2},new AutomationElement("Window","nested"){First=new AutomationElement("Button","blocked")}};
    if(Grant.mode!="base" && Grant.mode!="visionsecret")list=list.Take(4).ToArray();
    if(Grant.mode=="group-popup-other") list[0].Name="Different prompt";
    top.First=list[0];for(int i=0;i<list.Length-1;i++)list[i].Next=list[i+1];
    if(Grant.mode=="incomplete") {
       AutomationElement n=list.Last();
       for(int i=0;i<260;i++)n=n.Next=new AutomationElement("Text","desc");
    }
    if(Grant.mode=="duplicate")list.Last().Next=new AutomationElement("Button","Search");
    return top;
   }
 }
 public class TreeWalker {
   public static TreeWalker ControlViewWalker=new TreeWalker(); public AutomationElement GetFirstChild(AutomationElement n)=>n.First;
   public AutomationElement GetNextSibling(AutomationElement n)=>n.Next;
 }
}
