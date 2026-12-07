"""装窑与烧成曲线计算引擎（纯标准库，无第三方依赖）。

领域约定
========
窑位温差（定数）
    - 层间温差：底层 +20 / 中层 0 / 顶层 -16（℃，相对中层中位测点）
    - 火口温差：近火口行 +12 / 中行 0 / 远火口行 -8
    - 高件（高度 >= 28cm）：自身有效温降 25℃（上部热流受阻），
      并封堵正上方同列同行窑位（棚板间距 34cm，几何硬约束）。

气氛
    青釉/钧釉需还原，结晶釉/白釉需氧化。一窑只能走一条曲线，
    按两阵营货值总和对决，高者胜；同值时还原方胜（青釉在氧化气氛下
    整窑报废风险高于结晶釉在还原气氛下的损失）。

时间预算
    高温段（900℃ 以上）总预算 = 280min + 0.20 × 还原爬坡分钟数，
    保温时间 = 预算 - 已用爬坡时间，钳制在 30~120min。
    还原段拉得越长，保温被挤得越多；设定温偏高时保温会跌破下限并告警。
"""
from __future__ import annotations

from dataclasses import dataclass

# ---------------- 窑炉与工艺常量 ----------------

LAYERS = 3                      # 棚板层数
COLS = 3                        # 每层列数
ROWS = 3                        # 每层行数（row=0 为近火口侧）
SLOTS_PER_LAYER = COLS * ROWS

SHELF_CAPACITY_KG = 15.0        # 每层棚板承重上限（kg，硬约束）
SHELF_SPACING_CM = 34.0         # 棚板垂直间距
TALL_THRESHOLD_CM = 28.0        # 高件判定阈值
TALL_TEMP_PENALTY = 25.0        # 高件自身有效温降（℃）

LAYER_OFFSETS = [20, 0, -16]    # 层温差（定数）
ROW_OFFSETS = [12, 0, -8]       # 近火口温差（定数）

SETPOINT_MIN, SETPOINT_MAX = 1240, 1340
REFERENCE_TEMP = 1290           # 同货值覆盖时向参考温区靠拢
SOAK_MIN, SOAK_MAX = 30.0, 120.0

# 升温/降温速率（℃/min）与各段基准时长（min）
RATE_LOW_HEAT = 300 / 90        # 0→300℃，90min
RATE_BINDER = 600 / 150         # 300→900℃，150min
RATE_HIGH_OXID = 2.2            # 氧化窑 900→目标
RATE_TO_REDUCTION = 2.0         # 还原窑 900→1050
RATE_REDUCTION = 1.2            # 还原窑 1050→目标
RATE_COOL_FAST = 1.5            # 目标→1000
RATE_COOL_MID = 2.0             # 1000→700
RATE_COOL_SLOW = 1.2            # 700→200
REDUCTION_START_TEMP = 1050
HIGH_TEMP_BASE_BUDGET = 280.0   # 900℃ 以上基础预算
REDUCTION_BUDGET_FACTOR = 0.20  # 每 1min 还原爬坡追加的预算

ATM_LABEL = {
    "reduction": "还原",
    "oxidation": "氧化",
    "neutral": "中性",
    "oxid": "氧化",
}

# ---------------- 釉种与坯件（自造样品） ----------------

GLAZES = {
    "celadon": {
        "name": "青釉", "atm": "reduction",
        "tmin": 1280, "tmax": 1310,
    },
    "jun": {
        "name": "钧釉", "atm": "reduction",
        "tmin": 1270, "tmax": 1300,
    },
    "crystalline": {
        "name": "结晶釉", "atm": "oxidation",
        "tmin": 1290, "tmax": 1320,
    },
    "white": {
        "name": "白釉", "atm": "oxidation",
        "tmin": 1260, "tmax": 1300,
    },
}

