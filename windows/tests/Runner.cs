using System;
using System.Reflection;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Serialization.Metadata;
using System.Windows.Automation;
public static class Runner {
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
     Grant.mode=mode;Grant.revoked=false;Grant.ct=0;Grant.action="";Vision.captures=0;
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
 public static int Main(){
    var rows=Call("base",new[]{"scan"},true).GetProperty("controls").EnumerateArray().ToDictionary(x=>x.GetProperty("id").GetString());
    Check(rows.Count==4 && !last.Contains("secret")&&!last.Contains("proxy")&&!last.Contains("nested")&&!last.Contains("blocked"),"skip password, cross process and child windows");
    string k=rows["Query"].GetProperty("key").GetString(), b=rows["Search"].GetProperty("key").GetString(), t=rows["Opt"].GetProperty("key").GetString();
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
    Console.WriteLine("Total: {0}, failures: {1}",n,failed);return failed;
 }
}
public class Grant {
 public static string mode,action;
 public static bool revoked; public static int ct;
 public Guid Id = mode=="changedgrant"?Guid.NewGuid():Guid.Empty;

 public string App="mock",Title="demo"; public int Pid=1; public long Hwnd=999;
 public bool CanAct=mode!="readonly";
 public bool CanSee=mode.Contains("vision");
 public bool CanClick=>mode.Contains("visionclick");
 public bool AllowChild=mode.Contains("child");
 public string ClassName="DemoClass"; public long Started=1,UntilTicks=DateTime.UtcNow.AddMinutes(30).Ticks;
 public bool ValidWindow()=>true;
 public static Grant Current() {
   ct++;
   if(mode=="expired"||mode=="midexpiry"&&ct>4)return null;
   var current=new Grant();current.Id=mode=="changedgrant"?new Guid("00112233-0000-0000-0000-000000000000"):new Guid("91112233-0000-0000-0000-000000000000");
   return current;
 }
 public static bool IsIconic(IntPtr h)=>mode=="minimized";
 public static bool IsWindowEnabled(IntPtr h)=>mode!="modal";
 public static IntPtr GetForegroundWindow()=>new IntPtr(mode=="childnofg"||mode=="stolen"&&Runner.Submitted?321:999);
 public static int Owner(IntPtr h)=>mode=="foreground"?1:3;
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
 public class InvokePattern {public static AutomationPattern Pattern=new AutomationPattern(); public void Invoke(){Grant.action="invoke";}}
 public class ValuePattern {public ValuePattern Current=>this; public string Value="测试"; public bool IsReadOnly=false;public static AutomationPattern Pattern=new AutomationPattern();public void SetValue(string s){Grant.action="set:"+s;}}
 public class AutomationElement {
   public AutomationElement Current=>this;
   public static object IsPasswordProperty=new object();
   public AutomationElement FindFirst(TreeScope t,PropertyCondition c)=>Grant.mode=="visionsecret"?this:null;
   public System.Drawing.Rectangle BoundingRectangle=>Grant.mode.Contains("bound") && (AutomationId=="Search" || Grant.mode.Contains("overlap")) ? new System.Drawing.Rectangle(150,77,30,20) : new System.Drawing.Rectangle(10,15,200,18);
   public ControlType ControlType;public string Name,AutomationId; public int ProcessId=1; public bool IsPassword=false,IsEnabled=true,IsOffscreen;
   public AutomationElement First,Next;
   public int[] GetRuntimeId()=>new int[]{0,1};
   public AutomationElement(string t,string id){Name=AutomationId=id;ControlType=t=="Window"?ControlType.Window:new ControlType(t);}
   public bool TryGetCurrentPattern(AutomationPattern p,out object o){o=p==ValuePattern.Pattern?new ValuePattern():p==InvokePattern.Pattern?new InvokePattern():p==SelectionItemPattern.Pattern?new SelectionItemPattern():new TogglePattern();return true;}
   public static AutomationElement FromHandle(IntPtr h){
    var search=new AutomationElement("Button","Search"){Name=Grant.mode=="stale"?"changed":Grant.mode.Contains("bound") && !Grant.mode.Contains("conflict")?"":"Search",IsOffscreen=Grant.mode=="offscreen",IsEnabled=Grant.mode!="disabled"};
    var top=new AutomationElement("Window","top");
    var list=new []{new AutomationElement("Edit","Query"),search,new AutomationElement("CheckBox","Opt"),new AutomationElement("ListItem","Item"),new AutomationElement("Edit","secret"){IsPassword=true},new AutomationElement("Button","proxy"){ProcessId=2},new AutomationElement("Window","nested"){First=new AutomationElement("Button","blocked")}};
    if(Grant.mode!="base" && Grant.mode!="visionsecret")list=list.Take(4).ToArray();
    top.First=list[0];for(int i=0;i<list.Length-1;i++)list[i].Next=list[i+1];
    if(Grant.mode=="duplicate")list.Last().Next=new AutomationElement("Button","Search");
    return top;
   }
 }
 public class TreeWalker {
   public static TreeWalker ControlViewWalker=new TreeWalker(); public AutomationElement GetFirstChild(AutomationElement n)=>n.First;
   public AutomationElement GetNextSibling(AutomationElement n)=>n.Next;
 }
}
