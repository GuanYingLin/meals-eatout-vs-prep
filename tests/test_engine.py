import math
from dataclasses import replace

import pytest

from engine import (
    AUTHOR_CASE, BREAKEVEN_LABEL, CASES, CUSTOM_CASE, EMPTY_PLAN, MACRO_FIELDS,
    PROTEIN_G_PER_SERVING, WASTE_EXPLAINER, UserPlan, Verdict,
    bmr_mifflin_st_jeor, breakeven_row_index, calculation_details, checks_table, evaluate,
    exercise_met, hours_sensitivity, input_checklist, is_ready, key_points, macro_kcal,
    macro_table, net_benefit_at_hours, normalize_plan, training_load, verdict_headline,
    warnings, waste_sensitivity, weekly_exercise_kcal,
)

AUTHOR = CASES[AUTHOR_CASE]
KITCHEN_H = 2.5 + 14 * 8 / 60          # 4.3667
NET_EXTRA_H = KITCHEN_H - 2.8           # 1.5667


# ---------------------------------------------------------------------------
# 作者範例驗收數字
# ---------------------------------------------------------------------------

class TestAuthorCase:
    @pytest.fixture(scope="class")
    def r(self):
        return evaluate(AUTHOR)

    def test_meal_structure(self, r):
        assert (r.plan.self_breakfasts, r.plan.self_lunches, r.plan.self_dinners) == (7, 0, 7)
        assert r.self_meals == 14
        assert r.eatout_meals == 7

    def test_cash_account(self, r):
        assert r.benchmark_eatout_cost == pytest.approx(2100.0)
        assert r.cook_spend == pytest.approx(14 * 65 * 1.05)       # 955.5
        assert r.waste_spend == pytest.approx(45.5)
        assert r.cash_saved == pytest.approx(1144.5)

    def test_time_account(self, r):
        assert r.kitchen_hours == pytest.approx(KITCHEN_H)
        assert r.saved_queue_hours == pytest.approx(2.8)
        assert r.net_extra_hours == pytest.approx(NET_EXTRA_H)

    def test_value_and_wage(self, r):
        assert r.health_premium_total == pytest.approx(420.0)
        assert r.output_value == pytest.approx(1564.5)
        assert r.implied_wage == pytest.approx(1564.5 / KITCHEN_H)
        assert r.implied_wage == pytest.approx(358.28, abs=0.01)
        assert r.net_benefit == pytest.approx(1094.5)
        assert r.breakeven_hours == pytest.approx(1564.5 / 300 + 2.8)
        assert r.breakeven_hours == pytest.approx(8.015)
        assert r.watershed_wage == pytest.approx(998.62, abs=0.01)

    def test_fitt_energy(self, r):
        n = r.nutrition
        assert n.evaluated
        assert n.bmr == pytest.approx(1528.75)
        assert n.exercise_kcal_week == pytest.approx((5.0 - 1) * 63 * 1.0 * 3)   # 756
        assert n.exercise_kcal_day == pytest.approx(108.0)
        assert n.tdee == pytest.approx(1528.75 * 1.2 + 108)                      # 1942.5
        assert n.activity_factor == pytest.approx(1942.5 / 1528.75)
        assert n.load == "light"

    def test_macros(self, r):
        n = r.nutrition
        assert n.daily_protein == pytest.approx(103.0)
        assert n.daily_carbs == pytest.approx(210.0)
        assert n.daily_fat == pytest.approx(52.0)
        assert n.daily_kcal == pytest.approx(1720.0)
        p, c, f = n.macros
        assert (p.target_low_g, p.target_high_g) == pytest.approx((100.8, 126.0))
        assert (c.target_low_g, c.target_high_g) == pytest.approx((189.0, 315.0))
        assert f.actual_share == pytest.approx(468 / 1720)
        assert all(m.ok for m in n.macros)
        assert n.passed is True

    def test_verdict(self, r):
        assert r.cash_ok and r.time_ok and r.health_ok
        assert r.verdict == Verdict.STRONG_COOK
        assert "強烈建議自煮" in verdict_headline(r)

    def test_breakeven_point_is_zero_benefit(self, r):
        assert net_benefit_at_hours(r, r.breakeven_hours) == pytest.approx(0.0, abs=1e-9)

    def test_no_health_premium(self):
        r = evaluate(replace(AUTHOR, include_health_premium=False))
        assert r.health_premium_total == 0
        assert r.output_value == pytest.approx(1144.5)
        assert r.net_benefit == pytest.approx(1144.5 - NET_EXTRA_H * 300)


