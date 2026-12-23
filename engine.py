"""個人三餐外食/自備評估系統：計算引擎。

這個模組只放純 Python 計算邏輯與判斷規則，不含任何 Streamlit 程式碼，
方便單獨測試，也方便日後換成其他介面。

結算單位一律為「每週」，結果拆成三個帳戶：
- 現金流帳戶：自煮比全外食省下多少錢
- 時間機會成本帳戶：多花的廚房時間，用目前工作時薪換算後值不值得
- 健康營養帳戶：每日熱量與三大宏量營養素（蛋白質／碳水／脂肪）是否達標
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Optional

# ---------------------------------------------------------------------------
# 常數基準表
# ---------------------------------------------------------------------------

#: 頁尾資訊
AUTHOR = "林冠穎"
GITHUB_URL = "https://github.com/GuanYingLin/meals-eatout-vs-prep"
DATA_UPDATED = "2026-12-06"  # 營養公式、基本工資等基準的整理日（原文尚未逐條查證）
DISCLAIMER = "本工具為個人三餐試算，營養數值為粗估，不構成醫療、營養或財務建議。"

#: 2026 年台灣基本工資時薪（元），作為工作時薪的參考下限
MIN_HOURLY_WAGE_2026 = 196

#: 每週餐數結構：早、午、晚各 7 餐
DAYS_PER_WEEK = 7
MEALS_PER_SLOT = 7
MEALS_PER_WEEK = 21

#: 熱量換算（Atwater 係數，kcal/g）
KCAL_PER_G = {"protein": 4, "carbs": 4, "fat": 9}

# --- FITT 運動基準 ---------------------------------------------------------

#: 運動強度選項
INTENSITIES = {"low": "低（可輕鬆說話）", "moderate": "中（會喘但能說短句）", "high": "高（只能說幾個字）"}

#: 運動類型 × 強度 → MET 值（Compendium of Physical Activities，Ainsworth 等，2011／2024 更新版）
EXERCISE_TYPES = {
    "resistance": {"label": "重量訓練（健身房、徒手肌力）",
                   "met": {"low": 3.5, "moderate": 5.0, "high": 6.0}},
    "aerobic": {"label": "有氧耐力（快走、慢跑、騎車、游泳）",
                "met": {"low": 4.0, "moderate": 7.0, "high": 9.8}},
    "sports": {"label": "球類／混合運動（籃球、羽球、登山）",
               "met": {"low": 4.0, "moderate": 6.0, "high": 8.0}},
    "hiit": {"label": "高強度間歇／循環訓練（HIIT）",
             "met": {"low": 5.0, "moderate": 8.0, "high": 10.0}},
}

#: 非運動日常活動（含食物熱效應）的基礎係數：TDEE = BMR × 1.2 + 平均每日運動消耗
BASE_ACTIVITY_FACTOR = 1.2

# --- 三大宏量營養素基準 ----------------------------------------------------

#: 蛋白質（g/kg 體重）
PROTEIN_G_PER_KG_ACTIVE = (1.6, 2.0)     # ISSN 立場聲明（Jäger 等，2017）；Morton 等 2018 統合分析 1.6 g/kg
PROTEIN_G_PER_KG_SEDENTARY = (1.1, 1.6)  # 國健署 DRIs 第八版成人建議量約 1.1 g/kg

#: 碳水化合物（g/kg 體重），依訓練負荷分級（ACSM／AND／DC 2016 聯合立場聲明，Thomas 等）
CARB_G_PER_KG = {
    "light": (3.0, 5.0),     # 低強度或每日平均 < 60 分鐘
    "moderate": (5.0, 7.0),  # 中等強度、每日平均約 1 小時
    "high": (6.0, 10.0),     # 高強度、每日平均 1–3 小時
}
#: 不運動者：碳水占總熱量 50–60%（國健署 DRIs 巨量營養素分配範圍）
CARB_ENERGY_SHARE_SEDENTARY = (0.50, 0.60)

#: 脂肪占攝取熱量比例：ACSM 2016 建議 20–35%（國健署 DRIs 20–30%）
FAT_ENERGY_SHARE = (0.20, 0.35)

#: 各類餐點每餐三大營養素參考值（作者範例採用；熱量由 4/4/9 換算）
MEAL_MACRO_DEFAULTS = {
    "breakfast": {"protein": 30.0, "carbs": 40.0, "fat": 8.0,
                  "label": "自煮早餐", "example": "乳清 1 匙 + 香蕉 + 燕麥少量 + 黑咖啡"},
    "main": {"protein": 45.0, "carbs": 75.0, "fat": 16.0,
             "label": "自煮正餐", "example": "雞胸或魚約 180 g + 白飯 1 碗 + 深綠色蔬菜 + 1 匙油"},
    "eatout": {"protein": 28.0, "carbs": 95.0, "fat": 28.0,
               "label": "外食餐", "example": "便當或麵食（150 元級距）"},
}

#: 防呆提醒門檻
PROTEIN_G_PER_SERVING = 25           # 1 匙乳清或 100 g 雞胸約含的蛋白質（粗估）
WASTE_WARNING_THRESHOLD = 0.25       # 食材損耗率超過 25% 警告
ASSEMBLY_MINUTES_WARNING = 30.0      # 平日單餐組裝清洗超過 30 分鐘警告


def macro_kcal(protein: float, carbs: float, fat: float) -> float:
    """三大營養素換算熱量：蛋白質×4 + 碳水×4 + 脂肪×9。"""
    return protein * KCAL_PER_G["protein"] + carbs * KCAL_PER_G["carbs"] + fat * KCAL_PER_G["fat"]


# ---------------------------------------------------------------------------
# 資料結構
# ---------------------------------------------------------------------------

class Sex(str, Enum):
    MALE = "male"
    FEMALE = "female"


@dataclass
class UserPlan:
    """使用者輸入參數。所有金額單位為新台幣元，時間單位如欄位名稱所示。"""

    # A. 生理與運動基準（FITT）；性別／年齡／身高／體重任一缺漏就不評估健康帳戶
    sex: Optional[str] = None            # "male" / "female"
    age: Optional[float] = None          # 歲
    height_cm: Optional[float] = None
    weight_kg: Optional[float] = None
    exercise_frequency: int = 0          # F：每週運動次數
    exercise_intensity: str = "moderate" # I：low / moderate / high
    exercise_minutes: float = 0.0        # T：單次運動分鐘
    exercise_type: str = "resistance"    # T：resistance / aerobic / sports / hiit

    # B-1. 每週餐數分配（早／午／晚各 7 餐，剩下的自動算外食）
    self_breakfasts: int = 7
    self_lunches: int = 0
    self_dinners: int = 7

    # B-2. 外食 vs 自煮費用
    eatout_price: float = 150.0          # ① 外食平均單餐餐費
    cook_cost_per_meal: float = 65.0     # ② 自煮平均單餐食材費
    waste_rate: float = 0.05             # ② 食材浪費／損耗率

    # C. 每週廚房工時與外食排隊時間
    weekend_prep_hours: float = 2.5      # 週末集中備餐／烹飪
    assembly_minutes: float = 8.0        # 平日每餐加熱、裝盤、清洗
    eatout_queue_minutes: float = 12.0   # 外食每餐排隊＋通勤

    # D. 時間價值與每餐三大宏量營養素
    hourly_wage: float = 300.0           # 個人目前工作時薪（估算）
    include_health_premium: bool = True
    nutrition_premium: float = 30.0

    breakfast_protein: float = MEAL_MACRO_DEFAULTS["breakfast"]["protein"]
    breakfast_carbs: float = MEAL_MACRO_DEFAULTS["breakfast"]["carbs"]
    breakfast_fat: float = MEAL_MACRO_DEFAULTS["breakfast"]["fat"]
    main_protein: float = MEAL_MACRO_DEFAULTS["main"]["protein"]
    main_carbs: float = MEAL_MACRO_DEFAULTS["main"]["carbs"]
    main_fat: float = MEAL_MACRO_DEFAULTS["main"]["fat"]
    eatout_protein: float = MEAL_MACRO_DEFAULTS["eatout"]["protein"]
    eatout_carbs: float = MEAL_MACRO_DEFAULTS["eatout"]["carbs"]
    eatout_fat: float = MEAL_MACRO_DEFAULTS["eatout"]["fat"]

    # 衍生值
    @property
    def self_meals(self) -> int:
        return self.self_breakfasts + self.self_lunches + self.self_dinners

    @property
    def eatout_meals(self) -> int:
        return max(MEALS_PER_WEEK - self.self_meals, 0)


MACRO_FIELDS = [f"{m}_{k}" for m in ("breakfast", "main", "eatout") for k in ("protein", "carbs", "fat")]


def _nonneg(x: Optional[float]) -> float:
    """把 None、NaN、負數、非數字一律轉成 0。"""
    if x is None:
        return 0.0
    try:
        x = float(x)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(x) or x < 0:
        return 0.0
    return x


def normalize_plan(plan: UserPlan) -> tuple[UserPlan, list[str]]:
    """清理輸入：負數歸零、比率夾在合理範圍、每個餐別最多 7 餐、選項值不合法時改回預設。

    回傳 (清理後的 plan, 調整說明清單)。
    """
    notes: list[str] = []

    def _slot(name: str, value) -> int:
        n = int(_nonneg(value))
        if n > MEALS_PER_SLOT:
            notes.append(f"自煮{name}數 {n} 超過每週 {MEALS_PER_SLOT} 餐，已調整為 {MEALS_PER_SLOT} 餐。")
            n = MEALS_PER_SLOT
        return n

    waste = _nonneg(plan.waste_rate)
    if waste > 1.0:
        notes.append(f"食材損耗率 {waste:.0%} 超過 100%，已上限為 100%。")
        waste = 1.0

    def _opt(x):
        v = _nonneg(x)
        return v if v > 0 else None

    clean = replace(
        plan,
        sex=plan.sex if plan.sex in (Sex.MALE.value, Sex.FEMALE.value) else None,
        age=_opt(plan.age), height_cm=_opt(plan.height_cm), weight_kg=_opt(plan.weight_kg),
        exercise_frequency=int(_nonneg(plan.exercise_frequency)),
        exercise_intensity=plan.exercise_intensity if plan.exercise_intensity in INTENSITIES else "moderate",
        exercise_minutes=_nonneg(plan.exercise_minutes),
        exercise_type=plan.exercise_type if plan.exercise_type in EXERCISE_TYPES else "resistance",
        self_breakfasts=_slot("早餐", plan.self_breakfasts),
        self_lunches=_slot("午餐", plan.self_lunches),
        self_dinners=_slot("晚餐", plan.self_dinners),
        eatout_price=_nonneg(plan.eatout_price),
        cook_cost_per_meal=_nonneg(plan.cook_cost_per_meal),
        waste_rate=waste,
        weekend_prep_hours=_nonneg(plan.weekend_prep_hours),
        assembly_minutes=_nonneg(plan.assembly_minutes),
        eatout_queue_minutes=_nonneg(plan.eatout_queue_minutes),
        hourly_wage=_nonneg(plan.hourly_wage),
        include_health_premium=bool(plan.include_health_premium),
        nutrition_premium=_nonneg(plan.nutrition_premium),
        **{f: _nonneg(getattr(plan, f)) for f in MACRO_FIELDS},
    )
    return clean, notes


# ---------------------------------------------------------------------------
# 預設案例
# ---------------------------------------------------------------------------

CUSTOM_CASE = "自行輸入（清空）"
AUTHOR_CASE = "作者範例"
AUTHOR_CASE_DESC = ("30 歲男性 / 167 cm / 63 kg / 每週重量訓練 3 次、每次 60 分鐘中強度；"
                    "早餐與晚餐自煮、午餐外食")

#: 自行輸入的起點：所有數值清空為 0、生理資料留空
EMPTY_PLAN = UserPlan(
    exercise_frequency=0, exercise_minutes=0,
    self_breakfasts=0, self_lunches=0, self_dinners=0,
    eatout_price=0, cook_cost_per_meal=0, waste_rate=0,
    weekend_prep_hours=0, assembly_minutes=0, eatout_queue_minutes=0,
    hourly_wage=0, include_health_premium=True, nutrition_premium=0,
    **{f: 0.0 for f in MACRO_FIELDS},
)

CASES: dict[str, UserPlan] = {
    CUSTOM_CASE: EMPTY_PLAN,
    AUTHOR_CASE: UserPlan(
        sex="male", age=30, height_cm=167, weight_kg=63,
        exercise_frequency=3, exercise_intensity="moderate", exercise_minutes=60,
        exercise_type="resistance",
        self_breakfasts=7, self_lunches=0, self_dinners=7,
        eatout_price=150, cook_cost_per_meal=65, waste_rate=0.05,
        weekend_prep_hours=2.5, assembly_minutes=8, eatout_queue_minutes=12,
        hourly_wage=300, include_health_premium=True, nutrition_premium=30,
    ),
}


def _has_bio(p: UserPlan) -> bool:
    return bool(p.sex and p.age and p.height_cm and p.weight_kg)


def _has_macros(p: UserPlan) -> bool:
    return sum(getattr(p, f) for f in MACRO_FIELDS) > 0


def input_checklist(plan: UserPlan) -> list[tuple[str, bool]]:
    """空畫面引導：側欄 5 大項目，各自是否已填。"""
    p, _ = normalize_plan(plan)
    return [
        ("A 生理與運動基準（FITT）：性別、年齡、身高、體重、運動頻率／強度／時間／類型"
         "（選填，填了才評估營養）", _has_bio(p)),
        ("B-1 每週餐數分配：自煮早餐／午餐／晚餐至少 1 餐（其餘自動算外食）", p.self_meals > 0),
        ("B-2 外食 vs 自煮費用：外食平均單餐餐費、自煮平均單餐食材費",
         p.eatout_price > 0 and p.cook_cost_per_meal > 0),
        ("C 廚房工時與排隊時間：週末備餐時數或平日每餐組裝分鐘",
         p.weekend_prep_hours + p.assembly_minutes > 0),
        ("D 時間價值與營養素：個人目前工作時薪（每餐三大營養素選填）", p.hourly_wage > 0),
    ]


def is_ready(plan: UserPlan) -> bool:
    """必填項（自煮餐數、外食與自煮餐費、工時、時薪）都有值才顯示評估結果。"""
    p, _ = normalize_plan(plan)
    return (p.self_meals > 0 and p.eatout_price > 0 and p.cook_cost_per_meal > 0
            and p.weekend_prep_hours + p.assembly_minutes > 0 and p.hourly_wage > 0)


# ---------------------------------------------------------------------------
# 運動與營養計算
# ---------------------------------------------------------------------------

def bmr_mifflin_st_jeor(sex: str, weight_kg: float, height_cm: float, age: float) -> float:
    """Mifflin-St Jeor 基礎代謝率（kcal/日）。"""
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + 5 if sex == Sex.MALE.value else base - 161


def exercise_met(exercise_type: str, intensity: str) -> float:
    t = EXERCISE_TYPES.get(exercise_type, EXERCISE_TYPES["resistance"])
    return t["met"].get(intensity, t["met"]["moderate"])


def weekly_exercise_kcal(weight_kg: float, frequency: int, minutes: float,
                         exercise_type: str, intensity: str) -> float:
    """FITT 換算每週運動額外消耗：(MET − 1) × 體重 × 時數 × 次數。

    減 1 是扣掉靜止代謝，避免和 BMR 重複計算。
    """
    if weight_kg <= 0 or frequency <= 0 or minutes <= 0:
        return 0.0
    return (exercise_met(exercise_type, intensity) - 1) * weight_kg * (minutes / 60) * frequency


def training_load(frequency: int, minutes: float, intensity: str) -> str:
    """把 FITT 歸成碳水需求分級：none / light / moderate / high。"""
    daily_min = frequency * minutes / DAYS_PER_WEEK
    if frequency <= 0 or minutes <= 0:
        return "none"
    if intensity == "low" or daily_min < 45:
        return "light"
    if daily_min >= 90 and intensity == "high":
        return "high"
    return "moderate"


TRAINING_LOAD_LABEL = {
    "none": "不運動", "light": "輕度訓練負荷", "moderate": "中度訓練負荷", "high": "高度訓練負荷",
}


@dataclass
class MacroCheck:
    name: str
    actual_g: float
    actual_share: float           # 占攝取熱量比例
    target_low_g: float
    target_high_g: float
    basis: str                    # 基準說明與來源
    ok: bool


@dataclass
class NutritionResult:
    evaluated: bool
    daily_kcal: float = 0.0
    daily_protein: float = 0.0
    daily_carbs: float = 0.0
    daily_fat: float = 0.0
    weekly_breakdown: list[dict] = field(default_factory=list)

    bmr: Optional[float] = None
    exercise_kcal_week: Optional[float] = None
    exercise_kcal_day: Optional[float] = None
    tdee: Optional[float] = None
    activity_factor: Optional[float] = None   # TDEE ÷ BMR
    load: Optional[str] = None
    macros: list[MacroCheck] = field(default_factory=list)
    kcal_ok: Optional[bool] = None
    passed: Optional[bool] = None

    def macro(self, name: str) -> Optional[MacroCheck]:
        return next((m for m in self.macros if m.name == name), None)


def compute_nutrition(plan: UserPlan) -> NutritionResult:
    """以每週餐數與每餐三大營養素，換算每日平均攝取，再和 FITT 推算的目標比較。"""
    rows = [
        ("自煮早餐", plan.self_breakfasts, "breakfast"),
        ("自煮午餐", plan.self_lunches, "main"),
        ("自煮晚餐", plan.self_dinners, "main"),
        ("外食", plan.eatout_meals, "eatout"),
    ]
    breakdown = []
    tot = {"protein": 0.0, "carbs": 0.0, "fat": 0.0}
    for name, n, key in rows:
        p, c, f = (getattr(plan, f"{key}_{k}") for k in ("protein", "carbs", "fat"))
        kcal = macro_kcal(p, c, f)
        breakdown.append({
            "餐別": name, "每週餐數": n, "每餐蛋白質(g)": p, "每餐碳水(g)": c, "每餐脂肪(g)": f,
            "每餐熱量(kcal)": round(kcal), "每週熱量(kcal)": round(n * kcal),
        })
        tot["protein"] += n * p
        tot["carbs"] += n * c
        tot["fat"] += n * f

    res = NutritionResult(
        evaluated=False,
        daily_protein=tot["protein"] / DAYS_PER_WEEK,
        daily_carbs=tot["carbs"] / DAYS_PER_WEEK,
        daily_fat=tot["fat"] / DAYS_PER_WEEK,
        weekly_breakdown=breakdown,
    )
    res.daily_kcal = macro_kcal(res.daily_protein, res.daily_carbs, res.daily_fat)
    if not _has_bio(plan) or not _has_macros(plan):
        return res  # 生理資料或每餐營養素未填，無從判斷是否達標

    w = plan.weight_kg
    res.evaluated = True
    res.bmr = bmr_mifflin_st_jeor(plan.sex, w, plan.height_cm, plan.age)
    res.exercise_kcal_week = weekly_exercise_kcal(
        w, plan.exercise_frequency, plan.exercise_minutes, plan.exercise_type, plan.exercise_intensity)
    res.exercise_kcal_day = res.exercise_kcal_week / DAYS_PER_WEEK
    res.tdee = res.bmr * BASE_ACTIVITY_FACTOR + res.exercise_kcal_day
    res.activity_factor = res.tdee / res.bmr
    res.load = training_load(plan.exercise_frequency, plan.exercise_minutes, plan.exercise_intensity)

    kcal = res.daily_kcal

    def share(g: float, k: str) -> float:
        return g * KCAL_PER_G[k] / kcal if kcal > 0 else 0.0

    # 蛋白質
    if res.load == "none":
        lo, hi = PROTEIN_G_PER_KG_SEDENTARY
        p_basis = f"不運動：{lo}–{hi} g/kg（國健署 DRIs 第八版）"
    else:
        lo, hi = PROTEIN_G_PER_KG_ACTIVE
        p_basis = f"規律運動：{lo}–{hi} g/kg（ISSN 2017）"
    protein = MacroCheck("蛋白質", res.daily_protein, share(res.daily_protein, "protein"),
                         w * lo, w * hi, p_basis, res.daily_protein >= w * lo)
    # 碳水
    if res.load == "none":
        clo, chi = CARB_ENERGY_SHARE_SEDENTARY
        c_low, c_high = res.tdee * clo / 4, res.tdee * chi / 4
        c_basis = f"不運動：TDEE 的 {clo:.0%}–{chi:.0%}（國健署 DRIs）"
    else:
        glo, ghi = CARB_G_PER_KG[res.load]
        c_low, c_high = w * glo, w * ghi
        c_basis = f"{TRAINING_LOAD_LABEL[res.load]}：{glo:g}–{ghi:g} g/kg（ACSM 2016）"
    carbs = MacroCheck("碳水化合物", res.daily_carbs, share(res.daily_carbs, "carbs"),
                       c_low, c_high, c_basis, res.daily_carbs >= c_low)
    # 脂肪（以攝取熱量比例判定）
    flo, fhi = FAT_ENERGY_SHARE
    fat_share = share(res.daily_fat, "fat")
    fat = MacroCheck("脂肪", res.daily_fat, fat_share, kcal * flo / 9, kcal * fhi / 9,
                     f"攝取熱量的 {flo:.0%}–{fhi:.0%}（ACSM 2016；DRIs 20–30%）",
                     flo <= fat_share <= fhi)
    res.macros = [protein, carbs, fat]
    res.kcal_ok = kcal >= res.bmr
    res.passed = res.kcal_ok and all(m.ok for m in res.macros)
    return res


# ---------------------------------------------------------------------------
# 財務與時間計算
# ---------------------------------------------------------------------------

class Verdict(str, Enum):
    CASH_LOSS = "cash_loss"
    OUTSOURCE = "outsource"
    FIX_NUTRITION = "fix_nutrition"
    STRONG_COOK = "strong_cook"


VERDICT_TEXT = {
    Verdict.CASH_LOSS: "不建議自煮（現金虧損）",
    Verdict.OUTSOURCE: "建議外包外食（時間機會成本過高）",
    Verdict.FIX_NUTRITION: "財務划算，但需補足熱量/營養素",
    Verdict.STRONG_COOK: "強烈建議自煮（財務與健康雙贏）",
}


@dataclass
class Result:
    plan: UserPlan
    adjust_notes: list[str]

    self_meals: int
    eatout_meals: int
    benchmark_eatout_cost: float      # 同餐數改吃外食的支出
    cook_spend: float                 # 自煮總食材支出（含損耗）
    waste_spend: float                # 其中損耗的部分
    cash_saved: float                 # 每週帳戶實省現金

    kitchen_hours: float              # 每週廚房總工時
    saved_queue_hours: float          # 省下的外食排隊時間
    net_extra_hours: float            # 淨多花時間

    health_premium_total: float
    output_value: float               # 廚房產出總價值
    implied_wage: float               # 廚房隱含時薪
    net_benefit: float                # 每週經濟淨效益
    breakeven_hours: float            # 損益兩平備餐工時上限（inf = 無上限）
    watershed_wage: float             # 時薪分水嶺（inf = 任何時薪皆划算）

    nutrition: NutritionResult
    cash_ok: bool
    time_ok: bool
    health_ok: Optional[bool]         # None = 未評估
    verdict: Verdict


def _safe_div(a: float, b: float, default: float = 0.0) -> float:
    return a / b if b > 0 else default


def evaluate(plan: UserPlan) -> Result:
    """主計算入口。"""
    p, notes = normalize_plan(plan)

    self_meals = p.self_meals
    benchmark = self_meals * p.eatout_price
    base_spend = self_meals * p.cook_cost_per_meal
    cook_spend = base_spend * (1 + p.waste_rate)
    cash_saved = benchmark - cook_spend

    kitchen_hours = p.weekend_prep_hours + self_meals * p.assembly_minutes / 60
    saved_queue = self_meals * p.eatout_queue_minutes / 60
    net_extra = max(kitchen_hours - saved_queue, 0.0)

    premium = self_meals * p.nutrition_premium if p.include_health_premium else 0.0
    output_value = cash_saved + premium
    implied_wage = _safe_div(output_value, kitchen_hours, 0.0)
    net_benefit = output_value - net_extra * p.hourly_wage

    if p.hourly_wage > 0:
        breakeven = output_value / p.hourly_wage + saved_queue
    else:
        breakeven = math.inf if output_value >= 0 else saved_queue
    breakeven = max(breakeven, 0.0)

    # 不比外食花時間時：產出價值不為負 → 任何時薪都划算（inf）；為負 → 任何時薪都不划算（0）
    if net_extra > 0:
        watershed = output_value / net_extra
    else:
        watershed = math.inf if output_value >= 0 else 0.0

    nutrition = compute_nutrition(p)
    cash_ok = cash_saved > 0
    time_ok = net_benefit > 0
    health_ok = nutrition.passed

    if not cash_ok:
        verdict = Verdict.CASH_LOSS
    elif not time_ok:
        verdict = Verdict.OUTSOURCE
    elif health_ok is False:
        verdict = Verdict.FIX_NUTRITION
    else:
        verdict = Verdict.STRONG_COOK

    return Result(
        plan=p, adjust_notes=notes, self_meals=self_meals, eatout_meals=p.eatout_meals,
        benchmark_eatout_cost=benchmark, cook_spend=cook_spend, waste_spend=cook_spend - base_spend,
        cash_saved=cash_saved,
        kitchen_hours=kitchen_hours, saved_queue_hours=saved_queue, net_extra_hours=net_extra,
        health_premium_total=premium, output_value=output_value, implied_wage=implied_wage,
        net_benefit=net_benefit, breakeven_hours=breakeven, watershed_wage=watershed,
        nutrition=nutrition, cash_ok=cash_ok, time_ok=time_ok, health_ok=health_ok,
        verdict=verdict,
    )


# ---------------------------------------------------------------------------
# 結論、檢查表、提醒、白話重點
# ---------------------------------------------------------------------------

def fmt_money(x: float) -> str:
    if math.isinf(x):
        return "∞"
    sign = "-" if x < 0 else ""
    return f"{sign}{abs(x):,.0f} 元"


def verdict_headline(r: Result) -> str:
    text = VERDICT_TEXT[r.verdict]
    if r.verdict == Verdict.STRONG_COOK and r.health_ok is None:
        text = "建議自煮（財務划算；營養未評估，請填生理資料與每餐營養素）"
    return text


def checks_table(r: Result) -> list[dict]:
    """三項檢查對照表。"""
    def mark(v):
        return "✅ 通過" if v else ("—— 未評估" if v is None else "❌ 未通過")

    n = r.nutrition
    if n.evaluated:
        parts = [f"每日 {n.daily_kcal:,.0f} kcal（BMR {n.bmr:,.0f}）"]
        parts += [f"{m.name} {m.actual_g:.0f} g{'✓' if m.ok else '✗'}" for m in n.macros]
        health_detail = "、".join(parts)
    else:
        health_detail = "未填寫完整生理資料（A 區）或每餐三大營養素（D 區）"
    return [
        {"檢查項目": "① 現金流是否為正", "判定": mark(r.cash_ok),
         "依據": f"每週實省現金 {fmt_money(r.cash_saved)}"},
        {"檢查項目": "② 算進時間成本後是否划算", "判定": mark(r.time_ok),
         "依據": f"每週經濟淨效益 {fmt_money(r.net_benefit)}"
                 f"（時薪分水嶺 {'無上限' if math.isinf(r.watershed_wage) else fmt_money(r.watershed_wage)}"
                 f" vs 工作時薪 {fmt_money(r.plan.hourly_wage)}）"},
        {"檢查項目": "③ 健康營養是否達標", "判定": mark(r.health_ok), "依據": health_detail},
    ]


def warnings(r: Result) -> list[str]:
    """黃色防呆提醒。"""
    p, n = r.plan, r.nutrition
    out = list(r.adjust_notes)
    if p.waste_rate > WASTE_WARNING_THRESHOLD:
        out.append(f"食材損耗率 {p.waste_rate:.0%} 偏高（> {WASTE_WARNING_THRESHOLD:.0%}），"
                   "建議減少單次採購量或改買冷凍食材。")
    if n.evaluated and not n.kcal_ok:
        out.append(f"每日預估熱量 {n.daily_kcal:,.0f} kcal 低於 BMR {n.bmr:,.0f} kcal，"
                   "長期可能流失肌肉，請增加份量。")
    if n.evaluated:
        for m in n.macros:
            if m.ok:
                continue
            if m.name == "脂肪":
                out.append(f"脂肪占熱量 {m.actual_share:.0%}，不在建議的 "
                           f"{FAT_ENERGY_SHARE[0]:.0%}–{FAT_ENERGY_SHARE[1]:.0%} 之間。")
            else:
                out.append(f"每日{m.name} {m.actual_g:.0f} g 未達 {m.target_low_g:.0f} g（{m.basis}）。")
    if p.assembly_minutes > ASSEMBLY_MINUTES_WARNING:
        out.append(f"平日每餐組裝清洗 {p.assembly_minutes:.0f} 分鐘偏長（> {ASSEMBLY_MINUTES_WARNING:.0f} 分），"
                   "可考慮簡化菜色或增加週末預處理。")
    if p.hourly_wage < MIN_HOURLY_WAGE_2026:
        out.append(f"工作時薪 {fmt_money(p.hourly_wage)} 低於 2026 基本工資 {MIN_HOURLY_WAGE_2026} 元，"
                   "時間成本可能被低估。")
    if r.self_meals == 0:
        out.append("目前沒有任何自煮餐，三個帳戶皆以 0 計算。")
    return out


def key_points(r: Result) -> list[str]:
    """三句白話重點：財務、時間、營養。"""
    n = r.nutrition
    # 1. 財務
    if r.benchmark_eatout_cost > 0:
        pct = r.cash_saved / r.benchmark_eatout_cost
        s1 = (f"💰 每週 {r.self_meals} 餐自己煮，比吃外面{'省' if r.cash_saved >= 0 else '多花'}"
              f" {fmt_money(abs(r.cash_saved))}（{abs(pct):.0%}），一年約 {fmt_money(abs(r.cash_saved) * 52)}。")
    else:
        s1 = "💰 目前沒有可比較的外食支出（自煮餐數或外食餐費為 0）。"
    # 2. 時間
    if math.isinf(r.breakeven_hours):
        s2 = "⏱️ 工作時薪設為 0，時間不計成本，備餐再久都不會虧。"
    elif r.net_extra_hours <= 0 and r.output_value < 0:
        s2 = (f"⏱️ 每週廚房 {r.kitchen_hours:.1f} 小時，雖然比外食排隊通勤省時，"
              "但自煮比外食貴，產出價值為負，任何時薪都不划算。")
    elif r.net_extra_hours <= 0:
        s2 = (f"⏱️ 每週廚房 {r.kitchen_hours:.1f} 小時，比外食排隊通勤還省時，任何時薪都划算；"
              f"工時撐到 {r.breakeven_hours:.1f} 小時以內都不虧。")
    else:
        margin = r.breakeven_hours - r.kitchen_hours
        s2 = (f"⏱️ 目前每週廚房 {r.kitchen_hours:.1f} 小時，工時上限 {r.breakeven_hours:.1f} 小時；"
              + (f"還有 {margin:.1f} 小時緩衝。" if margin >= 0 else f"已超出 {-margin:.1f} 小時，正在虧錢。")
              + (f" 時薪高於 {fmt_money(r.watershed_wage)} 的人改去上班或接案更划算。" if r.watershed_wage > 0
                 else " 產出價值為負，任何時薪都不划算。"))
    # 3. 營養
    macros_txt = (f"蛋白質 {n.daily_protein:.0f} g／碳水 {n.daily_carbs:.0f} g／脂肪 {n.daily_fat:.0f} g")
    if not n.evaluated:
        s3 = (f"🥗 每日估計 {n.daily_kcal:,.0f} kcal（{macros_txt}）；"
              "填入 A 區生理資料與 D 區每餐營養素即可判斷是否達標。")
    elif n.passed:
        over = [m.name for m in n.macros if m.name != "脂肪" and m.actual_g > m.target_high_g]
        macros_ok = (f"三大營養素都達到建議下限，其中{'、'.join(over)}高於建議上限" if over
                     else "三大營養素都在建議範圍內")
        s3 = (f"🥗 每日約 {n.daily_kcal:,.0f} kcal（{macros_txt}），{macros_ok}；"
              f"依 FITT 推算 TDEE 約 {n.tdee:,.0f} kcal，這是維持體重的熱量，"
              "想增肌要吃得比它多，想減脂要比它少。")
    else:
        gaps = []
        if not n.kcal_ok:
            gaps.append(f"熱量差 {n.bmr - n.daily_kcal:,.0f} kcal")
        for m in n.macros:
            if m.ok:
                continue
            if m.name == "脂肪":
                gaps.append(f"脂肪占比 {m.actual_share:.0%}（建議 {FAT_ENERGY_SHARE[0]:.0%}–{FAT_ENERGY_SHARE[1]:.0%}）")
            elif m.name == "蛋白質":
                gap = m.target_low_g - m.actual_g
                gaps.append(f"蛋白質差 {gap:.0f} g（約 {gap / PROTEIN_G_PER_SERVING:.1f} 份；"
                            f"1 份約 {PROTEIN_G_PER_SERVING} g，等於 1 匙乳清或 100 g 雞胸）")
            else:
                gaps.append(f"碳水差 {m.target_low_g - m.actual_g:.0f} g（約 {(m.target_low_g - m.actual_g) / 55:.1f} 碗飯）")
        s3 = "🥗 營養未達標：每日" + "、".join(gaps) + "，建議加在自煮的早餐或正餐。"
    return [s1, s2, s3]


# ---------------------------------------------------------------------------
# 計算明細與敏感度分析
# ---------------------------------------------------------------------------

def calculation_details(r: Result) -> str:
    """完整算式與代入值明細（Markdown）。"""
    p = r.plan
    wage_part = (f"{r.output_value:,.1f} ÷ {p.hourly_wage:,.0f} + {r.saved_queue_hours:.2f}"
                 if p.hourly_wage > 0 else "工作時薪為 0 → 無上限")
    watershed = (f"{r.output_value:,.1f} ÷ {r.net_extra_hours:.2f} = **{fmt_money(r.watershed_wage)}/h**"
                 if r.net_extra_hours > 0 else
                 "淨多花時間 ≤ 0 → 比外食還省時，任何時薪皆划算" if r.output_value >= 0 else
                 "淨多花時間 ≤ 0，但產出價值為負 → 任何時薪都不划算")
    premium = (f"{r.self_meals} × {p.nutrition_premium:,.0f} = {fmt_money(r.health_premium_total)}"
               if p.include_health_premium else "未納入（0 元）")
    implied = (f"- 廚房隱含時薪 = {r.output_value:,.1f} ÷ {r.kitchen_hours:.2f} = **{fmt_money(r.implied_wage)}/h**"
               if r.kitchen_hours > 0 else "- 廚房隱含時薪 = 工時為 0 → **0 元/h**")
    breakeven = "∞" if math.isinf(r.breakeven_hours) else f"{r.breakeven_hours:.2f} 小時"
    lines = [
        "**現金流帳戶**",
        f"- 自煮總餐數 = 早餐 {p.self_breakfasts} + 午餐 {p.self_lunches} + 晚餐 {p.self_dinners} "
        f"= **{r.self_meals} 餐**（外食 {MEALS_PER_WEEK} − {r.self_meals} = {r.eatout_meals} 餐）",
        f"- 同餐數改吃外食的支出 = {r.self_meals} × {p.eatout_price:,.0f} = **{fmt_money(r.benchmark_eatout_cost)}**",
        f"- 自煮總食材支出 = {r.self_meals} × {p.cook_cost_per_meal:,.0f} × (1 + {p.waste_rate:.0%}) "
        f"= **{r.cook_spend:,.1f} 元**（其中損耗 {r.waste_spend:,.1f} 元）",
        f"- 每週帳戶實省現金 = {r.benchmark_eatout_cost:,.1f} − {r.cook_spend:,.1f} = **{r.cash_saved:,.1f} 元**",
        "",
        "**時間機會成本帳戶**",
        f"- 每週廚房總工時 = {p.weekend_prep_hours:.2f} + {r.self_meals} × {p.assembly_minutes:.0f} ÷ 60 "
        f"= **{r.kitchen_hours:.2f} 小時**",
        f"- 省下的外食排隊通勤時間 = {r.self_meals} × {p.eatout_queue_minutes:.0f} ÷ 60 "
        f"= **{r.saved_queue_hours:.2f} 小時**",
        f"- 淨多花時間 = max({r.kitchen_hours:.2f} − {r.saved_queue_hours:.2f}, 0) = **{r.net_extra_hours:.2f} 小時**",
        f"- 健康營養溢價 = {premium}",
        f"- 廚房產出總價值 = {r.cash_saved:,.1f} + {r.health_premium_total:,.1f} = **{r.output_value:,.1f} 元**",
        implied,
        f"- 每週經濟淨效益 = {r.output_value:,.1f} − {r.net_extra_hours:.2f} × {p.hourly_wage:,.0f} "
        f"= **{r.net_benefit:,.1f} 元**",
        f"- 損益兩平備餐工時上限 = {wage_part} = **{breakeven}**",
        f"- 時薪分水嶺 = {watershed}",
    ]
    n = r.nutrition
    if n.evaluated:
        met = exercise_met(p.exercise_type, p.exercise_intensity)
        lines += [
            "",
            "**健康營養帳戶**",
            f"- BMR（Mifflin-St Jeor）= **{n.bmr:,.1f} kcal**",
            f"- 每週運動消耗 = (MET {met:g} − 1) × {p.weight_kg:g} kg × {p.exercise_minutes:g} ÷ 60 h "
            f"× {p.exercise_frequency} 次 = **{n.exercise_kcal_week:,.0f} kcal**（每日 {n.exercise_kcal_day:,.0f}）",
            f"- TDEE = {n.bmr:,.1f} × {BASE_ACTIVITY_FACTOR} + {n.exercise_kcal_day:,.1f} "
            f"= **{n.tdee:,.0f} kcal**（相當於活動係數 {n.activity_factor:.2f}）",
            f"- 每日攝取 = 蛋白質 {n.daily_protein:.0f}×4 + 碳水 {n.daily_carbs:.0f}×4 + 脂肪 {n.daily_fat:.0f}×9 "
            f"= **{n.daily_kcal:,.0f} kcal**",
        ]
    return "\n".join(lines)


def net_benefit_at_hours(r: Result, kitchen_hours: float) -> float:
    """給定每週廚房總工時，回傳每週經濟淨效益（其他條件不變）。"""
    net_extra = max(kitchen_hours - r.saved_queue_hours, 0.0)
    return r.output_value - net_extra * r.plan.hourly_wage


BREAKEVEN_LABEL = "⚖️ 損益兩平"


def hours_sensitivity(r: Result, max_hours: Optional[float] = None, step: float = 0.5) -> list[dict]:
    """廚房總工時敏感度表：工時從 0 到 max_hours。

    損益兩平工時落在範圍內時，會插入一列精確的臨界列（狀態為 BREAKEVEN_LABEL）。
    """
    if max_hours is None:
        ref = r.breakeven_hours if math.isfinite(r.breakeven_hours) else r.kitchen_hours
        max_hours = max(r.kitchen_hours, ref, 1.0) * 1.5
    step = step if step > 0 else 0.5
    hours = [round(i * step, 4) for i in range(int(math.ceil(max_hours / step)) + 1)]
    be = r.breakeven_hours
    insert_be = (math.isfinite(be) and r.plan.hourly_wage > 0 and 0 < be <= hours[-1]
                 and not any(abs(h - be) < 1e-9 for h in hours))
    if insert_be:
        hours = sorted(hours + [be])
    rows = []
    for h in hours:
        nb = net_benefit_at_hours(r, h)
        if math.isfinite(be) and abs(h - be) < 1e-9 and r.plan.hourly_wage > 0:
            status = BREAKEVEN_LABEL
        else:
            status = "賺" if nb > 1e-9 else ("持平" if abs(nb) <= 1e-9 else "虧")
        rows.append({"每週廚房總工時(h)": round(h, 2), "每週經濟淨效益(元)": round(nb, 1) + 0.0,  # 避免 -0.0
                     "狀態": status})
    return rows


def breakeven_row_index(rows: list[dict]) -> Optional[int]:
    """敏感度表中要醒目標示的列：精確的損益兩平列，否則取淨效益最接近 0 的列。"""
    if not rows:
        return None
    for i, row in enumerate(rows):
        if row["狀態"] == BREAKEVEN_LABEL:
            return i
    return min(range(len(rows)), key=lambda i: abs(rows[i]["每週經濟淨效益(元)"]))


WASTE_EXPLAINER = ("損耗率 = 丟掉的食材費 ÷ 實際吃掉的食材費。"
                   "例如每週吃掉 1,000 元、另外丟掉 50 元，損耗率就是 5%。")


def waste_sensitivity(plan: UserPlan, rates: Optional[list[float]] = None) -> list[dict]:
    """食材損耗率對單餐成本與每週實省現金的影響。"""
    rates = rates if rates is not None else [i / 100 for i in range(0, 55, 5)]
    base = evaluate(replace(plan, waste_rate=0))
    rows = []
    for w in rates:
        r = evaluate(replace(plan, waste_rate=w))
        rows.append({
            "食材損耗率": f"{r.plan.waste_rate:.0%}",
            "自煮單餐實際食材費(元)": round(r.plan.cook_cost_per_meal * (1 + r.plan.waste_rate), 1),
            "每週丟掉的錢(元)": round(r.waste_spend, 1),
            "每週實省現金(元)": round(r.cash_saved, 1),
            "吃掉省下的錢(%)": (f"{r.waste_spend / base.cash_saved:.0%}" if base.cash_saved > 0 else "—"),
            "每週經濟淨效益(元)": round(r.net_benefit, 1),
        })
    return rows


def macro_table(n: NutritionResult) -> list[dict]:
    """三大宏量營養素檢核表。"""
    return [{
        "營養素": m.name,
        "每日攝取(g)": round(m.actual_g),
        "占熱量": f"{m.actual_share:.0%}",
        "建議範圍(g)": f"{m.target_low_g:.0f}–{m.target_high_g:.0f}",
        "判定": "✅ 達標" if m.ok else "❌ 未達標",
        "基準與來源": m.basis,
    } for m in n.macros]


ASSUMPTIONS_MD = f"""
**運動與熱量（FITT 原則）**
- **BMR**：Mifflin-St Jeor 公式（1990）。男性 = 10×體重(kg) + 6.25×身高(cm) − 5×年齡 + 5；女性同式但 −161。
- **FITT**：Frequency 每週次數、Intensity 強度、Time 單次分鐘、Type 運動類型。
  類型 × 強度對應 MET 值（Compendium of Physical Activities，Ainsworth 等）：
  重量訓練 3.5／5.0／6.0、有氧耐力 4.0／7.0／9.8、球類混合 4.0／6.0／8.0、HIIT 5.0／8.0／10.0（低／中／高）。