PIECES = [
    {"id": "p01", "name": "青釉梅瓶",   "glaze": "celadon",     "weight": 2.8, "height": 32, "value": 1800},
    {"id": "p02", "name": "青釉茶碗",   "glaze": "celadon",     "weight": 0.9, "height": 8,  "value": 420},
    {"id": "p03", "name": "青釉盖罐",   "glaze": "celadon",     "weight": 1.6, "height": 22, "value": 760},
    {"id": "p04", "name": "钧釉花盆",   "glaze": "jun",         "weight": 3.4, "height": 26, "value": 2100},
    {"id": "p05", "name": "钧釉盏",     "glaze": "jun",         "weight": 0.7, "height": 7,  "value": 380},
    {"id": "p06", "name": "钧釉笔筒",   "glaze": "jun",         "weight": 1.2, "height": 18, "value": 650},
    {"id": "p07", "name": "结晶釉大瓶", "glaze": "crystalline", "weight": 4.2, "height": 41, "value": 3600},
    {"id": "p08", "name": "结晶釉花插", "glaze": "crystalline", "weight": 2.1, "height": 30, "value": 1500},
    {"id": "p09", "name": "结晶釉茶盘", "glaze": "crystalline", "weight": 2.6, "height": 6,  "value": 980},
    {"id": "p10", "name": "白釉餐具组", "glaze": "white",       "weight": 3.8, "height": 12, "value": 1100},
    {"id": "p11", "name": "白釉香炉",   "glaze": "white",       "weight": 1.1, "height": 16, "value": 520},
    {"id": "p12", "name": "白釉水盂",   "glaze": "white",       "weight": 0.6, "height": 9,  "value": 260},
]

POLICY_RULES = [
    "硬约束优先：棚板承重 15kg/层、窑位唯一、高件封堵上层同位，违反则不出曲线。",
    "气氛按货值对决：还原阵营（青釉/钧釉）与氧化阵营（结晶釉/白釉）各算货值总和，高者赢得本窑气氛，同值时还原方胜。",
    "一条曲线一个设定温：按货值加权扫描 1240–1340℃，覆盖货值最大的温度为设定值，覆盖不到的坯件逐个报偏差。",
    "还原段拉长会挤占保温：高温段预算 280min + 0.2×还原爬坡时长，保温钳制 30–120min，超预算明确告警。",
    "高件（≥28cm）上部热流受阻，有效温降 25℃，摆位时需主动找偏热窑位补偿。",
]


@dataclass
class Placement:
    piece_id: str
    layer: int
    col: int
    row: int


# ---------------- 基础工具 ----------------

def _piece_index() -> dict:
    return {p["id"]: p for p in PIECES}


def _slot_offset(layer: int, row: int) -> int:
    """窑位相对中位测点的温差（定数）。正数=偏热。"""
    return LAYER_OFFSETS[layer] + ROW_OFFSETS[row]


def _is_tall(piece: dict) -> bool:
    return piece["height"] >= TALL_THRESHOLD_CM


def config_payload() -> dict:
    """前端初始化所需的全部静态数据。"""
    return {
        "kiln": {
            "layers": LAYERS,
            "cols": COLS,
            "rows": ROWS,
            "shelfCapacityKg": SHELF_CAPACITY_KG,
            "shelfSpacingCm": SHELF_SPACING_CM,
            "tallThresholdCm": TALL_THRESHOLD_CM,
            "tallTempPenalty": TALL_TEMP_PENALTY,
            "layerOffsets": LAYER_OFFSETS,
            "rowOffsets": ROW_OFFSETS,
        },
        "glazes": GLAZES,
        "pieces": PIECES,
        "policyRules": POLICY_RULES,
    }


# ---------------- 摆位校验 ----------------

def _parse_placements(raw: list) -> tuple[list[Placement], list[str]]:
    errors: list[str] = []
    parsed: list[Placement] = []
    seen_piece: set[str] = set()
    seen_slot: set[tuple] = set()
    known = _piece_index()

    for i, item in enumerate(raw or []):
        try:
            pid = str(item["pieceId"])
            layer, col, row = int(item["layer"]), int(item["col"]), int(item["row"])
        except (KeyError, TypeError, ValueError):
            errors.append(f"第 {i + 1} 条摆位数据格式不完整：{item!r}")
            continue
        if pid not in known:
            errors.append(f"未知坯件编号：{pid}")
            continue
        if pid in seen_piece:
            errors.append(f"《{known[pid]['name']}》被重复摆放")
            continue
        if not (0 <= layer < LAYERS and 0 <= col < COLS and 0 <= row < ROWS):
            errors.append(f"《{known[pid]['name']}》窑位越界（{layer},{col},{row}）")
            continue
        slot = (layer, col, row)
        if slot in seen_slot:
            errors.append(f"窑位 {layer + 1}层{col + 1}列{row + 1}行 上摆了多件坯体")
            continue
        seen_piece.add(pid)
        seen_slot.add(slot)
        parsed.append(Placement(pid, layer, col, row))
    return parsed, errors


