# 19 个板壳案例的复算基准

这是合榫 0.15.0 在 [74ec1ec](https://github.com/LYQFxq/board-shell-check/commit/74ec1ec05f1ceda17457a6c0f3de12c4b1a48071) 的公开自建样例上实际导出的结果。2026 年 12 月 30 日用嘉立创 EDA 专业版 4.1.126.e878aa07 从本机独立副本重读。目录名 v0.4.0 沿用最早的测试套件编号，JSON 的 software 沿用报告写入器版本 0.9.3。桌面版、报告写入器与套件编号分开记录。

19 种搭配包括同一 PCB 更换装配条件的情况。4 组通过、10 组不通过、5 组资料不足，均命中对应预期。原始样例在运行前后保持一致。此记录不代表 19 块不同实板，也不代表实体试装、质量检验或量产放行。

## 不装 EDA 也能复核

在仓库根目录用含 Tk 的 Python 3.12 执行。新输出目录由脚本创建，第二条每次需指定一个新文件。

~~~powershell
py -3.12 -B -X utf8 scripts/verify_reports_v040.py --input evidence/v0.4.0-native-regression --output work/report-check.json
py -3.12 -B -X utf8 scripts/check_widget_logic_v040.py --output work/offline-check.json
~~~

第一条逐件读回 HTML 和 JSON，核对几何重算、状态、标记与定位，应得到 passed 为 true 且 reports 为 19。第二条读入已保存的 PCB 字段，重新解析机械文件，在同一个隐藏的 Tk 窗口依次换板、换模型和试算。应有 19 个工况、25 个问题定位目标和 0 个回调错误。这里不启动原生 EDA，也不针对可见画面验收。

## 交叉核对结果

同日用 0.15.0 正式便携版重新读取这 19 个工况，配置、读取对象、几何和计算结论均与源码版一致。另用真实 EDA 在隐藏的桌面控件里执行 27 个预设和 2 次修改副本后的重检，共 27 次清单读取和 56 次几何读取。复算 29 组报告，其中与本目录对应的 19 组通过交叉核对。它们使用了相同样例，不累加计数。

有 EDA 且已运行[完整复验步骤](../../docs/v0.4.0-使用与复现.md#源码包复验)的控件检查后，可以直接对照本目录。在仓库根目录执行下列命令，输入为本次检查产生的完整目录，含本机诊断数据，请勿把运行目录上传。

~~~powershell
py -3.12 -B -X utf8 scripts/crosscheck_controls_v040.py --controls work/controls-new --output work/cross-public.json
~~~

预期输出含 29 个控件报告和 19 个共用案例。核对的是输入、结果和问题定位，实物验证仍需另做。

## 先看这四个连续变化

|加强筋与器件|C4 最小净距|报告结论|
|---|---:|---|
|[加强筋干涉](13-rib/检查结果.json)|0 mm|与 C4 重叠，未通过|
|[抬高后重新检查](14-rib-tight/检查结果.json)|0.5 mm|未达到 1 mm 要求|
|[继续抬高](15-rib-clear/检查结果.json)|1.2 mm|已满足该组已知约束|
|[缺少 U1 的信息](16-rib-unknown/检查结果.json)|1.2 mm|C4 已避开，整组仍缺资料|

## 完整案例

每个子目录包含独立命令行配置 config.json、检查结果.json 和检查报告.html。下载后用本地浏览器打开 HTML，GitHub 的源码页不一定渲染 HTML。

|工况|核对内容|期望|
|---|---|---|
|[01-normal-binary](01-normal-binary/检查结果.json)|二进制 STL 正常件|通过|
|[02-normal-ascii](02-normal-ascii/检查结果.json)|同一几何的 ASCII STL|通过|
|[03-h3-plus2](03-h3-plus2/检查结果.json)|H3 偏移 2 mm|不通过|
|[04-narrow-right](04-narrow-right/检查结果.json)|右侧余量不足|不通过|
|[05-coarse](05-coarse/检查结果.json)|网格近似过粗|资料不足|
|[06-h3-nonround](06-h3-nonround/检查结果.json)|H3 非圆孔，保留已配对的三孔|资料不足|
|[07-boundary-plus0p3](07-boundary-plus0p3/检查结果.json)|公差边界受截面精度影响|资料不足|
|[08-low-lid](08-low-lid/检查结果.json)|上盖过低|不通过|
|[09-bad-opening](09-bad-opening/检查结果.json)|接口开口不符|不通过|
|[10-missing-height](10-missing-height/检查结果.json)|元件高度缺失|资料不足|
|[11-right-v-notch](11-right-v-notch/检查结果.json)|右边界 V 形缺口|不通过|
|[12-pillar](12-pillar/检查结果.json)|支柱碰撞|不通过|
|[13-rib](13-rib/检查结果.json)|加强筋碰撞|不通过|
|[14-rib-tight](14-rib-tight/检查结果.json)|加强筋余量不足|不通过|
|[15-rib-clear](15-rib-clear/检查结果.json)|加强筋避开|通过|
|[16-rib-unknown](16-rib-unknown/检查结果.json)|加强筋附近信息缺失|资料不足|
|[17-dxf-normal](17-dxf-normal/检查结果.json)|DXF 基准|通过|
|[18-dxf-h3](18-dxf-h3/检查结果.json)|DXF 的 H3 偏移|不通过|
|[19-dxf-edge](19-dxf-edge/检查结果.json)|DXF 边界过窄|不通过|

[汇总和输入摘要](regression-summary.json)记录每一组的源文件名、校验值、预期与实际结果。真实重读、另存及重检见[复验步骤](../../docs/v0.4.0-使用与复现.md#源码包复验)。如自行更改样件，请另选输出目录并保留原始基准。