- **運動消耗**：每週 = (MET − 1) × 體重 × 單次時數 × 次數；減 1 是扣掉已含在 BMR 的靜止代謝。
- **TDEE** = BMR × {BASE_ACTIVITY_FACTOR}（久坐日常與食物熱效應）+ 平均每日運動消耗；系統同時列出換算後的活動係數。

**三大宏量營養素**
- **熱量換算**：蛋白質 × 4 + 碳水 × 4 + 脂肪 × 9（Atwater 係數）。
- **蛋白質**：規律運動者 {PROTEIN_G_PER_KG_ACTIVE[0]}–{PROTEIN_G_PER_KG_ACTIVE[1]} g/kg（ISSN 2017 立場聲明）；
  不運動者 {PROTEIN_G_PER_KG_SEDENTARY[0]}–{PROTEIN_G_PER_KG_SEDENTARY[1]} g/kg（下限取國健署 DRIs 第八版成人建議量）。
- **碳水化合物**：依訓練負荷（ACSM／AND／DC 2016 聯合立場聲明）——輕度 3–5、中度 5–7、高度 6–10 g/kg；
  不運動者取 TDEE 的 50–60%（國健署 DRIs）。訓練負荷以每日平均運動分鐘與強度分級。
- **脂肪**：占攝取熱量 {FAT_ENERGY_SHARE[0]:.0%}–{FAT_ENERGY_SHARE[1]:.0%}（ACSM 2016；國健署 DRIs 為 20–30%）。
- **達標判定**：每日熱量 ≥ BMR，且蛋白質、碳水達建議下限、脂肪占比在範圍內。熱量 ≥ BMR 屬保守門檻，不代表已滿足 TDEE。
- **評估條件**：A 區性別、年齡、身高、體重與 D 區每餐營養素都填寫才評估，否則第 ③ 項略過。
- **每餐參考值**（作者範例採用）：
  自煮早餐 {MEAL_MACRO_DEFAULTS['breakfast']['protein']:.0f}／{MEAL_MACRO_DEFAULTS['breakfast']['carbs']:.0f}／{MEAL_MACRO_DEFAULTS['breakfast']['fat']:.0f} g、
  自煮正餐 {MEAL_MACRO_DEFAULTS['main']['protein']:.0f}／{MEAL_MACRO_DEFAULTS['main']['carbs']:.0f}／{MEAL_MACRO_DEFAULTS['main']['fat']:.0f} g、
  外食 {MEAL_MACRO_DEFAULTS['eatout']['protein']:.0f}／{MEAL_MACRO_DEFAULTS['eatout']['carbs']:.0f}／{MEAL_MACRO_DEFAULTS['eatout']['fat']:.0f} g
  （蛋白質／碳水／脂肪），為一般份量粗估。外食早餐也套用外食餐的數值。

**財務與時間**
- **餐數**：每週 21 餐（早／午／晚各 7 餐），自煮以外的餐數自動算外食。
- **食材損耗**：損耗率 = 丟掉的食材費 ÷ 實際吃掉的食材費；自煮食材費 × (1 + 損耗率)，套用在所有自煮餐。
- **沒有計入的成本**：瓦斯、水電、廚具折舊與採買時間，所以實省現金與淨效益會偏高。
- **時間成本**：以個人目前工作時薪（估算）衡量煮飯時間的機會成本；2026 年台灣基本工資時薪 {MIN_HOURLY_WAGE_2026} 元為參考下限。
- **外食轉自煮餐數**：等於自煮總餐數，每一份自煮餐都省下一次外食排隊與通勤時間。
- **健康溢價**：代表自煮能補上「外食缺的高蛋白與深綠色蔬菜」，若改用外食補齊需額外花的錢。金額是使用者自訂的假設值，不是查證過的行情；
  納入後淨效益會變高，可以取消勾選來比較。
"""
