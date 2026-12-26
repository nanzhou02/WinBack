using System;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32.SafeHandles;

// One local Windows user, one console CLI, one explicitly authorized child panel.
// The peer cannot select a process, launch an application, or send a script.
internal static class Bridge
{
    [DllImport("kernel32.dll")] static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe,out int pid);
    [DllImport("kernel32.dll")] static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe,out int pid);
    static string PipeName(int id) { return "WinBack2-"+SessionGuard.User.Value+"-"+id; }
    static readonly object gate=new object();
    static NamedPipeServerStream pending;
    static Guid serving;
    const int MaxBody=23500000;
    static void Verify(bool yes,string detail) { if(!yes) throw new InvalidOperationException(detail); }
    static void Write(Stream s,string value) {
        byte[] data=Encoding.UTF8.GetBytes(value);
        Verify(data.Length<=MaxBody,"输出太长。");
        byte[] header=BitConverter.GetBytes(data.Length);
        s.Write(header,0,4); s.Write(data,0,data.Length); s.Flush();
    }
    static string Read(Stream s,int limit) {
        using (var r=new BinaryReader(s,Encoding.UTF8,true)) {
            int n=r.ReadInt32();
            Verify(n>0 && n<=limit,"子会话数据大小无效。");
            byte[] body=r.ReadBytes(n);
            if(body.Length!=n) throw new EndOfStreamException();
            return Encoding.UTF8.GetString(body);
        }
    }
    internal sealed class Request {
        public string[] args { get; set; }
        public string program { get; set; }
        public Guid main { get; set; }
        public bool act { get; set; }
        public bool see { get; set; }
        public bool dialogs { get; set; }
        public bool titles { get; set; }
        public bool windows { get; set; }
        public Request() {}
    }
    static bool Allowed(string[] args) {
        if(args!=null && args.Length>=4 && args.Length<=8 && args[0]=="scope") {
            for(int i=0;i<args.Length;i++)
                if(args[i]==null || args[i].Length>(i==7 && args[3]=="run" && args[4]=="set" ? 10000 : 1024))
                    return false;
            switch(args[3]) {
                case "windows": case "scan": case "read": case "image": case "auto": case "run":return true;
                default:return false;
            }
        }
        if (args==null || args.Length<1 || args.Length>5) return false;
        foreach(string s in args) if(s==null || s.Length>1024) return false;
        switch(args[0]) {
            case "probe": case "scan": case "test-layers": case "auto": case "run": case "vision": case "preview": case "read": return true;
            default: return false;
        }
    }
    public static string Forward(Grant parent,string[] args) {
        Verify(Allowed(args),"绑定子会话后请使用 probe、scan、auto、run、read、vision 或 preview。");
        int child=SessionGuard.ChildId();
        Verify(child>0,"没有活动子会话。请从主面板打开并连接子会话，两边分别授权。");
        using (var pipe=new NamedPipeClientStream(".",PipeName(child),PipeDirection.InOut,
                   PipeOptions.None,TokenImpersonationLevel.Identification)) {
            try { pipe.Connect(2500); }
            catch (TimeoutException) { throw new InvalidOperationException("未连接子面板，请在子会话内打开同一目录的 bin\\Panel.exe 并授权转发。"); }
            int peer;
            Verify(GetNamedPipeServerProcessId(pipe.SafePipeHandle,out peer) &&
                SessionGuard.SameExecutable(peer,child,"Panel.exe"),"子面板身份不匹配，已停止。");
            var req=new Request { args=args,program=SessionGuard.ProgramPath(parent.Pid),
                main=parent.Id,act=parent.CanAct,see=parent.CanSee,
                windows=parent.FollowWindows,dialogs=parent.FollowDialogs,titles=parent.FollowTitle };
            Write(pipe,new JavaScriptSerializer().Serialize(req));
            while (true) {
                string msg=Read(pipe,MaxBody);
                if (msg.StartsWith("RESULT ",StringComparison.Ordinal)) return msg.Substring(7);
                Verify(msg=="CHECK" || msg=="BEFORE_ACTION","子会话应答无效。");
                Grant cur=Grant.Current();
                Verify(cur!=null && cur.Id==parent.Id && cur.AllowChild && cur.CanAct==req.act &&
                    cur.CanSee==req.see && SessionGuard.ChildId()==child &&
                    SessionGuard.SameExecutable(peer,child,"Panel.exe"),"主窗口授权或子会话已变化。");
                if (msg=="BEFORE_ACTION") {
                    Verify(cur.CanAct,"主窗口未授予操作权限。");
                    WinBack.MarkSubmitted();
                }
                Write(pipe,"OK");
            }
        }
    }
    static bool Valid(Guid id) {
        var a=Grant.Current();
        return a!=null && a.AllowChild && a.Id==id && SessionGuard.IsChild();
    }
    public static void Serve(Guid id) {
        lock (gate) {
            serving=id;
            if(pending!=null) try {pending.Dispose();} catch {}
            pending=null;
        }
        Thread t=new Thread(delegate() { Loop(id); });
        t.IsBackground=true; t.SetApartmentState(ApartmentState.MTA); t.Start();
    }
    static readonly object executeLock=new object();
    static void Loop(Guid id) {
        while (Valid(id)) {
            try {
                var security=new PipeSecurity();
                security.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.NetworkSid,null),
                          PipeAccessRights.FullControl,AccessControlType.Deny));
                security.AddAccessRule(new PipeAccessRule(SessionGuard.User,PipeAccessRights.FullControl,AccessControlType.Allow));
                using (var pipe=new NamedPipeServerStream(PipeName(SessionGuard.Here),PipeDirection.InOut,1,
                           PipeTransmissionMode.Byte,PipeOptions.Asynchronous,32768,32768,security)) {
                    lock (gate) { if(serving!=id) return; pending=pipe; }
                    var conn=pipe.BeginWaitForConnection(null,null);
                    using (WaitHandle wh=conn.AsyncWaitHandle) {
                        while(!wh.WaitOne(500)) if(!Valid(id)) return;
                        pipe.EndWaitForConnection(conn);
                    }
                    using(var timeout=new Timer(delegate(object state) {
                        try { pipe.Dispose(); } catch {}
                    },null,27000,Timeout.Infinite)) {
                        int client;
                        if (!Valid(id) || !GetNamedPipeClientProcessId(pipe.SafePipeHandle,out client) ||
                            !SessionGuard.SameExecutable(client,SessionGuard.ConsoleId,"WinBack.exe")) continue;
                        lock (executeLock) {
                            var codec=new JavaScriptSerializer();
                            try {
                                var req=codec.Deserialize<Request>(Read(pipe,81920));
                                var target=Grant.Current();
                                Verify(Valid(id) && target!=null && target.Id==id && req!=null && Allowed(req.args) &&
                                    req.main!=Guid.Empty && String.Equals(req.program,SessionGuard.ProgramPath(target.Pid),
                                    StringComparison.OrdinalIgnoreCase),"请在两个面板分别选中同一安装路径的软件，或核对命令。");
                                Action<bool> verify=delegate(bool write) {
                                    Verify(Valid(id) && SessionGuard.SameExecutable(client,SessionGuard.ConsoleId,"WinBack.exe"),
                                        "父子会话验证失败。");
                                    Write(pipe,write?"BEFORE_ACTION":"CHECK");
                                    Verify(Read(pipe,16)=="OK","主面板未确认。");
                                };
                                verify(false);
                                string reply=WinBack.ChildRequest(req,target,verify);
                                if (Valid(id)) verify(false);
                                Write(pipe,"RESULT "+reply);
                            } catch(InvalidOperationException ex) {
                                Write(pipe,"RESULT "+codec.Serialize(new {ok=false,error=ex.Message}));
                            }
                        }
                    }
                }
            } catch (Exception) { Thread.Sleep(250); }
            finally {lock(gate) { if (serving==id) pending=null; }}
        }
    }
}
