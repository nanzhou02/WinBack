// Lab diagnostic only, never compiled into the production adapter.
using System;
using System.Runtime.InteropServices;
using Accessibility;
using System.Threading;

internal class QtProbe {
    [DllImport("oleacc.dll")]
    static extern int AccessibleObjectFromWindow(IntPtr hwnd,uint id,ref Guid iid,
        [MarshalAs(UnmanagedType.Interface)] out IAccessible result);
    [DllImport("oleacc.dll")]
    static extern int AccessibleChildren(IAccessible parent,int first,int count,
        [Out,MarshalAs(UnmanagedType.LPArray,ArraySubType=UnmanagedType.Struct,SizeParamIndex=2)]
        object[] result,out int got);
    int visited, hits;
    IAccessible selected;
    int childId;
    string state="start";
    void Walk(IAccessible item,int child,int depth) {
        if(++visited>120 || depth>12) throw new InvalidOperationException();
        if(Convert.ToInt32(item.get_accRole(child))==43 && item.get_accName(child)=="Network proxy settings") {
            selected=item;
            childId=child;
            hits++;
        }
        if(child!=0) return;
        int count=item.accChildCount;
        if(count>111) throw new InvalidOperationException();
        if(count==0) return;
        int got;
        var children=new object[count];
        if(AccessibleChildren(item,0,count,children,out got)!=0 || got!=count) throw new InvalidOperationException();
        foreach(var obj in children) {
            if(obj is int) Walk(item,(int)obj,depth+1);
            else Walk((IAccessible)obj,0,depth+1);
        }
    }
    public string Run(Grant target) {
        Thread worker=new Thread(delegate() {
            try {
                if(!target.ValidWindow() || target.App!="Weixin") return;
                Guid iid=typeof(IAccessible).GUID;
                IAccessible root;
                int hr=AccessibleObjectFromWindow(new IntPtr(target.Hwnd),0xfffffffc,ref iid,out root);
                if(hr!=0 || root==null) {state="object-failed";return;}
                state="walk";
                Walk(root,0,0);
                state="matches";
                if(hits!=1 || !target.ValidWindow() || Grant.Owner(Grant.GetForegroundWindow())==target.Pid ||
                    selected.get_accName(childId)!="Network proxy settings") return;
                state="default";
                selected.accDoDefaultAction(childId);
                state="returned";
            } catch(Exception ex) {state+="-"+ex.GetType().Name;}
        });
        worker.IsBackground=true;
        worker.SetApartmentState(ApartmentState.STA);
        worker.Start();
        for(int i=0;i<150 && !worker.Join(5);i++) Foreground.Pump(10);
        Foreground.Pump(1100);
        return state+"-"+visited+"-"+hits;
    }
}
