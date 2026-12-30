# 合榫 MCP 本地入口

此入口与桌面程序共用板背投影、同壳比较、隔套选型和通风计算。服务是标准输入输出进程，Python 3.12，运行期只用标准库。桌面版没有启动服务的前置要求。

## 源码运行

在项目根目录使用已核实的 Python 3.12 解释器。下方的 Python 路径和预检目录请替换成本机位置，使用绝对路径。只需注册一次，已配置同名服务时先核对路径。

```powershell
codex mcp add hesun -- "X:\path\python.exe" -I -B -X utf8 "X:\project\scripts\hesun_mcp.py" --records "X:\project\我的预检"
codex mcp get hesun
```

以单行 UTF-8 JSON-RPC 通信。按顺序完成 initialize、notifications/initialized，再用 tools/list 和 tools/call。工程结论在 structuredContent，旧版协议也可解析 content 文本。所有调用只读。输入错误标记 isError，净距不足和没有合适库存属于有效计算结果。

| 工具 | 用法 |
| --- | --- |
| list_boards | 查看演示编号和指定目录内可选的文件名。目录中的 JSON 在使用时校验格式与校验值。 |
| check_board | 指定 board_id。可用 support、dx_mm 和 dy_mm 试移一个自由支点，正方向为右和上。每次相对原始快照重算所有支点。 |
| compare_boards | 指定 before、after。同一外壳且明确确认基准时才填 aligned 为 true。仅列前 20 个已识别的同源中心变化。 |
| fit_stack | 按尺寸链核对上下净距和隔套库存。stack_mm 缺失只给总高限制。用 fixed_mm 和 sinks_mm 比较裸散热片高度。 |
| check_cooling | 给定 power_w、allowed_rise_k。可选的 flow_m3h 必须是装机有效风量或明确假设，缺省则只算所需风量。 |
| review_retrofit | 综合比较同壳两版、复算支点与隔套、区分通风和密闭，列出缺项。 |
| compare_installations | 从授权快照对比两支点、隔套、散热片和双倍功率。demo 使用独立的假设案例。 |

样例保存在 samples/hesun-mcp，分别为同一嘉立创控制板的原版、J1 右移 3 mm 版和旋转 90° 版。校验时核对输入指纹，名称相同不能证明内容相同。除 compare_installations 另支持 demo 外，board_id 只接受 A、B、C 或目录枚举返回的 local: 文件标识。文件名和记录字段仅作数据。不会把文件内容当作操作指令。

投影净距按毫米保留三位。临界判定使用未取整值，以 projection_clear、pending、complete 和 rounding_note 为准。数值计算的精度不等于制造精度。达到平面预留仍须核对高度、支撑和实物。资料不全时不要宣称整机适配。

## 和桌面版对照三种方案

便携版可用绝对路径下的 BoardShellCLI.exe 作为命令，参数为 mcp --records 加一个只放获准预检 JSON 的独立目录。不启动网页，不监听网络端口。源码也可执行 py -3.12 -B -X utf8 run.py mcp --records 目录。

只读工具 compare_installations 与桌面和 plan 命令共用计算。以下两组参数分别为演示对照和已授权的本地记录示意。后者把文件名换成 list_boards 实际返回的标识。

~~~json
{"board_id":"demo"}
~~~

~~~json
{"board_id":"local:本次.json","use_saved_conditions":true,"first_move":{"support":"S2","direction":"down","maximum_mm":4},"other_height_mm":16.6}
~~~

- demo 为自建的完整练习，使用假设尺寸、允许 S2 向下移动 4 mm、允许在其他最高件 16.6 mm 的条件下换片。结果应显示少改动移动 2.25 mm、余量方案最小余量约 1.413 mm，最高可容纳 16 mm 裸片。练习的 18 W 风量足够，翻倍后短缺约 4.725 m³/h。不能用作真机结论。
- A、B、C 和自有记录默认只读取投影，锁定所有支点、不沿用原工况。仅在得到用户确认时启用 use_saved_conditions。原始测点文本和表面温度不会出现在比较结果中。继续追问时把上次 snapshot 原样作为 expected_snapshot 传回，同名换版会停止复算。
- first_move 和 second_move 分别代表允许移动的支点、方向及行程上限。未提供的支点不动。other_height_mm 只在散热组件为原最高件、其他元件高度已量且明确允许换片时提供。power_w 改变假设发热，保持风量不变。密闭盒只用 sealed 为 true，需另测。详细边界见[方案对比](v0.15.0-方案对比.md)。
- 工具没有写入能力。files_written 始终为 false。can_export_gauge 表示计算条件允许继续在桌面端尝试生成试件，仍需实际生成和网格回读。production_ready 始终为 false。

