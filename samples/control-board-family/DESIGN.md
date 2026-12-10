# 原创 5 V 控制接口板（数字样件设计，2026-12-10）

当前状态（2026-12-10）：已通过本机原生 CLI 在独立本地工程生成并保存真实 SCH 与 PCB，含 13 个真实库器件、33 个电气引脚、8 个网络、41 组原理图导线。原理图经原生导入到 PCB 后，逐个核对全部器件的 PCB 焊盘网络与预期一致；同时生成板框与四个独立 NPTH 安装孔。记录见 `native-build.json` 与 `build-verification.json`。

两份 J1 原生复制变体也已分别完成修改、保存、关闭与独立重开：`j1-rot90` 把 J1 的原生角度从 0° 改为 90°；实际两引脚连线方向确认逆时针转过 90°，锚点不动。`j1-x-plus3` 请求锚点 X 加 3 mm，原生回读实际增加 2.99999908 mm；两焊盘中心回读各增加约 2.99974 mm，保留 SDK 网格量化差，不伪写成逐点精确 3 mm。两变体均证明只有 J1 放置改变，另 12 个器件、全部引脚网络与孔型、四独立安装孔和板框不变；原始 normal 文件 SHA 不变。干净记录为 `family-verification-summary.json`；完整原生执行证据为两份 `j1-*-evidence.json`。这里只验证原生数字样件，不能替代装配引擎的单独验收。

PCB 尚未布铜线；没有进行上电、仿真、打样或制造验收。原生 SCH 检查仍有纸张越界、网格、属性规则警告，不能说电气/DRC 全部通过。当前样件服务于板壳几何与元数据链路验证。无需用户采购或准备实物。

板尺寸为 80 × 60 × 1.6 mm；四个独立圆形 NPTH 安装孔直径 3.2 mm，H1=(5,5)、H2=(75,5)、H3=(75,55)、H4=(5,55)。板坐标 +X 向右、+Y 向上。底板中的装配原点为 (20,20)，柱高 8 mm，顶盖内表面距底板内表面 32 mm。

真实电路采用 NE555P（PDIP-8）无稳态闪烁输出，外接受控 5 V 输入；不是亮度平滑变化的“呼吸灯”。R1=10 kΩ、R2=100 kΩ、C1=10 µF 的理想公式频率约 0.686 Hz，占空比约 52.4%；这只是按数据手册公式计算，未经模拟或上电测量。RESET 直接接 VCC，CONT 用 10 nF 对地去耦，另用 100 nF 近端电源去耦。输出经 1 kΩ 限流电阻连接红 LED，并引到三针接口。电源另有 1 kΩ 与红 LED 指示支路。输入的大容量电解电容用于数字高度样件；未核验启动浪涌、纹波、散热、EMC 或制造参数。

J1 选型为 Phoenix Contact MKDS 1,5/2-5,08，1715721。样件定义其 pin1=(17.5,12)、pin2=(22.58,12)，两针方向沿 +X，进线口朝 -Y；本样件的旋转 0° 以此定义，不假定系统库的 0° 有相同机械朝向。原厂尺寸：宽 10.16 mm、纵深 9.8 mm、PCB 上安装高 13.8 mm、引脚长 3.5 mm、孔距 5.08 mm、钻孔直径 1.3 mm。按原厂第 6/7 页图，进线面到 pin 轴为 4.6 mm，因此相对 pin1 的本体范围为 X[-2.54,+7.62]、Y[-4.6,+5.2]。侧板服务开口只检查投影包络，不声称螺丝刀、导线弯曲、接线紧固或实际操作均已验收。

J2 已采用真实系统库 JST B3B-XH-AM(LF)(SN)（C161870），三针 2.5 mm 顶入接口，pin1=(64,12)，0°，库锚点原生回读约为 (66.49936,12) mm。顶入连接器不作为侧入开孔样件。J1 原生回读锚点为 (20.04,12) mm。