# ---------------------------------------------------------------------------
# 四種結論分支
# ---------------------------------------------------------------------------

class TestVerdictBranches:
    def test_cash_loss(self):
        r = evaluate(replace(AUTHOR, cook_cost_per_meal=200))
        assert not r.cash_ok
        assert r.verdict == Verdict.CASH_LOSS
        assert verdict_headline(r) == "不建議自煮（現金虧損）"

    def test_outsource(self):
        r = evaluate(replace(AUTHOR, hourly_wage=5000))
        assert r.cash_ok and not r.time_ok
        assert r.verdict == Verdict.OUTSOURCE

    def test_fix_nutrition_protein(self):
        r = evaluate(replace(AUTHOR, main_protein=20))
        assert r.nutrition.macro("蛋白質").ok is False
        assert r.verdict == Verdict.FIX_NUTRITION
        assert "補足" in verdict_headline(r)

    def test_fix_nutrition_carbs(self):
        r = evaluate(replace(AUTHOR, main_carbs=20))
        assert r.nutrition.macro("碳水化合物").ok is False
        assert r.verdict == Verdict.FIX_NUTRITION

    def test_fix_nutrition_fat_too_high(self):
        r = evaluate(replace(AUTHOR, eatout_fat=60))
        fat = r.nutrition.macro("脂肪")
        assert fat.actual_share > 0.35 and fat.ok is False
        assert r.verdict == Verdict.FIX_NUTRITION

    def test_fix_nutrition_low_kcal(self):
        r = evaluate(replace(AUTHOR, eatout_protein=0, eatout_carbs=0, eatout_fat=0))
        assert r.nutrition.kcal_ok is False
        assert r.verdict == Verdict.FIX_NUTRITION

    def test_strong_cook(self):
        assert evaluate(AUTHOR).verdict == Verdict.STRONG_COOK

    def test_health_not_evaluated(self):
        r = evaluate(UserPlan())  # 系統預設值、未填生理資料
        assert r.health_ok is None
        assert r.verdict == Verdict.STRONG_COOK
        assert "營養未評估" in verdict_headline(r)

    def test_cash_check_dominates(self):
        r = evaluate(replace(AUTHOR, cook_cost_per_meal=200, hourly_wage=0))
        assert r.verdict == Verdict.CASH_LOSS


# ---------------------------------------------------------------------------
# FITT 與營養公式
# ---------------------------------------------------------------------------

def test_bmr_female():
    assert bmr_mifflin_st_jeor("female", 55, 160, 28) == pytest.approx(550 + 1000 - 140 - 161)


def test_macro_kcal():
    assert macro_kcal(10, 10, 10) == 170


@pytest.mark.parametrize("etype,intensity,met", [
    ("resistance", "moderate", 5.0), ("aerobic", "high", 9.8), ("hiit", "low", 5.0),
    ("unknown", "moderate", 5.0), ("aerobic", "unknown", 7.0),
])
def test_exercise_met(etype, intensity, met):
    assert exercise_met(etype, intensity) == met


@pytest.mark.parametrize("freq,minutes", [(0, 60), (3, 0), (-1, 60)])
def test_weekly_exercise_kcal_zero(freq, minutes):
    assert weekly_exercise_kcal(63, freq, minutes, "aerobic", "high") == 0


@pytest.mark.parametrize("freq,minutes,intensity,load", [
    (0, 60, "moderate", "none"), (3, 60, "moderate", "light"), (6, 60, "low", "light"),
    (5, 70, "moderate", "moderate"), (7, 100, "high", "high"), (7, 100, "moderate", "moderate"),
])
def test_training_load(freq, minutes, intensity, load):
    assert training_load(freq, minutes, intensity) == load


def test_more_exercise_raises_tdee_and_carb_target():
    base = evaluate(AUTHOR).nutrition
    heavy = evaluate(replace(AUTHOR, exercise_frequency=7, exercise_minutes=100,
                             exercise_intensity="high", exercise_type="aerobic")).nutrition
    assert heavy.tdee > base.tdee
    assert heavy.load == "high"
    assert heavy.macro("碳水化合物").target_low_g == pytest.approx(63 * 6)


def test_sedentary_targets():
    n = evaluate(replace(AUTHOR, exercise_frequency=0)).nutrition
    assert n.load == "none"
    assert n.tdee == pytest.approx(1528.75 * 1.2)
    assert n.macro("蛋白質").target_low_g == pytest.approx(63 * 1.1)
    assert n.macro("碳水化合物").target_low_g == pytest.approx(1528.75 * 1.2 * 0.5 / 4)
    assert n.macro("碳水化合物").ok is False     # 210 g < 229 g（TDEE 50%）


