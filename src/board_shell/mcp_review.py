"""只读试移。以指定档位复核全部支点，平面判据与桌面版一致。"""
from dataclasses import replace

from .core import ValidationError
from .rear_map import evaluate, probe

DIRECTIONS = {"right": (1, 0), "left": (-1, 0), "up": (0, 1), "down": (0, -1)}


def plane_row(spot, check, reserve):
    gap = None if check.nearest == "未配对安装孔" else round(check.gap, 3)
    if gap is None:
        relation = "unpaired"
    elif check.gap < -1e-10:
        relation = "overlap"
    elif check.gap <= 1e-10:
        relation = "touching"
    else:
        relation = "separated" if check.clear else "separated_below_reserve"
    row = {"support": spot.ref, "nearest": check.nearest, "gap_mm": gap,
           "calculated_gap_mm": None if gap is None else round(check.gap, 9),
           "reserve_margin_mm": None if gap is None else round(check.gap - reserve, 9),
           "relation": relation, "projection_clear": check.clear, "pending": len(check.pending)}
    if gap is not None and gap >= reserve and not check.clear:
        if relation == "separated_below_reserve":
            row["note"] = (f"平面投影已分开、未接触。净距取整后看似达标，按原值距预留还差 "
                           f"{reserve - check.gap:.9f} mm。该差值仅说明计算精度，不能据此放行。")
        elif relation == "touching":
            row["note"] = "平面投影相切，需留正间隙。"
        else:
            row["note"] = "取整掩盖了平面投影重叠，需留正间隙。"
    return row


def _first_position(job, index, dx, dy, maximum):
    """Scan the allowed direction on the desktop 0.05 mm grid, including the exact endpoint."""
    spot = job.spots[index]
    others = tuple((s.x, s.y, s.d, s.ref) for i,s in enumerate(job.spots) if i != index)
    for step in range(1, 101):
        shift = min(step / 20, maximum)
        check = probe(job.plate, round(spot.x + dx*shift,9), round(spot.y + dy*shift,9),
                      spot.d, job.offset, job.extra, others=others)
        if check.usable or shift >= maximum:
            return [shift]
    raise ValidationError("自动试移范围最多 5 mm。")


def review_plane(job, support, direction, shifts, maximum):
    board, spots = job.plate, job.spots
    if not board or not spots:
        raise ValidationError("缺少板图或支点，请先在合榫中完成板背预检。")
    initial = evaluate(board, spots, job.offset, job.extra)
    rows = [plane_row(s, c, job.extra) for s, c in zip(spots, initial)]
    trials = []
    if support is not None or direction is not None or shifts is not None or maximum is not None:
        if (shifts is None) == (maximum is None) or direction not in DIRECTIONS or not support:
            raise ValidationError("需指定 support 和 direction，位移档位 shifts_mm 和最大行程 max_shift_mm 二选一。")
        idx = next((i for i, spot in enumerate(spots) if spot.ref == support), None)
        if idx is None or spots[idx].mounted:
            raise ValidationError("试移只能指定已有的自由支点。与安装孔同心的支点不可试移。")
        dx, dy = DIRECTIONS[direction]
        current = spots[idx]
        if maximum is not None:
            shifts = _first_position(job, idx, dx, dy, maximum)
        for shift in sorted(set(shifts)):
            new = replace(current, x=round(current.x+dx*shift,9), y=round(current.y+dy*shift,9))
            moved = spots[:idx] + (new,) + spots[idx+1:]
            checks = evaluate(board, moved, job.offset, job.extra)
            blocked = [s.ref for s, c in zip(moved, checks) if not c.usable]
            row = plane_row(new, checks[idx], job.extra)
            trials.append(dict(row, shift_mm=shift, usable=not blocked, unresolved=blocked))
    usable = all(c.usable for c in initial)
    candidate = None if usable else next((v for v in trials if v["usable"]), None)
    return {"reserve_mm": job.extra, "radial_error_mm": job.offset, "complete": board.complete,
            "current": rows, "current_usable": usable, "direction": direction,
            "step_mm": 0.05 if maximum is not None else None, "max_shift_mm": maximum,
            "trials": trials, "candidate": candidate, "notes": list(board.notes[:3])}


def recommendations(plane, axial, thermal, missing):
    steps = []
    if "plane.coverage" in missing:
        steps.append("板背数据未覆盖全部障碍，按资料说明补核生产包中的阻焊开窗、焊锡和底面贴片，再复测。")
    if "aligned" in missing:
        steps.append("请确认两板的原点、正视方向和装配基准，再判断原壳能否沿用。")
    if "change.outline" in missing:
        steps.append("板框有变化，核实新轮廓与壳内边界、筋位和插接口。")
    if "change.mounting_holes" in missing:
        steps.append("候选安装孔有差异或未读全，核准实际安装孔和固定方式。")
    if "change.support_settings" in missing:
        steps.append("两版支点或预留条件不同，用同一组支点及偏差复测再判断差异原因。")
    if plane["candidate"]:
        row = plane["candidate"]
        label = {"right":"右", "left":"左", "up":"上", "down":"下"}[plane["direction"]]
        steps.append(f"{row['support']} 从原位向{label}移 {row['shift_mm']:g} mm 是所试档位中最小的可用投影候选。复量后先试装。")
    elif not plane["current_usable"]:
        if plane["trials"]:
            refs = sorted({ref for row in plane["trials"] for ref in row["unresolved"]})
            where = "各候选仍有未解决的支点"
        else:
            refs = [row["support"] for row in plane["current"]
                    if not row["projection_clear"] or row["pending"]]
            where = "原位需复核的支点"
        steps.append(f"{where} {'、'.join(refs)}。核对同心孔、净距和允许调整的方向或行程。")
    if axial["status"] == "no_fit":
        steps.append("本组库存没有可选隔套，复核隔套高度、上盖空间和板背突出。")
    elif axial["missing"]:
        steps.append("补测壳内、板上、板背尺寸和偏差，核对预留和隔套库存。")
    elif axial.get("selected_mm") is not None:
        steps.append(f"轴向可先试 {axial['selected_mm']:g} mm 隔套，量板背与上盖的实际间隙。")
    if thermal["status"] == "not_applicable":
        steps.append("密闭盒要核对器件至外壳的导热路径、触面和环境条件，额定负载下实测温升。")
    elif thermal["status"] == "short":
        steps.append("装机有效风量不足。调整风道或降功耗，重新测风量及温升。")
    elif thermal.get("rated_flow_m3h") is not None and "flow_m3h" in thermal["missing"]:
        steps.append("风扇标称风量不能代替装机有效风量，请在装机状态复测。")
    elif thermal["missing"]:
        steps.append("补充壳体通风形式、总发热量、允许空气温升和装机有效风量中的缺项。")
    else:
        steps.append("在实际负载下测进出风温升和器件温度，空气温升不能代替结温。")
    return steps
