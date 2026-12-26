using System;
using System.IO;
using System.Linq;
using System.Drawing;
class Test {
 static Vision.Word[] words;
 static int count=0, errors=0;
 static void Match(string label,int expected,int x=-1,int y=-1) {
   var match=WinBack.Matches(words,label);
   bool ok=match.Length==expected && (x<0 || match[0].Contains(x,y));
   Console.WriteLine("{0} '{1}' count={2}, expected={3}{4} {5}",ok?"PASS":"FAIL",label,match.Length,expected,x<0?"":" incl ("+x+","+y+")", String.Join(" ",match.Select(r=>r.ToString())));
   count++;if(!ok)errors++;
 }
 static int Main(string[] args){
   words=File.ReadLines(args[0]).Skip(1).Select(s=>s.Split('\t')).Where(c=>c[0]=="5"&&c.Length>=12).Select(c=>new Vision.Word{text=c[11],line=int.Parse(c[4]),x=int.Parse(c[6]),y=int.Parse(c[7]),w=int.Parse(c[8]),h=int.Parse(c[9])}).ToArray();
   Match("WB",1,84,50);
   Match("BLUE",1,239,58);
   Match("WB BLUE",1,116,58);
   Match("wb  blue",1,238,51);
   Match("SAVE",2);
   Match("BLUE SAVE",0);
   Match("BLU",0);
   Match("NONE",0);
   Console.WriteLine("Checks: "+count+", failures: "+errors);return errors;
 }
}