def _blocked_slots(placements: list[Placement]) -> set[tuple]:
    """高件正上方同位窑位视为封堵。"""
    blocked: set[tuple] = set()
    for pl in placements:
        piece = _piece_index()[pl.piece_id]
        if _is_tall(piece) and pl.layer < LAYERS - 1:
            blocked.add((pl.layer + 1, pl.col, pl.row))
    return blocked


def validate_placements(raw: list) -> tuple[list[Placement], list[str], dict[int, float], set[tuple]]:
    placements, errors = _parse_placements(raw)
    pieces = _piece_index()

    # 承重
    layer_weight: dict[int, float] = {l: 0.0 for l in range(LAYERS)}
    for pl in placements:
        layer_weight[pl.layer] += pieces[pl.piece_id]["weight"]
    for layer, w in sorted(layer_weight.items()):
        if w > SHELF_CAPACITY_KG + 1e-9:
            errors.append(
                f"第 {layer + 1} 层棚板承重 {w:.1f}kg 超过上限 {SHELF_CAPACITY_KG:.0f}kg"
            )

    # 高件封堵
    blocked = _blocked_slots(placements)
    for pl in placements:
        if (pl.layer, pl.col, pl.row) in blocked:
            name = pieces[pl.piece_id]["name"]
            errors.append(
                f"《{name}》所在 {pl.layer + 1} 层窑位被下层高件封堵，热流不通，禁止摆放"
            )
    return placements, errors, layer_weight, blocked


# ---------------- 设定温度：货值加权温区覆盖 ----------------

def _choose_setpoint(details: list[dict]) -> tuple[int, list[dict]]:
    """在 1240–1340℃ 逐度扫描，取覆盖货值最大的设定值。

    细节：每个坯件的有效温区 = 釉种温区 - 窑位偏移（偏移为正表示该位偏热，
    需要更低的设定值即可达到同样的有效温度）。
    """
    best_t, best_score, best_tie = SETPOINT_MIN, -1, None
    for t in range(SETPOINT_MIN, SETPOINT_MAX + 1):
        score = 0
        for d in details:
            if d["effLo"] <= t <= d["effHi"]:
                score += d["value"]
        tie = abs(t - REFERENCE_TEMP)
        if score > best_score or (score == best_score and tie < best_tie):
            best_t, best_score, best_tie = t, score, tie

    for d in details:
        if d["effLo"] <= best_t <= d["effHi"]:
            d["covered"] = True
            d["deviation"] = 0
        else:
            d["covered"] = False
            d["deviation"] = min(abs(best_t - d["effLo"]), abs(best_t - d["effHi"]))
    return best_t, details


# ---------------- 气氛对决 ----------------

def _choose_atmosphere(placements: list[Placement]) -> dict:
    pieces = _piece_index()
    value_by_atm = {"reduction": 0, "oxidation": 0}
    pieces_by_atm: dict[str, list[str]] = {"reduction": [], "oxidation": []}
    for pl in placements:
        p = pieces[pl.piece_id]
        atm = GLAZES[p["glaze"]]["atm"]
        value_by_atm[atm] += p["value"]
        pieces_by_atm[atm].append(pl.piece_id)

    red, oxd = value_by_atm["reduction"], value_by_atm["oxidation"]
    if red >= oxd and red > 0:
        winner = "reduction"
        reason = f"还原阵营货值 ¥{red} ≥ 氧化阵营货值 ¥{oxd}"
        if red == oxd:
            reason += "，同值按规则判还原胜（青釉错气氛报废风险更高）"
    else:
        winner = "oxidation"
        reason = f"氧化阵营货值 ¥{oxd} > 还原阵营货值 ¥{red}"
    return {
        "winner": winner,
        "winnerLabel": ATM_LABEL[winner],
        "reductionValue": red,
        "oxidationValue": oxd,
        "reason": reason,
        "reductionPieceIds": pieces_by_atm["reduction"],
        "oxidationPieceIds": pieces_by_atm["oxidation"],
    }


# ---------------- 曲线构建 ----------------