def test_nutrition_skipped_without_meal_values():
    r = evaluate(replace(AUTHOR, **{f: 0.0 for f in MACRO_FIELDS}))
    assert r.nutrition.evaluated is False
    assert r.health_ok is None


def test_weekly_breakdown_rows():
    rows = evaluate(AUTHOR).nutrition.weekly_breakdown
    assert [row["餐別"] for row in rows] == ["自煮早餐", "自煮午餐", "自煮晚餐", "外食"]
    assert [row["每週餐數"] for row in rows] == [7, 0, 7, 7]
    assert rows[0]["每餐熱量(kcal)"] == 352


# ---------------------------------------------------------------------------
# 除零與極端輸入防呆
# ---------------------------------------------------------------------------

class TestEdgeCases:
    def test_zero_kitchen_hours(self):
        r = evaluate(replace(AUTHOR, weekend_prep_hours=0, assembly_minutes=0))
        assert r.kitchen_hours == 0
        assert r.implied_wage == 0
        assert r.net_extra_hours == 0
        assert math.isinf(r.watershed_wage)

    def test_kitchen_faster_than_eatout(self):
        r = evaluate(replace(AUTHOR, weekend_prep_hours=0.5, eatout_queue_minutes=30))
        assert r.net_extra_hours == 0
        assert math.isinf(r.watershed_wage)
        assert r.net_benefit == pytest.approx(r.output_value)

    def test_zero_wage(self):
        r = evaluate(replace(AUTHOR, hourly_wage=0))
        assert math.isinf(r.breakeven_hours)
        assert r.net_benefit == pytest.approx(r.output_value)
        assert "∞" in calculation_details(r)
        assert any("基本工資" in w for w in warnings(r))
        assert all(row["狀態"] != BREAKEVEN_LABEL for row in hours_sensitivity(r))

    def test_zero_self_meals(self):
        r = evaluate(replace(AUTHOR, self_breakfasts=0, self_dinners=0, weekend_prep_hours=0))
        assert r.self_meals == 0 and r.eatout_meals == 21
        assert r.benchmark_eatout_cost == 0
        assert r.cash_saved == 0
        assert r.implied_wage == 0
        assert r.verdict == Verdict.CASH_LOSS
        assert len(key_points(r)) == 3

    def test_all_zero_plan(self):
        r = evaluate(EMPTY_PLAN)
        assert r.cash_saved == 0 and r.net_benefit == 0 and r.implied_wage == 0
        assert r.nutrition.daily_kcal == 0
        assert len(hours_sensitivity(r)) > 0
        calculation_details(r)
        key_points(r)
        waste_sensitivity(EMPTY_PLAN)

    def test_negative_and_nan_inputs_clamped(self):
        r = evaluate(replace(AUTHOR, eatout_price=-100, waste_rate=float("nan"),
                             weekend_prep_hours=-5, hourly_wage=-1, age=-30, main_fat=-3,
                             exercise_minutes=float("nan")))
        assert r.plan.eatout_price == 0
        assert r.plan.waste_rate == 0
        assert r.plan.weekend_prep_hours == 0
        assert r.plan.hourly_wage == 0
        assert r.plan.main_fat == 0
        assert r.plan.exercise_minutes == 0
        assert r.plan.age is None
        assert r.health_ok is None

    def test_waste_over_100_capped(self):
        p, notes = normalize_plan(replace(AUTHOR, waste_rate=3.0))
        assert p.waste_rate == 1.0
        assert notes

    def test_meal_slot_capped_at_7(self):
        r = evaluate(replace(AUTHOR, self_breakfasts=10, self_lunches=9))
        assert (r.plan.self_breakfasts, r.plan.self_lunches) == (7, 7)
        assert r.eatout_meals == 0
        assert len(r.adjust_notes) == 2

    def test_invalid_options_fall_back(self):
        p, _ = normalize_plan(replace(AUTHOR, exercise_intensity="extreme", exercise_type="yoga"))
        assert p.exercise_intensity == "moderate" and p.exercise_type == "resistance"

    def test_extreme_large_values(self):
        r = evaluate(replace(AUTHOR, eatout_price=1e7, cook_cost_per_meal=1e6,
                             eatout_queue_minutes=0, hourly_wage=1e9, weight_kg=1e4))
        assert math.isfinite(r.net_benefit)
        assert r.verdict == Verdict.OUTSOURCE

    def test_invalid_sex(self):
        r = evaluate(replace(AUTHOR, sex="other"))
        assert r.nutrition.evaluated is False


