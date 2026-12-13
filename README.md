# 钣金协同工作台 · 板壳校核

**0.4.0 · 2026-12-13 · Windows 本地测试版，待可见界面验收**

同一张 PCB 上的四个孔都对齐了，加强筋还有可能压住元件。本工具从嘉立创 EDA 专业版读取原生 PCB，按明确的装配坐标核对 DXF 或 STL 截面。再给出局部障碍与元件尺寸时，可以检查板厚层、器件高度、侧板开口与柱筋净距。

- [使用与复现](docs/v0.4.0-使用与复现.md) 写明试算、导出、对比、CLI 和 19 个工况。
- [界面与联动验收表](docs/v0.4.0-界面与联动验收表.md) 逐项说明界面操作、预期变化、可见窗口与隐藏控件的验证范围。
- [问题与修复记录](docs/v0.4.0-问题与修复记录.md) 区分工程证据、自动化测试和待验收项目。
- [项目目标简述](docs/v0.4.0-项目目标简述_草稿.md) 供后续人工确认，未提交。
- [本轮证据](evidence/v0.4.0-验收摘要.json) 按源码、程序包和可见界面分层记录。本地包解压后的独立复验另见压缩包旁的记录。

## 先看加强筋案例

在首页选择“加强筋与 C4 干涉”。等待 PCB 清单就绪，点击“读取孔位并建立配对”，核对四对安装孔后点击“确认配对并检查”。程序会打开“局部干涉”，标出 C4 与 RIB1 的位置。点“导出检查报告”留下基准。

选“调整尺寸”，将下端 Z 由 26 改到 28.3 或 29 mm，点击“只试算”查看预计净距。这个步骤只在内存中计算，原结果和工程保持不变。需保留方案时选“另存并载入”，重新读取并检查，最后用“复查旧报告”打开基准的检查结果 JSON。改动要求、对象或范围会在“改前对比”里单独提示。

| 加强筋下端 Z | C4 顶面 | 结果 |
| --- | --- | --- |
| 26 mm | 27.8 mm | 高度方向重叠 1.8 mm |
| 28.3 mm | 27.8 mm | 净距 0.5 mm，比 1 mm 的要求少 0.5 mm |
| 29 mm | 27.8 mm | 净距 1.2 mm，本组尺寸通过 |

这些是原创数字样件的设计参数。局部检查使用静态包络，PCB 视为实心外框，不扣孔槽。缺失尺寸必须补齐。单一截面不证明贯穿孔、任意三维装配、插拔路径或整机可制造性。

## 独立构建

Windows x64，Python 3.12 含 Tk，Node 只用于测试，PyInstaller 6.17 用于构建。requirements-build.txt 固定了构建环境和两项资源验证工具的版本。Pillow 和 pefile 仅供开发时检查 ICO 与 EXE，不随成品程序使用。嘉立创 EDA 专业版另行安装。直接运行源码时从独立源项目根执行下列命令，首行会打开界面。

    python -B -X utf8 run.py
    python -B -X utf8 -m unittest discover -s tests -v
    node --test --test-reporter=tap tests/test_eda_adapter.mjs tests/test_integrity63_adapter.mjs
    ./build.ps1 -Python python -DistPath dist-v040 -WorkPath build-v040

## 复核程序联动

从本目录运行以下命令。第二条需要真实的本机 EDA，按本机安装位置修改路径。使用新目录以保留旧结果。另存选择器使用测试目录，其余输入从样件副本读取。

    python -B -X utf8 scripts/check_widget_logic_v040.py --output work/offline-check.json
    python -B -X utf8 scripts/check_native_flow_v040.py --cli "E:/电脑软件/lceda-pro/lceda-pro.exe" --output work/native-check

前者采用已验证的 PCB 字段，后者从清单到配对与重检都调用真实 EDA。两者保持 Tk 窗口隐藏。原生测试目录内的 private-runtime 保存本机诊断数据，分享时只取核对后的摘要。

完整复现还可运行 `scripts/crosscheck_controls_v040.py`。它核对 29 份联动导出，并将 19 个共用工况与独立 CLI 的计算结果逐项比较。命令和检查范围见[复验步骤](docs/v0.4.0-使用与复现.md)。

本版只在本地准备。旧版本的验收和影片不作为当前证据。商业工作台、公司工程、早期录制文件和私有运行日志不在本次运行包范围内。公开许可证、官方练习与参赛手续须另行核对。
