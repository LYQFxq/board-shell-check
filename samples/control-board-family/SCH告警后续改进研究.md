# SCH 告警后续改进研究（2026-12-10，仅只读研究）

本轮未修改 `normal`、`j1-rot90`、`j1-x-plus3` 的任何原生文件，未启动 EDA。以下是对已生成原生文件和本机同版官方 API 类型定义的分析，不是已经消除告警的验收记录。

当前原生检查有 `OBJECTOUTSIDESHEET=53`、`NETOBJECTONGRID=18`、`ATTRMATCHCODE=1`。电路的 33 个 SCH→PCB 焊盘网络对照成功，与“原理图检查无告警”是不同结论。未经验证，不把警告关闭或坐标吸附当作修复。

## 属性规则：可先修生成器的属性保留逻辑

已确认 `SCH_SourcePrimitiveComponent.add/update` 的 `properties` 是整表覆盖。当前生成器只传入 `Designator/Value`，会漏掉库对象自带的自由业务属性。`ATTRMATCHCODE` 是否全部由此引起仍需在新副本中验证，但这是明确可改进的写入方式。

下一版生成器可从已读取的真实 `ILIB_DeviceItem.property.otherProperty` 复制字符串属性，并剔除官方 Source 接口明确禁止回传的结构键：`Symbol`、`SymbolName`、`Device`、`DeviceName`、`Devices`、`Footprint`、`FootprintName`、`Footprints`、`Unique ID`。然后仅覆盖本次位号；真实电阻、电容的 `Value` 应沿用原库字串，而不是把 `10kΩ` 改成 `10k`、把 `1000uF` 改成 `1000uF/16V`。用途（例如 5V 输入）可另外存入 `Function`。

```javascript
const reserved = new Set([
  'Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices',
  'Footprint', 'FootprintName', 'Footprints', 'Unique ID'
]);
const business = Object.fromEntries(
  Object.entries(actual.property?.otherProperty || {})
    .filter(([key, value]) => !reserved.has(key) && typeof value === 'string')
);
business.Designator = item.ref;
business.Function = item.function || item.value || actual.name;
// 对有真实原库 Value 的阻容保留原值；不要把用途冒充额定参数。
// Source.add 使用 business；Device/Symbol/Footprint 的绑定继续由原生 API 维护。
```

如需修已有副本，`SCH_PrimitiveComponent.modify` 的 `otherProperty` 是只覆盖显式键的合并语义，可配合正式的 `manufacturer/manufacturerId/supplier/supplierId` 参数恢复属性，避免整表清空；实际参数须从该位号对应的真实库器件取得。不可换掉组件的 `Unique ID` 或删除重建，以免破坏与 PCB 的关联。修复后应重新取原生网表，确认 33 个引脚网络、PCB 身份与原 PCB 文件字节仍保持预期，再比较告警数量。

## 纸张越界：先探查图框参数，不重排电路或 PCB

从当前 `SCH_PAGE` 段中读取到，默认图框组件的设备为 `Drawing-Symbol_A4`；该实例确实具有这些自由属性：

| 属性 | 当前原生值 |
|---|---:|
| Page Size | A4 |
| Size | A4 |
| Width | 1170 |
| Height | 825 |
| Blade Width | 10 |

因此可先在全新副本中识别绘图组件，用已文档化的 `SCH_PrimitiveComponent.modify(..., {otherProperty: ...})` 修改绘图组件的尺寸属性，保持所有电子元件和导线坐标不动。当前电路实际横向约延伸至 X=3250、总线最高约 Y=2250，1170×825 的默认图幅显然不足。

本轮没有核实 `Size` 的自定义值枚举或 A0 参数写入方式，也没有假定图框原点/正负 Y 方向。不能只把 `Width/Height` 写大便声称完成；必须检查 API 返回、实际重新渲染的图框、保存重开后的属性、原生 `OBJECTOUTSIDESHEET` 结果及文件指纹。优先测试修改图框的合并属性，避免移动全部元件或重新导入 PCB。若客户端要求更换真实图框库对象，再单独做公开系统库查找与副本验证。

## 网格告警：不能移动真实引脚端点来消警

已只读确认告警中的若干 primitive ID 属于 `WIRE` 组，其 `NET` 属性由 Source API 自动放在首段中点，例如 X=1944.25、Y=800。部分真实符号引脚本身也有半格坐标，官方 Source 接口文档要求连接线使用原始引脚坐标，不能四舍五入。

因此先区分告警来自导线顶点、标签显示锚点还是当前网格规则。若仅是绑定到导线组的 `NET` 属性显示位置，可考虑用正式的 `SCH_PrimitiveAttribute.modify` 改其显示 X/Y；但不能把影响电气连通的独立网络标签与显示属性混同。`SCH_SourcePrimitiveAttribute.updateNetLabel` 是另一种网络标签操作，也必须确认对象类型后使用。

本轮未确认 18 个网格告警全部属于显示锚点，不能保证简单取整即可清除。后续应在副本中逐类修改并核对原生网表；保留真实引脚端点、导线连接点、网络名称与 T 连接的分段关系。禁止仅关闭 DRC 规则或吸附到近似坐标后宣布电路正确。

## 验证边界

上述任何优化都应先写入新的实验副本，再分别比对 SCH 元件身份、33 个电气引脚网络、PCB 文件 SHA、板框、四安装孔与电子元件放置。现有三份样件及其已经保存的原生证据保持冻结。铜线布线、仿真、上电、打样、制造规则及实物验收仍属于未完成范围。

接口签名依据：本机客户端配套 `pro-api/0.3.99.0eaabe05/api-types.d.ts`，包括 `SCH_SourcePrimitiveComponentAddOptions/UpdateOptions`、`SCH_PrimitiveComponentModifyOptions`、`SCH_PrimitiveAttributeModifyOptions`。公开工作流参考：[官方 CLI 指南](https://prodocs.lceda.cn/cn/api/guide/cli.html)。