# ---------------------------------------------------------------------------
# 提醒、文字與表格
# ---------------------------------------------------------------------------

def test_warnings_triggered():
    r = evaluate(replace(AUTHOR, waste_rate=0.3, assembly_minutes=45, main_protein=5, main_carbs=5))
    w = " ".join(warnings(r))
    assert "損耗率" in w and "組裝" in w and "BMR" in w and "蛋白質" in w and "碳水化合物" in w


def test_fat_warning():
    assert any("脂肪占熱量" in w for w in warnings(evaluate(replace(AUTHOR, eatout_fat=60))))


def test_no_warnings_for_author():
    assert warnings(evaluate(AUTHOR)) == []


def test_key_points_three_sentences():
    pts = key_points(evaluate(AUTHOR))
    assert len(pts) == 3
    assert "1,144" in pts[0]
    assert "8.0" in pts[1]
    assert "103" in pts[2] and "210" in pts[2] and "52" in pts[2]


def test_key_points_nutrition_gap():
    pts = key_points(evaluate(replace(AUTHOR, main_protein=20, main_carbs=20)))
    assert "蛋白質差" in pts[2] and "碳水差" in pts[2]


def test_checks_table():
    rows = checks_table(evaluate(AUTHOR))
    assert len(rows) == 3
    assert all(row["判定"].startswith("✅") for row in rows)


def test_macro_table():
    rows = macro_table(evaluate(AUTHOR).nutrition)
    assert [row["營養素"] for row in rows] == ["蛋白質", "碳水化合物", "脂肪"]
    assert rows[0]["建議範圍(g)"] == "101–126"
    assert all(row["判定"].startswith("✅") for row in rows)


def test_calculation_details_contains_values():
    d = calculation_details(evaluate(AUTHOR))
    assert "2,100" in d and "955.5" in d and "1,144.5" in d and "8.02" in d
    assert "1,942" in d and "MET 5" in d


# ---------------------------------------------------------------------------
# 敏感度表與臨界列標示
# ---------------------------------------------------------------------------

def test_hours_sensitivity_crosses_zero():
    rows = hours_sensitivity(evaluate(AUTHOR), max_hours=12, step=0.5)
    assert rows[0]["每週廚房總工時(h)"] == 0
    assert rows[-1]["每週廚房總工時(h)"] == 12
    assert rows[0]["每週經濟淨效益(元)"] > 0
    assert rows[-1]["每週經濟淨效益(元)"] < 0
    assert len(rows) == 26  # 25 個 0.5 h 格點 + 1 列損益兩平


def test_breakeven_row_inserted_and_highlighted():
    rows = hours_sensitivity(evaluate(AUTHOR), max_hours=12, step=0.5)
    i = breakeven_row_index(rows)
    assert rows[i]["狀態"] == BREAKEVEN_LABEL
    assert rows[i]["每週廚房總工時(h)"] == pytest.approx(8.02, abs=0.005)
    assert rows[i]["每週經濟淨效益(元)"] == 0.0
    assert math.copysign(1, rows[i]["每週經濟淨效益(元)"]) == 1   # 不顯示 -0.0
    assert rows[i - 1]["狀態"] == "賺" and rows[i + 1]["狀態"] == "虧"


def test_breakeven_on_grid_not_duplicated():
    # 產出 = 14 × (150 − 50) = 1,400 元、時薪 350、排隊 0 → 上限剛好 4.0 h，落在格點上
    r = evaluate(replace(AUTHOR, eatout_queue_minutes=0, nutrition_premium=0,
                         cook_cost_per_meal=50, waste_rate=0, hourly_wage=350))
    assert r.breakeven_hours == pytest.approx(4.0)
    rows = hours_sensitivity(r, max_hours=6, step=0.5)
    assert len(rows) == 13
    assert sum(row["狀態"] == BREAKEVEN_LABEL for row in rows) == 1


def test_breakeven_row_falls_back_to_nearest():
    rows = hours_sensitivity(evaluate(AUTHOR), max_hours=4, step=0.5)   # 上限 8.02 不在範圍內
    assert all(row["狀態"] != BREAKEVEN_LABEL for row in rows)
    assert breakeven_row_index(rows) == len(rows) - 1  # 淨效益最接近 0 的是最後一列
    assert breakeven_row_index([]) is None