def _add_segment(segments, points, name, t0, t1, temp0, temp1, atm, note):
    segments.append({
        "name": name,
        "fromMin": round(t0, 1), "toMin": round(t1, 1),
        "fromTemp": temp0, "toTemp": temp1,
        "atm": atm, "note": note,
    })
    # 点列按时间去重；温度变化的段（如保温→冷却）起点必须显式落一个点
    if not points or points[-1]["min"] != round(t0, 1):
        points.append({"min": round(t0, 1), "temp": temp0, "atm": atm})
    points.append({"min": round(t1, 1), "temp": temp1, "atm": atm})


def _build_curve(setpoint: int, winner: str) -> tuple[list[dict], list[dict], dict]:
    points: list[dict] = []
    segments: list[dict] = []
    warnings: list[str] = []
    t = 0.0

    # 1) 低温排水 0→300℃，90min
    _add_segment(segments, points, "低温排水", t, t + 90, 0, 300, "oxid",
                 "升温 3.3℃/min，缓慢排残水，防炸裂")
    t += 90

    # 2) 氧化分解 300→900℃，150min（无论何种釉，此段都走氧化）
    _add_segment(segments, points, "氧化分解", t, t + 150, 300, 900, "oxid",
                 "升温 4℃/min，有机物与碳素烧尽")
    t += 150

    soak_warn = None
    if winner == "reduction":
        # 3a) 900→1050 氧化爬坡
        d1 = (REDUCTION_START_TEMP - 900) / RATE_TO_REDUCTION
        _add_segment(segments, points, "还原前升温", t, t + d1, 900,
                     REDUCTION_START_TEMP, "oxid", "升温 2.0℃/min，进入还原前蓄热")
        t += d1
        # 3b) 1050→设定值 还原爬坡
        d_red = (setpoint - REDUCTION_START_TEMP) / RATE_REDUCTION
        _add_segment(segments, points, "强还原段", t, t + d_red,
                     REDUCTION_START_TEMP, setpoint, "reduction",
                     "升温 1.2℃/min，关闸板投还原物，青釉/钧釉呈色关键段")
        t += d_red
        budget = HIGH_TEMP_BASE_BUDGET + REDUCTION_BUDGET_FACTOR * d_red
        used = d1 + d_red
        raw_soak = budget - used
        if raw_soak < SOAK_MIN:
            soak_warn = (f"还原段用时 {d_red:.0f}min，按预算保温仅剩 {raw_soak:.0f}min，"
                         f"已压到下限 {SOAK_MIN:.0f}min，高温段总时长超预算 {SOAK_MIN - raw_soak:.0f}min")
        soak = min(max(raw_soak, SOAK_MIN), SOAK_MAX)
        # 3c) 高火保温（中性，保还原成果又防积碳）
        _add_segment(segments, points, "高火保温", t, t + soak, setpoint, setpoint,
                     "neutral", f"保温 {soak:.0f}min，中性气氛稳温均热")
        t += soak
    else:
        # 3') 900→设定值 全程氧化
        d_ox = (setpoint - 900) / RATE_HIGH_OXID
        _add_segment(segments, points, "氧化高温段", t, t + d_ox, 900, setpoint, "oxid",
                     "升温 2.2℃/min，全程氧化，结晶釉晶花生长条件段")
        t += d_ox
        budget = HIGH_TEMP_BASE_BUDGET
        raw_soak = budget - d_ox
        if raw_soak < SOAK_MIN:
            soak_warn = (f"氧化爬坡 {d_ox:.0f}min 后保温预算不足，已压到下限 {SOAK_MIN:.0f}min")
        soak = min(max(raw_soak, SOAK_MIN), SOAK_MAX)
        _add_segment(segments, points, "高火保温", t, t + soak, setpoint, setpoint,
                     "oxid", f"保温 {soak:.0f}min，氧化保温利于结晶析出与白釉玻化")
        t += soak

    if soak_warn:
        warnings.append(soak_warn)

    # 4) 冷却三段
    d = (setpoint - 1000) / RATE_COOL_FAST
    _add_segment(segments, points, "高温慢冷", t, t + d, setpoint, 1000, "neutral",
                 "降温 1.5℃/min，防惊裂、防釉面失透")
    t += d
    d = 300 / RATE_COOL_MID
    _add_segment(segments, points, "强制冷却", t, t + d, 1000, 700, "oxid",
                 "降温 2.0℃/min，开闸板换热（结晶釉此段控晶型）")
    t += d
    d = 500 / RATE_COOL_SLOW
    _add_segment(segments, points, "低温缓冷", t, t + d, 700, 200, "oxid",
                 "降温 1.2℃/min，缓冷至可开窑温度")
    t += d

    meta = {
        "totalMin": round(t, 1),
        "soakMin": round(soak, 1),
        "highTempBudgetMin": round(budget, 1),
    }
    return points, segments, {"meta": meta, "warnings": warnings}