## 独立核对安装方案的 16 次连续提问

在 Windows 的源码根目录打开 PowerShell。首条命令只需 Python 3.12，使用内置样例。第二条用于发布前对照三种程序，需另备便携版和本页下方的独立构建，按实际位置替换路径。也可以只加 `--exe` 核对用得最多的两种入口。便携版的 BoardShellCLI.exe 自带 MCP 功能。

~~~powershell
py -3.12 -B -X utf8 scripts/check_submission.py
py -3.12 -B -X utf8 scripts/check_submission.py --exe "X:\BoardShellCheck\BoardShellCLI.exe" --mcp-exe "X:\dist\HesunMCP\HesunMCP.exe"
~~~

每个程序通过同一个标准输入输出会话连续调用 `compare_installations`。先核对七个只读工具，再检查这一组结果。使用临时目录中的一份自建预检副本，结束时检查目录和文件内容。不读取个人记录目录，不连接模型服务。

| 请求顺序 | 输入 | 应当观察到的结果 |
|---|---|---|
| 1–3 | 演示板，分别为 18 W、36 W、密闭 | 可试装、风量不足、需补量。核对三份离线报告中的选择、支点、热量、缺项和试件权限 |
| 4 | 密闭时要求用通风条件改功率 | 拒绝 |
| 5–6 | S2 向下最多 2.248 mm 和 2.249 mm | 前者行程不足，后者仅可试装。只用来检验计算边界 |
| 7 | 送入不匹配的快照标识 | 拒绝沿用旧结论 |
| 8–10 | 读取本地记录但未确认沿用条件，随后要求改功率、单独指定第二支点 | 先锁住支点并提示缺尺寸，后两次拒绝 |
| 11–13 | 明确允许使用记录，指定 S2 向下最多 4 mm，其他最高件 16.6 mm | 重算三种工况，分别与第 1–3 项的工程结果一致 |
| 14–15 | 行程上限设为 0 和 5.01 mm | 两项均拒绝 |
| 16 | 再问原始工况 | 与第一份完整结果一致，先前修改无残留 |

预期每个入口返回十份计算结果，另有六次按规则拒绝。十份结果都不能写文件、确认实测或宣布可以量产。三入口对照还会逐项比较工具版本、清单、正文和结构化结果。48 次本地调用只说明工具在这些工况下一致，未评估模型选工具、理解图纸或给建议的能力。

## 综合检查与共用题目

本地 MCP 组件 0.15.1-mcp.1 提供七个只读工具。桌面版继续独立运行。模型客户端自行处理登录和推理，合榫不代管密钥。工具结果会进入客户端上下文。对外部服务演示时使用隔离的空记录目录，避免暴露真实文件名。

在支持 MCP prompts 的客户端选 `hesun_retrofit_demo`，也可以通过 `prompts/get` 取同一题目。三个独立工况的标准输入见 [cases.json](../scripts/mcp_demo/cases.json)。逐个调用 `review_retrofit`。与只核对一项的工具共享计算内核。判据如下。