def test_hours_sensitivity_bad_step():
    assert len(hours_sensitivity(evaluate(AUTHOR), max_hours=2, step=0)) == 5


def test_waste_sensitivity():
    rows = waste_sensitivity(AUTHOR)
    saved = [row["每週實省現金(元)"] for row in rows]
    assert saved == sorted(saved, reverse=True)
    assert rows[0]["每週丟掉的錢(元)"] == 0
    assert rows[1]["自煮單餐實際食材費(元)"] == pytest.approx(68.25, abs=0.05)
    assert rows[1]["吃掉省下的錢(%)"] == "4%"     # 45.5 ÷ 1,190


# ---------------------------------------------------------------------------
# 空畫面引導（自行輸入）
# ---------------------------------------------------------------------------

def test_custom_case_is_empty():
    p = CASES[CUSTOM_CASE]
    assert p is EMPTY_PLAN
    assert p.sex is None and p.age is None and p.weight_kg is None
    assert p.self_meals == 0
    assert p.eatout_price == p.cook_cost_per_meal == p.hourly_wage == p.weekend_prep_hours == 0
    assert p.exercise_frequency == 0 and p.exercise_minutes == 0
    assert all(getattr(p, f) == 0 for f in MACRO_FIELDS)


def test_empty_plan_not_ready():
    assert not is_ready(EMPTY_PLAN)
    todo = input_checklist(EMPTY_PLAN)
    assert len(todo) == 5
    assert not any(done for _, done in todo)


def test_author_ready_and_checklist_complete():
    assert is_ready(AUTHOR)
    assert all(done for _, done in input_checklist(AUTHOR))


REQUIRED = dict(self_lunches=5, eatout_price=150, cook_cost_per_meal=60,
                weekend_prep_hours=2, hourly_wage=300)


def test_ready_without_optional_fields():
    p = replace(EMPTY_PLAN, **REQUIRED)
    assert is_ready(p)
    assert [done for _, done in input_checklist(p)] == [False, True, True, True, True]  # A 區選填
    assert evaluate(p).health_ok is None


@pytest.mark.parametrize("field", ["self_lunches", "eatout_price", "cook_cost_per_meal",
                                   "weekend_prep_hours", "hourly_wage"])
def test_ready_requires_each_field(field):
    p = replace(EMPTY_PLAN, **REQUIRED)
    assert not is_ready(replace(p, **{field: 0}))


def test_cases_contain_both():
    assert list(CASES) == [CUSTOM_CASE, AUTHOR_CASE]


# ---------------------------------------------------------------------------
# 說明文字要和計算結果一致
# ---------------------------------------------------------------------------

def test_cheaper_time_but_losing_money_is_not_always_worth_it():
    """比外食省時、但食材比外食貴：不能說「任何時薪都划算」。"""
    r = evaluate(replace(AUTHOR, cook_cost_per_meal=200, eatout_queue_minutes=30))
    assert r.net_extra_hours == 0 and r.output_value < 0
    assert r.watershed_wage == 0
    assert "都不划算" in key_points(r)[1] and "任何時薪都划算" not in key_points(r)[1]
    assert "都不划算" in calculation_details(r)


def test_nutrition_sentence_mentions_above_upper_limit():
    r = evaluate(replace(AUTHOR, main_protein=70))
    protein = r.nutrition.macros[0]
    assert r.nutrition.passed and protein.actual_g > protein.target_high_g
    assert "蛋白質高於建議上限" in key_points(r)[2]
    assert "維持體重的熱量" in key_points(r)[2]
    assert "都在建議範圍內" in key_points(evaluate(AUTHOR))[2]


def test_protein_gap_is_converted_into_servings():
    r = evaluate(replace(AUTHOR, breakfast_protein=5, main_protein=10, eatout_protein=5))
    protein = r.nutrition.macros[0]
    gap = protein.target_low_g - protein.actual_g
    assert f"約 {gap / PROTEIN_G_PER_SERVING:.1f} 份" in key_points(r)[2]


def test_waste_definition_matches_formula():
    """損耗率 = 丟掉的 ÷ 吃掉的，和 食材費 × (1 + 損耗率) 一致。"""
    r = evaluate(AUTHOR)
    eaten = r.self_meals * AUTHOR.cook_cost_per_meal
    assert r.waste_spend / eaten == pytest.approx(AUTHOR.waste_rate)
    assert "實際吃掉" in WASTE_EXPLAINER
