// Test the production Grant.ValidWindow and Related with a small fake User32.
// The named shared-memory and session APIs are Windows-only and not used here.
using System;
using System.Diagnostics;
using System.Linq;
using System.Runtime.InteropServices;

internal static class SessionGuard {
    public static void PanelStarted() {throw new NotSupportedException();}
    public static void PanelEnded() {throw new NotSupportedException();}
    public static bool IsChild() {throw new NotSupportedException();}
}

internal static class Bridge {
    public static void Serve(Guid id) {throw new NotSupportedException();}
}

internal static class WindowApi {
    [DllImport("user32.dll")] static extern void SetScenario(int mode);
    [DllImport("user32.dll")] static extern int Replaced();
    static int checks;
    static void Expect(bool ok, string name) {
        if(!ok) throw new Exception("Window API fixture: " + name);
        checks++;
    }
    static void Blocked(Grant grant, bool owned, int mode) {
        SetScenario(mode);
        try {grant.Related(owned);}
        catch(InvalidOperationException) {checks++; return;}
        throw new Exception("Window API should stop in scenario " + mode);
    }
    public static void Main() {
        var p=Process.GetCurrentProcess();
        var anchor=new Grant {Hwnd=11,Pid=p.Id,Started=p.StartTime.ToUniversalTime().Ticks,
            ClassName="Editor",Title="Document",App=p.ProcessName,Id=Guid.NewGuid()};
        SetScenario(0);
        Expect(Grant.SelectSlot("notes-1"),"valid name");
        Expect(!Grant.SelectSlot("notes\n") && !Grant.SelectSlot("X") &&
            !Grant.SelectSlot("../docs") && !Grant.SelectSlot("a"+new string('1',40)),"invalid names");
        Expect(Grant.Multiline(33) && !Grant.Multiline(11),"edit style");
        Expect(NativeEdit.Supported(anchor,33) && !NativeEdit.Supported(anchor,22),"exact Edit child");
        int validations=0;
        var send=NativeEdit.Bind(anchor,33,"old","NEW",delegate { validations++; });
        Expect(Replaced()==0,"preparation does not edit");
        send();
        Expect(Replaced()==1 && validations==2,"undoable edit rechecks after selection");
        for(int scenario=10;scenario<=25;scenario++) {
            SetScenario(scenario);
            int checksBeforeWrite=0;
            bool blocked=false;
            try {
                NativeEdit.Bind(anchor,33,"old","NEW",delegate {
                    if(scenario==21 || (scenario==25 && ++checksBeforeWrite==2))
                        throw new InvalidOperationException("revoked");
                })();
            } catch(InvalidOperationException) {blocked=true;}
            Expect(blocked && Replaced()==0,"unsafe edit "+scenario);
        }
        SetScenario(0);
        Expect(anchor.ValidWindow(),"original identity");
        Expect(anchor.Related(false).Single().Hwnd==11,"no implicit multi-window permission");
        Expect(anchor.Related(true).Length==0,"no popup");
        anchor.FollowWindows=true;
        var pair=anchor.Related(false);
        Expect(pair.Length==2 && pair[0].Hwnd==11 && pair[1].Hwnd==22 &&
            pair[1].Id==anchor.Id,"anchor first, same class and process only");
        SetScenario(1);
        Expect(!anchor.ValidWindow(),"strict title");
        Blocked(anchor,false,1);
        anchor.FollowTitle=true;
        Expect(anchor.ValidWindow() && anchor.Related(false)[0].Title=="Renamed","title opt-in");
        SetScenario(2);
        var dialog=anchor.Related(true).Single();
        Expect(dialog.Hwnd==44 && dialog.ClassName=="#32770" &&
            dialog.Title=="Notice" && dialog.Id==anchor.Id,"direct owned window");
        Expect(anchor.Related(false).Length==2,"popup not a sibling");
        Blocked(anchor,true,3);    // Cross-process owned window.
        Blocked(anchor,false,4);   // Direct selection of a popup as the root.
        SetScenario(5);
        Expect(!anchor.ValidWindow(),"class drift despite title permission");
        Blocked(anchor,false,6);   // An ambiguous, untitled sibling.
        Blocked(anchor,true,7);    // A menu is not an approved modal.
        SetScenario(8);
        Expect(!anchor.ValidWindow(),"hidden root");
        Blocked(anchor,false,9);   // Native enumeration failure.
        SetScenario(30);
        Expect(anchor.Related(true).Length==0,"disabled transparent no-activate shadow");
        for(int mode=31;mode<=37;mode++) {
            SetScenario(mode);
            Expect(anchor.Related(true).Single().Hwnd==44,"non-shadow popup remains visible "+mode);
        }
        Blocked(anchor,true,38);   // Foreign-process decorations are never accepted.
        SetScenario(0);
        anchor.Started++;
        Expect(!anchor.ValidWindow(),"recycled process ID");
        Console.WriteLine("Window API: {0}, failures: 0",checks);
    }
}