# ---------------- 主入口 ----------------

def evaluate_kiln(raw_placements: list) -> dict:
    placements, errors, layer_weight, blocked = validate_placements(raw_placements)
    if errors:
        return {"ok": False, "errors": errors, "warnings": []}

    pieces = _piece_index()
    if not placements:
        return {"ok": False, "errors": ["窑内为空：先把坯件摆到棚板上再排曲线"], "warnings": []}

    warnings: list[dict] = []

    # 每件坯的窑位有效温区
    details: list[dict] = []
    for pl in placements:
        p = pieces[pl.piece_id]
        glaze = GLAZES[p["glaze"]]
        tall = _is_tall(p)
        penalty = TALL_TEMP_PENALTY if tall else 0
        offset = _slot_offset(pl.layer, pl.row) - penalty
        details.append({
            "pieceId": p["id"],
            "name": p["name"],
            "glaze": p["glaze"],
            "glazeName": glaze["name"],
            "layer": pl.layer, "col": pl.col, "row": pl.row,
            "weight": p["weight"], "height": p["height"], "value": p["value"],
            "tall": tall,
            "slotOffset": _slot_offset(pl.layer, pl.row),
            "tallPenalty": penalty,
            "effectiveOffset": offset,
            "effLo": glaze["tmin"] - offset,
            "effHi": glaze["tmax"] - offset,
            "neededAtm": glaze["atm"],
        })
        if tall:
            warnings.append({
                "level": "warn",
                "text": f"《{p['name']}》为高件（{p['height']}cm），上部热流受阻有效温降 "
                        f"{TALL_TEMP_PENALTY:.0f}℃，且封堵 {pl.layer + 2} 层同位窑位",
            })

    setpoint, details = _choose_setpoint(details)
    total_value = sum(d["value"] for d in details)
    covered_value = sum(d["value"] for d in details if d["covered"])

    for d in details:
        if not d["covered"]:
            warnings.append({
                "level": "warn",
                "text": f"《{d['name']}》有效温区 [{d['effLo']}, {d['effHi']}] 不含设定值 "
                        f"{setpoint}℃，偏差 {d['deviation']}℃，建议换窑位或接受色差/欠烧风险",
            })

    atmosphere = _choose_atmosphere(placements)
    winner = atmosphere["winner"]
    loser = "oxidation" if winner == "reduction" else "reduction"
    loser_ids = atmosphere[f"{loser}PieceIds"]
    loser_value = atmosphere[f"{loser}Value"]
    if loser_ids:
        names = "、".join(f"《{pieces[i]['name']}》" for i in loser_ids)
        warnings.append({
            "level": "warn",
            "text": f"气氛让步：{names} 需{ATM_LABEL[loser]}气氛，本窑按货值取舍走"
                    f"{ATM_LABEL[winner]}气氛，涉及货值 ¥{loser_value}，呈色风险由货主承担",
        })

    points, segments, curve_info = _build_curve(setpoint, winner)
    for w in curve_info["warnings"]:
        warnings.append({"level": "warn", "text": w})

    for layer in range(LAYERS):
        if layer_weight[layer] == 0:
            warnings.append({"level": "info", "text": f"第 {layer + 1} 层棚板空置"})

    return {
        "ok": True,
        "errors": [],
        "warnings": warnings,
        "setpoint": setpoint,
        "atmosphere": atmosphere,
        "curve": {
            "points": points,
            "segments": segments,
            "totalMin": curve_info["meta"]["totalMin"],
            "soakMin": curve_info["meta"]["soakMin"],
            "highTempBudgetMin": curve_info["meta"]["highTempBudgetMin"],
        },
        "stats": {
            "pieceCount": len(placements),
            "totalValue": total_value,
            "coveredValue": covered_value,
            "coverageRatio": round(covered_value / total_value, 3),
            "layerWeightKg": {str(k): round(v, 1) for k, v in layer_weight.items()},
        },
        "placementDetails": details,
        "blockedSlots": [list(s) for s in sorted(blocked)],
    }