定时 C1 实际选择为 Samsung CL10A106KP8NNNC（C19702），10 µF、10 V、X5R、0603，额定值与真实封装已由精确料号库查询核对；它不是早期选型设想中的径向电解电容。其直流偏置下的有效电容量和实际闪烁周期未测。C4 采用真实 Panasonic EEU-FR1C102B（C1584516）库对象，脚距 5.0 mm；源符号已检查左侧 pin1 的正极标记，pin1 接 VCC_5V、pin2 接 GND。D1/D2 的 WP7113ID 真实符号 pin1=A、pin2=K，与串联限流连接一致。

高度对照 C4 的正常候选为 Panasonic EEUFR1C102（16 V，1000 µF，径 10 mm，长 16 mm，脚距 5 mm）；碰顶候选为 EEUFR1C152L（16 V，1500 µF，径 10 mm，长 25 mm，脚距 5 mm）。两者可共用相同名义脚距与本体径向位置，但容量并不相同，必须标为候选替换，不是同一物料的任意改高。原厂 FR-A 尺寸图规定 L≤16 为 L±1.5 mm，L≥20 为 L±2.0 mm；高度比较须另外显式给出离板装配间隙，不能把没有元数据的器件当作 0 高度。

## 原厂与官方来源

- [TI xx555 数据手册](https://www.ti.com/lit/ds/symlink/ne555.pdf)，2026-03 修订，§6.3.2 无稳态接线与频率公式；5 V 工作与管脚定义需按实际 NE555P 校对。
- [Phoenix Contact 1715721 原厂产品 PDF](https://www.phoenixcontact.com/en-us/products/printed-circuit-board-terminal-mkds-15-2-508-1715721?type=pdf)，2026-12-10 核对第 4/6/7 页。
- [JST XH 原厂 PDF](https://www.jst-mfg.com/product/pdf/eng/eXH.pdf)，用于后续三针接口候选选型，不代表已采用其库模型。
- [Panasonic EEUFR1C102 原厂产品规格](https://industrial.panasonic.com/ww/products/pt/aluminum-cap-lead/models/EEUFR1C102)。
- [Panasonic EEUFR1C152L 原厂产品规格](https://industrial.panasonic.com/ww/products/pt/aluminum-cap-lead/models/EEUFR1C152L)。
- [Panasonic FR-A 尺寸与公差 PDF](https://mediap.industry.panasonic.eu/assets/imported/industrial.panasonic.com/cdbs/www-data/pdf/RDF0000/RDF0000C1266.pdf)，第 1 页尺寸图；名义值不是额外制造或装配验收结论。
- [Kingbright WP7113ID 原厂红 LED 资料](https://www.kingbrightusa.com/images/catalog/SPEC/WP7113ID.pdf)，用于限流支路设计参考，最终实际库料号仍需核对。
- [嘉立创 EDA 官方 CLI 文档](https://prodocs.lceda.cn/cn/api/guide/cli.html)；本机同版本 api-types.d.ts 是接口签名核对来源。

本版不加入锂电充电/保护与 USB-C 供电，不声称完成官方“555+Type-C+锂电”整套练习。模型或元件库公开读取不等于上传项目；未获得另行授权前，不进行报名、提交、发布或云工程创建。

## 本地重现 J1 原生变体

以下命令从完整本地项目根运行，输出目录必须不存在或为空。工具只打开输入的独立副本，不写原始 normal；每次修改后都关闭自身会话，再开新会话核验。`--output` 是本地证据 JSON。

```powershell
python scripts/create_control_board.py --phase variant `
  --source-project samples/control-board-family/normal/ControlInterface5V.eprj3 `
  --component J1 --rotate-deg 90 `
  --project-dir work/reproduce-j1-rot90 `
  --output work/reproduce-j1-rot90-evidence.json

python scripts/create_control_board.py --phase variant `
  --source-project samples/control-board-family/normal/ControlInterface5V.eprj3 `
  --component J1 --dx 3 `
  --project-dir work/reproduce-j1-x-plus3 `
  --output work/reproduce-j1-x-plus3-evidence.json
```
