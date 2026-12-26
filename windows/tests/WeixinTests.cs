// Linux contract test. Both UIA and the receiving window are doubles.
// The genuine desktop test is tests/windows_lab/exercise.py.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Windows.Automation;

public static partial class Runner {
    [DllImport("user32.dll")] static extern void WeixinScenario(int scenario);
    [DllImport("user32.dll")] static extern int WeixinMessages();

    const string Settings="Network proxy settings";
    static void SetWeixin(string mode) {
        var modes=new[]{"wx-ok","wx-map","wx-clipped","wx-overlay","wx-held","wx-down","wx-up","wx-back",
            "wx-unavailable","wx-capture","wx-menu"};
        WeixinScenario(Array.IndexOf(modes,mode));
    }

    public static AutomationElement WeixinTree() {
        string m=Grant.mode;
        bool zh=m=="wx-zh";
        bool proxy=(m=="wx-back") ^ (WeixinMessages()==2 && m!="wx-silent");
        AutomationElement Qt(string name,string cls,int x,int y,int w,int h,string role="Button") {
            return new AutomationElement(role,name){NativeWindowHandle=0,ClassName="mmui::"+cls,
                FrameworkId="Qt",Bounds=new Rectangle(x+100,y+53,w,h)};
        }
        string label=zh ? "网络代理设置" : Settings;
        var root=new AutomationElement("Window","Weixin");
        var buttons=new List<AutomationElement>{Qt(zh?"关闭":"Close","XButton",236,1,44,40)};
        if(proxy) {
            buttons.Add(Qt(label,"XTextView",51,73,178,23,"Text"));
            buttons.Add(Qt(zh?"使用代理":"Use proxy","XSwitchButton",228,134,28,16,"CheckBox"));
            buttons.Add(Qt(zh?"保存":"Save","XOutlineButton",84,326,112,30));
            buttons.Add(Qt(zh?"返回":"Back","XButton",8,7,28,28));
        } else {
            var b=Qt(label,"XButton",m=="wx-shift"?185:192,1,44,40);
            b.First=Qt("icon","XImage",206,13,16,16);
            if(m=="wx-nonnative") b.NativeWindowHandle=999;
            if(m=="wx-fake") b.FrameworkId="Win32";
            if(m=="wx-disabled") b.IsEnabled=false;
            if(m=="wx-offscreen") b.IsOffscreen=true;
            if(m=="wx-foreign") b.ProcessId=42;
            if(m=="wx-empty") b.Bounds=Rectangle.Empty;
            buttons.Add(b);
            buttons.Add(Qt(zh?"仅传输文件":"Transfer files only","XButton",77,334,125,24));
            if(m!="wx-incomplete") buttons.Add(Qt("QR Code","XImageView",72,85,136,136));
            if(m=="wx-duplicate") buttons.Add(Qt(label,"XButton",192,1,44,40));
            if(m=="wx-overlap") buttons.Add(Qt("cover","XImage",206,13,16,16));
            if(m=="wx-password") buttons.Last().IsPassword=true;
        }
        root.First=buttons[0];
        for(int i=1;i<buttons.Count;i++) buttons[i-1].Next=buttons[i];
        return root;
    }

    static void WeixinTests() {
        Call("wx-ok",new[]{"probe"},true);
        Check(Grant.reads==0 && WeixinMessages()==0,"aggregate Weixin probe reads no labels");
        var controls=Call("wx-ok",new[]{"scan"},true).GetProperty("controls").EnumerateArray();
        var chosen=controls.Single(c=>c.GetProperty("actions").GetArrayLength()>0);
        Check(chosen.GetProperty("name").GetString()==Settings,"only the navigation button is actionable");
        Call("wx-ok",new[]{"invoke",chosen.GetProperty("key").GetString()},false,"auto click");
        var click=new[]{"auto","click",Settings};
        var plan=Call("wx-ok",click,true);
        Check(plan.GetProperty("provider").GetString()=="Weixin.WM_LBUTTONDOWN+WM_LBUTTONUP" &&
            plan.GetProperty("route").GetString()=="weixin-button" && WeixinMessages()==0 &&
            !Submitted && Vision.captures==0,"plan through UIA with no messages or screenshot");
        var run=new[]{"run","click",Settings,plan.GetProperty("ticket").GetString()};
        foreach(var mode in new[]{"map","clipped","overlay","wrongclass","version","nodpi","dialog","incomplete",
            "foreign","password","nonnative","fake","disabled","offscreen","empty","duplicate","overlap","front"}) {
            Call("wx-"+mode,click,false);
            Check(!Submitted && WeixinMessages()==0,"no click on "+mode);
        }
        foreach(var mode in new[]{"shift","held","readonly","front","dialog","overlap","version",
            "unavailable","capture","menu"}) {
            Call("wx-"+mode,run,false);
            Check(!Submitted && WeixinMessages()==0,"stale Weixin request rejected before dispatch: "+mode);
        }
        Call("wx-vision",new[]{"auto","click","Transfer files only"},false);
        Check(Vision.captures==0 && WeixinMessages()==0,"no OCR fallback for external handoff");
        Call("wx-ok",new[]{"auto","click","Close"},false);
        Call("wx-back",new[]{"auto","click","Save"},false);
        Call("wx-back",new[]{"auto","toggle","Use proxy"},false);
        foreach(var mode in new[]{"down","up","silent","takeover"}) {
            Call("wx-"+mode,run,false,"","",true);
            Check(Submitted && WeixinMessages()==2,"uncertain action revokes without repeating: "+mode);
        }
        foreach(var mode in new[]{"wx-ok","wx-back","wx-zh"}) {
            string target=mode=="wx-zh" ? "网络代理设置" : mode=="wx-ok" ? Settings : "Back";
            var request=Call(mode,new[]{"auto","click",target},true);
            var outcome=Call(mode,new[]{"run","click",target,request.GetProperty("ticket").GetString()},true);
            Check(outcome.GetProperty("verified").GetBoolean() && WeixinMessages()==2 &&
                outcome.GetProperty("page").GetString()==(mode=="wx-back"?"login":"proxy"),
                "only a new verified Weixin page succeeds");
        }
    }
}
