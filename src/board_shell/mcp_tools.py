"""Read-only MCP tools. Engineering decisions stay in 合榫's desktop modules."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import re
from decimal import Decimal
import stat

from . import DESKTOP_BUILD
from .core import ValidationError
from .reuse_sheet import load_job

EXAMPLES = {"A":"原板", "B":"J1 右移 3 mm", "C":"J1 旋转 90°"}
REGISTRY = {}
SAFE_NAME = re.compile(r"[\w\u4e00-\u9fff][- \w\u4e00-\u9fff()（）.]{0,79}\.json", re.I)


def _normal(path, folder=False):
    mode = path.lstat()
    return (not (getattr(mode, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            and (stat.S_ISDIR(mode.st_mode) if folder else stat.S_ISREG(mode.st_mode)
                 and mode.st_nlink == 1 and 0 < mode.st_size <= 12_000_000))


@dataclass(frozen=True)
class Files:
    samples: Path
    records: Path

    def entries(self):
        if not self.records.exists() or not _normal(self.records, folder=True):
            return []
        found = []
        for path in self.records.iterdir():
            if SAFE_NAME.fullmatch(path.name) and _normal(path):
                found.append(path)
                if len(found) > 64:
                    raise ValidationError("我的预检中最多同时放 64 份记录，请分批使用。")
        return sorted(found, key=lambda p:p.name)


def tool(name, description, fields, required=()):
    def register(fn):
        schema = {"type":"object", "properties":fields, "additionalProperties":False,
                  "required":list(required)}
        REGISTRY[name] = (fn, {"name":name, "description":description, "inputSchema":schema,
                               "annotations":{"readOnlyHint":True, "destructiveHint":False,
                                              "idempotentHint":True, "openWorldHint":False}})
        return fn
    return register


def describe():
    return [metadata for _,metadata in REGISTRY.values()]


def _validate_args(schema, args):
    props = schema["properties"]
    if not isinstance(args, dict) or args.keys() - props.keys():
        raise ValidationError("有不支持的参数，请按工具说明填写。")
    missing = [key for key in schema.get("required", ()) if key not in args]
    if missing:
        raise ValidationError("需要补充 " + "、".join(missing) + "。请先补量，不猜测缺项。")
    for key, value in args.items():
        spec = props[key]
        kind = spec["type"]
        if "enum" in spec and value not in spec["enum"]:
            raise ValidationError(key + " 可选值为 " + "、".join(spec["enum"]) + "。")
        if kind == "string" and (not isinstance(value, str) or len(value) > 100):
            raise ValidationError(key + " 应为不超过 100 字的文本。")
        if kind == "boolean" and type(value) is not bool:
            raise ValidationError("请明确给出基准是否已经核准的布尔值。")
        if kind == "number":
            _validate_number(key, value, spec)
        if kind == "array":
            if not isinstance(value, list) or not spec["minItems"] <= len(value) <= spec["maxItems"]:
                raise ValidationError(key + " 请提供 1 到 20 个档位。")
            for item in value:
                _validate_number(key, item, spec["items"])
        if kind == "object":
            _validate_args(spec, value)


def invoke(name, files, args):
    fn, meta = REGISTRY[name]
    _validate_args(meta["inputSchema"], args)
    return fn(files, **args)


def quantity(label, low=0, high=5000):
    return {"type":"number", "minimum":low, "maximum":high,
            "description":label + "，最多三位小数"}


def _validate_number(k,v,spec):
    if (type(v) not in (int,float) or not spec["minimum"] <= v <= spec["maximum"] or
            Decimal(str(v)).normalize().as_tuple().exponent < -3):
        raise ValidationError(f"{k} 请给 {spec['minimum']} 到 {spec['maximum']} 以内的数值，最多三位小数。")


@tool("list_boards", "列出合榫的三个换板样例及用户放入「我的预检」的本地 JSON 文件名。文件名仅作标识。", {})
def list_boards(files):
    return {"version":DESKTOP_BUILD, "examples":[{"board_id":k,"label":v} for k,v in EXAMPLES.items()],
            "records":[{"board_id":"local:"+path.name} for path in files.entries()],
            "scope":"预检记录的几何快照。原工程变更后，需在合榫重新读取并保存。"}


BOARD = {"type":"string","description":"A 原板，B 右移，C 旋转，或 list_boards 返回的 local:文件名.json。"}


def _open(files, board_id):
    if board_id in EXAMPLES:
        path = files.samples / (board_id + ".json")
    else:
        path = next((p for p in files.entries() if board_id == "local:" + p.name), None)
        if path is None:
            raise ValidationError("未找到该板。请先用 list_boards 选择预检记录，不接受路径。")
    return load_job(path)


def _gap(check):
    # The desktop core has no physical distance for an unpaired mounting hole.
    return None if check.nearest=="未配对安装孔" else round(check.gap,3)


@tool("check_board", "重算合榫预检记录的板背支点与 PCB 焊盘等已读障碍物的平面净距和可选试移。负数仅代表投影重叠。不可据此判定实物装配。试移以原记录为基准，每次只改一个支点，不写回。",
      {"board_id":BOARD, "support":{"type":"string","description":"试移支点编号，如 S1"},
       "dx_mm":quantity("向右为正，向左为负，mm",-5000),
       "dy_mm":quantity("向上为正，向下为负，mm",-5000)}, ("board_id",))
def check_board(files, board_id, support=None, dx_mm=None, dy_mm=None):
    from .rear_map import evaluate, move_choices
    from .mcp_review import plane_row
    job = _open(files,board_id)
    board = job.plate
    if not board or not job.spots:
        raise ValidationError("缺少板图或支点，请在合榫中读板、设支点并重新保存预检记录。")
    trial = None
    if support is not None or dx_mm is not None or dy_mm is not None:
        if not support or (dx_mm is None and dy_mm is None):
            raise ValidationError("试移请同时给支点编号和 X 或 Y 位移。")
        chosen = next((s for s in job.spots if s.ref==support),None)
        if not chosen or chosen.mounted:
            raise ValidationError("请指定已有的自由支点，不可试移与安装孔同心的支点。")
        trial = {"support":support, "dx_mm":dx_mm or 0, "dy_mm":dy_mm or 0}
        moved = replace(chosen,x=round(chosen.x + trial["dx_mm"],9),
                        y=round(chosen.y + trial["dy_mm"],9))
        job = replace(job, spots=tuple(moved if s.ref==support else s for s in job.spots))
    results = evaluate(board, job.spots, job.offset, job.extra)
    rows = []
    for i,(spot,check) in enumerate(zip(job.spots,results)):
        moves = {}
        if not check.clear and not spot.mounted and len(board.marks) <= 2000:
            moves = move_choices(board, job.spots, i, job.offset, job.extra)
        row = plane_row(spot, check, job.extra)
        row.update(x_mm=spot.x, y_mm=spot.y, diameter_mm=spot.d,
                   rounding_note=row.pop("note", ""), moves_mm=moves)
        rows.append(row)
    known = (i for i,r in enumerate(rows) if r["gap_mm"] is not None)
    tightest = min(known, key=lambda i:results[i].gap, default=None)
    return {"board_id":board_id,"example":board_id in EXAMPLES,"fingerprint":board.digest,
            "trial":trial,"complete":board.complete, "candidate_holes":len(board.holes),
            "radial_error_mm":job.offset, "reserve_mm":job.extra, "supports":rows,
            "tightest":rows[tightest]["support"] if tightest is not None else None, "notes":list(board.notes[:3]),
            "scope":"只检查已读平面投影。净距显示至 0.001 mm，按未取整结果判断。剩余余量仅供数值核对，精度不代表实测精度。试移均为单处单方向候选值，不能同时套用。大于 2000 个标记时请在桌面端试移。仍需实测板背突出、头高并试装。"}


@tool("check_cooling", "通风机壳按总发热和允许的空气温升估算所需有效风量。仅在已知装机有效风量或指定假设时提供 flow_m3h，不能代填风扇标称值。不适用密闭壳。",
      {"power_w":quantity("整机发热功率 W",.01,100000),
       "allowed_rise_k":quantity("允许的进出风温升 K",.1,150),
       "flow_m3h":quantity("装机后的有效风量 m³/h，可留空",0,1000000)},
      ("power_w","allowed_rise_k"))
def check_cooling(files, power_w, allowed_rise_k, flow_m3h=None):
    from .retro_options import air
    result = air(power_w, allowed_rise_k, flow_m3h)
    def value(k):
        return round(result[k],3) if result.get(k) is not None else None
    return {"power_w":power_w, "allowed_rise_k":allowed_rise_k,
            "input_flow_m3h":flow_m3h, "status":result["status"],
            "required_m3h":value("required_m3h"), "margin_m3h":value("margin_m3h"),
            "estimated_rise_k":value("estimated_rise_k"),
            "scope":"开孔通风的整体空气温升估算。无有效风量或风量为零时不估温升。不代表器件结温、表面温度或实测值，不适用于密闭外壳。"}


def stock(label):
    return {"type":"array","description":label,"minItems":1,"maxItems":20,
            "items":quantity("高度 mm",.001)}


@tool("fit_stack", "比较旧壳上下间隙、库存隔套与可容纳的裸散热片高度。所有尺寸同一装配基准，单位 mm。未知组件总高可反算上限，不能认定装得下。",
      {"inner_mm":quantity("底面至盖内的可用内高 mm",.001),
       "board_mm":quantity("主板厚度 mm",.001),
       "rear_mm":quantity("板背向下突出高度 mm"),
       "head_mm":quantity("底面至下方障碍或螺钉头顶 mm"),
       "reserve_mm":quantity("上下每侧所需最小预留 mm"),
       "error_mm":quantity("每侧最坏总偏差 mm"),
       "spacers_mm":stock("库存支撑高度 mm 数组"),
       "stack_mm":quantity("从板顶到最高点的总高，含芯片、导热垫、散热片 mm，可选"),
       "fixed_mm":quantity("芯片和导热垫等固定部分高度 mm，比选裸片时必填"),
       "sinks_mm":stock("可选裸散热片高度 mm 数组")},
      ("inner_mm","board_mm","rear_mm","head_mm","reserve_mm","error_mm","spacers_mm"))
def fit_stack(files, inner_mm, board_mm, rear_mm, head_mm, reserve_mm, error_mm,
              spacers_mm, stack_mm=None, fixed_mm=None, sinks_mm=None):
    from .prescreen import pair_options
    def mm(v):
        return "" if v is None else format(Decimal(str(v)), "f")
    dims = {"inner":mm(inner_mm), "thickness":mm(board_mm), "leg":mm(rear_mm),
            "head":mm(head_mm), "stack":mm(stack_mm), "margin":mm(reserve_mm),
            "error":mm(error_mm), "base":mm(fixed_mm),
            "stock":" ".join(map(mm,spacers_mm)), "sinks":" ".join(map(mm,sinks_mm or []))}
    pairs = pair_options(dims)
    opts = pairs.options
    rows = [{"spacer_mm":r.height,"bottom_mm":r.bottom,"top_mm":r.top,
             "max_stack_mm":r.capacity,"assessment":r.reason,
             "sink_options_mm":list(pairs.by_height[r.height])} for r in opts.rows]
    return {"status":"no_fit" if not opts.chosen else "need_stack" if stack_mm is None else "trial",
            "min_spacer_mm":opts.low,"max_spacer_mm":opts.high,
            "selected_mm":opts.chosen.height if opts.chosen and stack_mm is not None else None,
            "rows":rows, "scope":"只算轴向尺寸，间隙已扣每侧偏差，另需满足预留。散热片是可替换裸片的高度候选，不代表散热能力。未核对 XY、装配路径与实物。"}


@tool("compare_boards", "同壳两版板框、安装孔、支点间隙、同位号中心变化对照。仅在用户确认基准一致时设 aligned=true。内置 A/B/C 为同基准演示板。",
      {"before":BOARD, "after":BOARD,
       "aligned":{"type":"boolean","description":"原点、方向和装配基准一致已核对，默认否。"}},
      ("before","after"))
def compare_boards(files, before, after, aligned=False):
    return _compare_jobs(_open(files,before), _open(files,after), before, after, aligned)


def _compare_jobs(a, b, before, after, aligned):
    from .reuse_sheet import compare, centre_comparison
    from .rear_map import evaluate
    if not a.plate or not b.plate:
        raise ValidationError("两份记录都需要有板图。")
    items = {i.key:i.action for i in compare(a,b,aligned=aligned)}
    matched, moves = centre_comparison(a,b,aligned=aligned)
    def gaps(job):
        checks = evaluate(job.plate,job.spots,job.offset,job.extra)
        return {s.ref:c
                for s,c in zip(job.spots,checks)}
    left,right = gaps(a),gaps(b)
    changes = []
    if aligned:
        for k in sorted(left.keys()|right.keys()):
            old, new = left.get(k), right.get(k)
            changes.append({"support":k, "before_mm":_gap(old) if old else None,
                            "after_mm":_gap(new) if new else None,
                            "before_nearest":old.nearest if old else None,
                            "after_nearest":new.nearest if new else None,
                            "after_projection_clear":new.clear if new else None,
                            "action":items[k]})
    same = (a.spots,a.offset,a.extra)==(b.spots,b.offset,b.extra)
    return {"before":before, "after":after,"aligned":aligned,
            "fingerprints":[a.plate.digest,b.plate.digest], "same_support_settings":same,
            "outline":items["edge"], "mounting_holes":items["holes"],
            "support_changes":changes, "matched_centres":matched,
            "changed_centres":len(moves) if matched is not None else None,
            "centre_moves":[{"ref":m.after.ref, "dx_mm":m.dx,"dy_mm":m.dy} for m in list(moves.values())[:20]],
            "scope":("matched_centres 是能唯一匹配的同源引脚对数。changed_centres 是其中移动的数量。只列前 20 处移动，不代表已核对形状与高度。"
                     + ("" if same else "两份记录的支点或余量有变化，净距差不能只归因于板。")
                     if aligned else "待确认原点、方向及装配基准一致，未比较位置。")}


def _input_group(name, description, **more):
    return {"type":"object", "description":description, "additionalProperties":False,
            "properties":{**REGISTRY[name][1]["inputSchema"]["properties"], **more}}


STACK = _input_group("fit_stack", "轴向尺寸及库存，单位 mm。缺项不要编造。")
COOLING = _input_group("check_cooling", "独立工况。密闭盒只填 kind 和已知的 power_w。通风壳请区分风扇标称值与装机有效风量，勿沿用别题数值。",
    rated_flow_m3h=quantity("风扇标称或自由风量，仅记录，不代替装机风量 m³/h",0,1000000),
    kind={"type":"string","enum":["vented","sealed"],
          "description":"开孔通风填 vented，密闭填 sealed。"})


def _missing(tool_name, group):
    return [k for k in REGISTRY[tool_name][1]["inputSchema"]["required"] if k not in group]


def _axial(files, dims):
    missing = _missing("fit_stack", dims)
    if missing:
        return {"status":"need_measurements", "missing":missing + ([] if "stack_mm" in dims else ["stack_mm"])}
    result = fit_stack(files, **dims)
    chosen = next((row for row in result["rows"] if row["spacer_mm"] == result["selected_mm"]), None)
    result["missing"] = ["stack_mm"] if "stack_mm" not in dims else []
    if chosen:
        result.update(chosen)
    return result


def _thermal(files, conditions):
    if conditions.get("kind") == "sealed":
        ignored = sorted(set(conditions) - {"kind", "power_w"})
        scope = "密闭壳不能用进出风能量平衡推算温升或芯片结温。需核实热源、接触热阻、导热路径、环境条件并实测。"
        if ignored:
            scope += "已忽略无关的通风参数，禁止用其他工况的数值代入。"
        return {"status":"not_applicable", "kind":"sealed", "power_w":conditions.get("power_w"),
                "ignored_fields":ignored, "missing":["sealed_test"], "required_m3h":None,
                "estimated_rise_k":None, "scope":scope}
    missing = _missing("check_cooling", conditions)
    if "kind" not in conditions:
        missing.insert(0,"kind")
    if missing:
        return {"status":"need_measurements", "missing":missing,
                "required_m3h":None, "estimated_rise_k":None,
                "rated_flow_m3h":conditions.get("rated_flow_m3h")}
    result = check_cooling(files, **{k:v for k,v in conditions.items() if k not in ("kind", "rated_flow_m3h")})
    result["rated_flow_m3h"] = conditions.get("rated_flow_m3h")
    result["missing"] = [] if "flow_m3h" in conditions else ["flow_m3h"]
    return result


@tool("review_retrofit", "旧壳换板、支点、隔套和通风综合检查。按已确认的安装基准对比新旧板，列出单个自由支点的各个独立试移档位，复核所有支点。缺项留空，勿补猜。按 relation 区分投影相交、相切和已分开但预留不足。只作试装候选。",
      {"board_id": BOARD, "before": BOARD,
       "aligned": {"type":"boolean","description":"已确认两版同原点、方向和安装基准才填 true。"},
       "support": {"type":"string","description":"允许移动的自由支点，例如 S1"},
       "direction": {"type":"string","enum":["right","left","up","down"],
                     "description":"正视板的右、左、上、下。各档均从原位出发。"},
       "shifts_mm": stock("指定的正位移档位 mm，最多20个。"),
       "max_shift_mm":quantity("只指定最大行程时按 0.05 mm 扫描并核上限，和 shifts_mm 二选一",.001,5),
       "stack":STACK, "cooling":COOLING}, ("board_id",))
def review_retrofit(files, board_id, before=None, aligned=False, support=None,
                    direction=None, shifts_mm=None, max_shift_mm=None, stack=None, cooling=None):
    from .mcp_review import review_plane, recommendations
    job = _open(files, board_id)
    change = None
    if before is not None:
        change = _compare_jobs(_open(files,before), job, before, board_id, aligned)
    plane = review_plane(job, support, direction, shifts_mm, max_shift_mm)
    axial = _axial(files, stack or {})
    thermal = _thermal(files, cooling or {})
    blockers = []
    if not plane["current_usable"] and not plane["candidate"]:
        blockers.append("plane_unresolved")
    if axial["status"] == "no_fit":
        blockers.append("no_spacer")
    if thermal["status"] == "short":
        blockers.append("airflow_short")
    missing = (["stack."+k for k in axial["missing"]] + ["cooling."+k for k in thermal["missing"]])
    if not plane["complete"]:
        missing.append("plane.coverage")
    if change and not aligned:
        missing.append("aligned")
    elif change:
        for key in ("outline","mounting_holes"):
            if change[key] != "沿用":
                missing.append("change."+key)
        if not change["same_support_settings"]:
            missing.append("change.support_settings")
    status = "blocked" if blockers else "need_measurements" if missing else "trial_only"
    return {"board_id":board_id, "fingerprint":job.plate.digest, "change":change,
            "plane":plane, "stack":axial, "cooling":thermal, "status":status,
            "next_steps":recommendations(plane, axial, thermal, missing),
            "blockers":blockers, "missing":missing, "production_ready":False,
            "scope":"分项预检。候选只供复量试装，须核焊点、锁紧、装配路径、实际温升。不能直接生产。"}


TRAVEL = {"type": "object", "additionalProperties": False,
          "description": "只填明确允许移动的自由支点。沿指定轴线每 0.05 mm 检查，包含原位和终点。",
          "properties": {"support": {"type": "string", "description": "如 S2"},
                         "direction": {"type": "string", "enum": ["right", "left", "up", "down", "all"],
                                       "description": "正面俯视，最后一项代表四条轴向。"},
                         "maximum_mm": quantity("最大行程 mm", .001, 5)},
          "required": ["support", "direction", "maximum_mm"]}


@tool("compare_installations", "比较少改动、留余量和散热片空间，另查功耗翻倍。自有记录默认锁定支点、只读板图。"
      "若用户同意沿用所选记录的尺寸和通风条件，传 use_saved_conditions=true。"
      "只有明确允许换片并确认其他元件高度，才传 other_height_mm。只读，不生成文件。",
      {"board_id": {"type": "string", "description": "demo 为完整假设例（S2 向下 4 mm、其他最高件 16.6 mm），"
                    "或 A、B、C、list_boards 返回的 local: 标识。"},
       "use_saved_conditions": {"type": "boolean", "description": "已确认使用当前记录卡尺和通风输入。"},
       "expected_snapshot": {"type": "string", "description": "继续同一问题时传上次的 snapshot，避免同名换版。"},
       "first_move": TRAVEL, "second_move": TRAVEL,
       "other_height_mm": quantity("当前散热组件最高，其他元件距板顶的最大高度 mm"),
       "sealed": {"type": "boolean", "description": "密闭壳设为 true，停止风量估算。"},
       "power_w": quantity("仅用于有通风记录的功率假设，维持原有效风量和允许温升", .01, 100000)},
      ("board_id",))
def compare_installations(files, board_id, use_saved_conditions=None, expected_snapshot=None,
                          first_move=None, second_move=None, other_height_mm=None,
                          sealed=False, power_w=None):
    from hashlib import sha256
    from .assembly_choices import demo_job, plan_job
    from .joint_plan import Travel
    from .plan_report import reasons
    from .reuse_sheet import job_bytes
    demo = board_id == "demo"
    job, moves, other = demo_job() if demo else (_open(files, board_id), (), None)
    pin = sha256(job_bytes(job)).hexdigest()
    if expected_snapshot is not None and pin != expected_snapshot:
        raise ValidationError("同名记录内容已经改变，请重新核对板图、工况和移动权限。")
    if second_move and not first_move:
        raise ValidationError("请先指定 first_move，再填写第二个支点。")
    if first_move:
        moves = tuple(Travel(m["support"], m["direction"], m["maximum_mm"])
                      for m in (first_move, second_move) if m)
    saved = demo if use_saved_conditions is None else use_saved_conditions
    if not saved:
        if power_w is not None or other_height_mm is not None:
            raise ValidationError("请先确认本次可使用记录中的尺寸与工况。")
        other = None
        job = replace(job, dims={}, installed="", thermal={})
    else:
        # Measurements and free-text notes do not belong in hypothetical alternatives.
        heat = {k: v for k, v in job.thermal.items() if k in ("watts", "rise", "flow")}
        if power_w is not None:
            if sealed or not heat.get("rise"):
                raise ValidationError("功率对照需要已有的通风温升条件，密闭盒请单独验证。")
            heat["watts"] = format(Decimal(str(power_w)), "f")
        if other_height_mm is not None:
            if not job.dims.get("stack"):
                raise ValidationError("要换片请先在合榫记录原组件总高、固定高度和库存。")
            other = format(Decimal(str(other_height_mm)), "f")
        job = replace(job, thermal=heat)
    result = plan_job(job, moves, other_height=other, sealed=sealed)
    scope = ("演示数据，尺寸与工况均为假设。" if demo else "输入为预检快照。")
    result.update(board_id=board_id, snapshot=pin, used_saved_conditions=saved, files_written=False,
                  next_steps=reasons(result) or ["在桌面校对孔位、局部障碍与闭盖，断电试装后另测温升。"],
                  scope=scope + "只读计算。高度仅表示空间，风量不代表结温。未验证实物，不可据此生产。")
    return result