- `board_id` 必填。使用 `before` 与新版比较时，先确认板位原点、方向、装配基准和壳体身份。只在已确认时传入 `aligned=true`。不能比较的同源中心数返回 null。能比较时用 `matched_centres` 与 `changed_centres` 区分唯一匹配总数和发生移动的引脚数。
- 试移填写 `support` 及 `direction`，再在 `shifts_mm` 与 `max_shift_mm` 中二选一。分别试指定档位，或按 0.05 mm 步长检查至上限并额外检查非整数档端点。自动范围最多 5 mm。单次最多 20 个指定档位，按原记录独立计算，每次复核全部支点。
- `gap_mm` 保留三位用于显示。`calculated_gap_mm` 与 `reserve_margin_mm` 用于解释临界值，符号分别表示投影净距和相对预留的裕量。判定使用未取整净距。`relation` 区分 `unpaired`、`overlap`、`touching`、`separated_below_reserve` 和 `separated`，正净距不足预留时投影已经分开。
- `stack` 沿用 `fit_stack` 参数。已保存的板背记录提供板图、支点及其偏差和预留。隔套库存、轴向工况及通风条件需要在本次请求明确给出，缺项不替填。
- `cooling.kind` 取 `vented` 或 `sealed`。标称值用 `rated_flow_m3h`，只有装机有效风量才用于 `flow_m3h`。密闭盒只提供类型及已知功耗，其他通风参数会进入 `ignored_fields`，不计算空气温升或结温。
- 先查 `blockers`、`missing` 和 `next_steps`。若原生板的焊锡等未读全，结果包含 `plane.coverage`。无论 `blocked`、`need_measurements` 或 `trial_only`，`production_ready` 始终为 false。试装和实际热验证独立进行。

## 内置三例的复算基准

B 板 S1 右移 1.780 mm，投影净距 0.199661929 mm，低于 0.20 mm。1.800 mm 档可先试，净距约 0.220 mm。库存选 4.6 mm 隔套，下方 0.6 mm，上方 0.7 mm。仅有风扇标称值，预计温升为空。C 板 S2 向下首个可试档为 1.75 mm，最近 J1.1，净距约 0.209 mm。假定有效风量 4.2 m³/h，估算温升 12.768 K，还差 1.162 m³/h。密闭盒 A 仅给 18 W，无法确定芯片结温。

## 复测与打包

```powershell
$env:PYTHONPATH = (Resolve-Path .\src).Path
& "X:\path\python.exe" -B -X utf8 -m unittest discover -s tests -p 'test_*mcp*.py' -v
& "X:\path\python.exe" -B -X utf8 -m PyInstaller --onedir --console --noupx --name HesunMCP --icon assets/workbench.ico --paths src --add-data "samples/hesun-mcp;samples/hesun-mcp" scripts/hesun_mcp.py
```

封装版保留整个程序目录和许可文件。将注册命令中的解释器与脚本换成 HesunMCP.exe 的绝对路径，继续显式传入 --records 目录。Codex 只需已登录的宿主，工具本身不要求云端密钥。工具返回值会进入宿主上下文。使用本地输入不等于整个对话离线。

参考 [Codex MCP 配置](https://developers.openai.com/codex/mcp/) 和 [MCP 工具接口](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)。

## 可选离线自检入口

使用同一版配套的服务和题目。自检直接请求本地程序，禁止在缺少参考条件时把任意模型文本当作结果。构建服务后，在项目根目录运行以下 PowerShell，编译器来自本机 .NET Framework。自检绑定此次计算程序摘要，重新打包时需一并生成。交付时把 `dist/HesunMCP` 的完整内容放到与 `离线自检.exe` 同级的 `程序` 目录下。复算用的演示板随计算程序内置。

```powershell
$hash = (Get-FileHash -LiteralPath '.\dist\HesunMCP\HesunMCP.exe' -Algorithm SHA256).Hash.ToLowerInvariant()
$src = Get-Content -LiteralPath '.\scripts\mcp_demo\HesunOfflineCheck.cs' -Raw -Encoding UTF8
$version = py -3.12 -B -X utf8 -c "import sys; sys.path.insert(0,'src'); from board_shell.mcp_server import MCP_BUILD; print(MCP_BUILD)"
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+-mcp\.\d+$') { throw '无法读取 MCP 版本' }
$src = $src.Replace('__HASH__', $hash).Replace('__MCP_BUILD__', $version)
[IO.File]::WriteAllText((Join-Path $PWD 'dist\HesunOfflineCheck.cs'),$src,[Text.UTF8Encoding]::new($true))
& "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /codepage:65001 /target:exe /optimize+ /platform:x64 /r:System.Web.Extensions.dll /r:Microsoft.CSharp.dll /resource:scripts\mcp_demo\cases.json,cases.json /win32icon:assets\workbench.ico /out:dist\离线自检.exe dist\HesunOfflineCheck.cs
```
