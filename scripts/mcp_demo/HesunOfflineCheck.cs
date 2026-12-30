// 合榫离线自检。标准输入输出只连接同目录的合榫服务。不启动 AI 客户端。
// 将 demo/cases.json 嵌入为 cases.json。Windows .NET Framework 4.5+。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Globalization;
using System.Security.Cryptography;

internal static class HesunCheck {
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    private static readonly UTF8Encoding Utf = new UTF8Encoding(false);
    private static void Require(bool ok, string why) {
        if (!ok) throw new InvalidDataException(why);
    }
    private static double Number(object v) {
        if (v == null) throw new InvalidDataException("工具缺少必需的计算结果。");
        return Convert.ToDouble(v, CultureInfo.InvariantCulture);
    }
    private static void Check() {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string exe = Path.Combine(root, "程序", "HesunMCP.exe");
        Require(File.Exists(exe), "缺少程序目录。请保留完整的合榫 MCP 文件夹。");
        string hash;
        using (FileStream input = File.OpenRead(exe))
        using (SHA256 sha = SHA256.Create()) {
            hash = BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "").ToLowerInvariant();
        }
        Require(hash == "__HASH__", "自检和计算程序版本不一致，请使用同一批文件。");
        var req = new StringBuilder();
        req.AppendLine(Json.Serialize(new { jsonrpc="2.0", id=1, method="initialize",
            @params=new {protocolVersion="2025-11-25", capabilities=new {}, clientInfo=new { name="hesun-offline",version="1" }}}));
        req.AppendLine(Json.Serialize(new { jsonrpc="2.0", method="notifications/initialized" }));
        req.AppendLine(Json.Serialize(new { jsonrpc="2.0", id=2, method="tools/list" }));
        using (var reader = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("cases.json"), Utf)) {
            int n=2;
            foreach (object item in (object[])Json.DeserializeObject(reader.ReadToEnd()))
                req.AppendLine(Json.Serialize(new { jsonrpc="2.0", id=++n, method="tools/call",
                    @params=new {name="review_retrofit",arguments=item} }));
        }
        req.AppendLine(Json.Serialize(new { jsonrpc="2.0", id=6, method="tools/call",
            @params=new {name="compare_installations",arguments=new {board_id="demo"}} }));
        var config=new ProcessStartInfo(exe, "--records \"" + Path.Combine(root,"demo","empty") + "\"") {
            UseShellExecute=false, CreateNoWindow=true, RedirectStandardInput=true, RedirectStandardOutput=true,
            StandardOutputEncoding=Utf, WorkingDirectory=Path.GetDirectoryName(exe)
        };
        string output;
        using (Process proc=Process.Start(config)) {
            Task<string> read=proc.StandardOutput.ReadToEndAsync();
            byte[] buf=Utf.GetBytes(req.ToString());
            proc.StandardInput.BaseStream.Write(buf,0,buf.Length);
            proc.StandardInput.Close();
            if (!proc.WaitForExit(14000)) {
                proc.Kill();
                throw new TimeoutException("本次自检超时，已结束自检启动的子进程。");
            }
            Require(proc.ExitCode==0 && read.Wait(1000),"服务未正常退出，请检查程序目录下的运行库。");
            output=read.Result;
        }
        var replies=new List<dynamic>();
        foreach (string line in output.Split(new char[]{'\n'},StringSplitOptions.RemoveEmptyEntries)) {
            dynamic v=Json.DeserializeObject(line);
            Require(v["id"]==replies.Count+1 && v.ContainsKey("result"),"回复次序或格式不正确。");
            replies.Add(v["result"]);
        }
        Require(replies.Count==6, "服务回复数量不符。");
        string version=replies[0]["serverInfo"]["version"];
        object[] tools=replies[1]["tools"];
        Require(tools.Length==7 && version=="__MCP_BUILD__", "工具数量或版本不符。");
        foreach (dynamic t in tools) Require(t["annotations"]["readOnlyHint"]==true,"发现不能确认只读的工具。");
        var cases=new List<dynamic>();
        for (int i=2;i<5;i++) {
            Require(replies[i]["isError"]==false,"请检查演示记录是否为随包版本。");
            dynamic result=replies[i]["structuredContent"];
            Require(result["production_ready"]==false && Array.IndexOf((object[])result["missing"],"plane.coverage")>=0,
                    "缺少生产包和试装限制提醒。");
            cases.Add(result);
        }
        dynamic b=cases[0],c=cases[1],a=cases[2];
        Require(b["board_id"]=="B" && c["board_id"]=="C" && a["board_id"]=="A","样板不符。");
        dynamic near=b["plane"]["trials"][0],far=b["plane"]["trials"][1],step=c["plane"]["candidate"];
        Require(b["change"]["matched_centres"]==19 && b["change"]["changed_centres"]==2,"同源引脚计数与参考值不符。");
        Require(near["usable"]==false && near["relation"]=="separated_below_reserve" &&
                Number(near["calculated_gap_mm"])==0.199661929 && far["usable"]==true && Number(far["shift_mm"])==1.8,
                "B 板临界净距与参考值不符。");
        Require(Number(b["stack"]["selected_mm"])==4.6 && Number(b["stack"]["bottom_mm"])==0.6 &&
                Number(b["stack"]["top_mm"])==0.7 && Number(b["cooling"]["required_m3h"])==5.362 &&
                b["cooling"]["estimated_rise_k"]==null,"B 板隔套或标称风量判断不符。");
        Require(Number(step["shift_mm"])==1.75 && step["nearest"]=="J1.1" && Number(step["gap_mm"])==0.209 &&
                Number(c["cooling"]["estimated_rise_k"])==12.768 && Number(c["cooling"]["margin_m3h"])==-1.162 &&
                c["status"]=="blocked","C 板试移或风量结果不符。");
        Require(a["cooling"]["status"]=="not_applicable" && a["cooling"]["estimated_rise_k"]==null &&
                a["cooling"]["required_m3h"]==null,"密闭壳不能套用通风估算。");
        Console.WriteLine("合榫   " + version + "    " + tools.Length + " 个只读工具   本机复算完成\n");
        Console.WriteLine("B  S1 右移 1.780 mm 后投影已分开，净距 " + near["calculated_gap_mm"] + " mm，仍未满足预留。");
        Console.WriteLine("   右移 1.800 mm 才可试装，净距约 " + far["gap_mm"] + " mm。候选隔套 " + b["stack"]["selected_mm"] + " mm。");
        Console.WriteLine("   有效风量需 " + b["cooling"]["required_m3h"] + " m³/h。只有风扇标称值，实际温升待测。\n");
        Console.WriteLine("C  S2 下移 " + step["shift_mm"] + " mm，最近 " + step["nearest"] + "，净距 " + step["gap_mm"] + " mm。");
        Console.WriteLine("   预计空气温升 " + c["cooling"]["estimated_rise_k"] + " K，风量还差 " + (-Number(c["cooling"]["margin_m3h"])) + " m³/h。\n");
        Console.WriteLine("A  密闭盒仅给出 18 W，无法推算芯片结温。\n");
        dynamic d=replies[5]["structuredContent"];
        Require(replies[5]["isError"]==false && d["files_written"]==false && d["production_ready"]==false &&
                Number(d["choices"][0]["travel_mm"])==2.25 && Number(d["choices"][2]["sink_mm"])==16 &&
                d["heat"]["doubled"]["status"]=="short","合榫三方案或双倍功耗对照不符。");
        Console.WriteLine("假设样例  S2 下移 2.25 mm 可避让。另一方案可容 16 mm 裸片，功耗翻倍时欠风。");
        Console.WriteLine("四项复算与参考一致。仍须核实生产包、实物装配与温升，不能直接开模。");
        Console.WriteLine("本次为程序自检，未调用外部模型。");
    }
    public static int Main(string[] args) {
        Console.OutputEncoding=Utf;
        System.Threading.Thread.CurrentThread.CurrentCulture=CultureInfo.InvariantCulture;
        Console.Title="合榫";
        int code=0;
        try { Check(); } catch (Exception ex) { Console.WriteLine("未通过自检。" + ex.Message);code=1; }
        if (args.Length==0 && !Console.IsInputRedirected) {
            Console.WriteLine("\n按回车键退出。"); Console.ReadLine();
        }
        return code;
    }
}
