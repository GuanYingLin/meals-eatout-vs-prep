"""個人三餐外食/自備評估系統｜Streamlit 介面。

只負責收輸入與渲染，所有計算都呼叫 engine.py。
執行：streamlit run app.py
"""
import importlib
import math

from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import engine as E

# Streamlit 更新程式時只重跑 app.py，可能沿用記憶體裡舊版的 engine；每次執行都重新載入
importlib.reload(E)

st.set_page_config(page_title="個人三餐外食/自備評估", layout="wide")
# 深黑極簡數據風：底色與文字色在 .streamlit/config.toml，補充樣式在 theme.css
st.html(f"<style>{Path(__file__).with_name('theme.css').read_text(encoding='utf-8')}</style>")

SEX_OPTIONS = {"未填": None, "男": "male", "女": "female"}
SEX_LABEL = {v: k for k, v in SEX_OPTIONS.items()}
MEAL_KEYS = (("breakfast", "自煮早餐"), ("main", "自煮正餐（午／晚）"), ("eatout", "外食餐"))
OPTIONAL_FLOAT_KEYS = ("age", "height_cm", "weight_kg")  # 可留空（None）
INT_KEYS = ("exercise_frequency", "self_breakfasts", "self_lunches", "self_dinners")
STR_KEYS = ("exercise_intensity", "exercise_type")
FLOAT_KEYS = ("exercise_minutes", "eatout_price", "cook_cost_per_meal", "weekend_prep_hours",
              "assembly_minutes", "eatout_queue_minutes", "hourly_wage", "nutrition_premium",
              *E.MACRO_FIELDS)
CASE_OPTIONS = list(E.CASES)  # 「自行輸入（清空）」排第一，開啟時預設

# 側欄數字欄位的顯示格式（只影響顯示，不影響計算）
FMT_INT = "%.0f"  # 金額、分鐘、公克
FMT_1 = "%.1f"  # 時數、體重

COLOR_LINE = "#38BDF8"  # 淨效益曲線：亮青
COLOR_NOW = "#F9FAFB"  # 目前工時：白
COLOR_BREAKEVEN = "#F87171"  # 損益兩平點：深底上看得清楚的紅
HIGHLIGHT_ROW = "background-color: #0C4A6E; color: #F9FAFB; font-weight: 600"  # 臨界列：深青底白字


# ---------------------------------------------------------------------------
# 欄位值與案例載入
# ---------------------------------------------------------------------------
def ui_values(plan: E.UserPlan) -> dict:
    """把 UserPlan 轉成畫面欄位（session_state）的值。"""
    state = {"sex": SEX_LABEL.get(plan.sex, "未填"),
             "include_health_premium": plan.include_health_premium,
             "waste_rate": round(plan.waste_rate * 100, 2)}  # 畫面用 %，引擎用小數
    for k in OPTIONAL_FLOAT_KEYS:
        v = getattr(plan, k)
        state[k] = None if v is None else float(v)
    for k in INT_KEYS:
        state[k] = int(getattr(plan, k))
    for k in STR_KEYS:
        state[k] = getattr(plan, k)
    for k in FLOAT_KEYS:
        state[k] = float(getattr(plan, k))
    return state


def apply_case():
    """依「範例」選單重設所有欄位：選作者範例時載入，選自行輸入時清空。"""
    st.session_state.update(ui_values(E.CASES[st.session_state.case]))


if "case" not in st.session_state:  # 第一次開啟：預設「自行輸入（清空）」
    st.session_state.case = CASE_OPTIONS[0]
    apply_case()
for _k, _v in ui_values(E.CASES[E.CUSTOM_CASE]).items():
    st.session_state.setdefault(_k, _v)


FEEDBACK_URL = "https://forms.gle/6ZztwHHDLfdjYsfz5"  # 三個工具共用的「工具使用回饋與許願池」Google 表單
FEEDBACK_LABEL = "意見回饋與功能許願"


def footer():
    """頁尾：作者、GitHub、資料基準、免責聲明。"""
    st.divider()
    st.link_button(FEEDBACK_LABEL, FEEDBACK_URL)
    st.caption("想要新功能、發現算錯，或願意匿名分享實際數字，都可以填。回饋僅供工具優化與統計研究使用。")
    st.divider()
    st.caption(f"作者：{E.AUTHOR}｜GitHub：[{E.GITHUB_URL.removeprefix('https://')}]({E.GITHUB_URL})"
               f"｜資料基準：Mifflin-St Jeor 公式、ISSN／ACSM 運動營養立場聲明、國健署 DRIs、"
               f"2026 基本工資時薪 {E.MIN_HOURLY_WAGE_2026} 元｜資料更新：{E.DATA_UPDATED}")
    st.caption(E.DISCLAIMER)


# ---------------------------------------------------------------------------
# 輸入（側欄）
# ---------------------------------------------------------------------------
ss = st.session_state
with st.sidebar:
    st.selectbox("範例", CASE_OPTIONS, key="case", on_change=apply_case,
                 help=f"作者範例：{E.AUTHOR_CASE_DESC}。選「自行輸入（清空）」會清空所有欄位；"
                      "載入後仍可修改任何欄位。")
    st.header("三餐計畫")

    with st.expander("A. 生理與運動基準（FITT）", expanded=False):
        st.caption("選填。性別、年齡、身高、體重都填（且 D 區有每餐營養素）才會評估營養。")
        st.radio("性別", list(SEX_OPTIONS), key="sex", horizontal=True)
        c1, c2, c3 = st.columns(3)
        c1.number_input("年齡", 0.0, 120.0, step=1.0, format=FMT_INT, key="age", placeholder="30")
        c2.number_input("身高 cm", 0.0, 250.0, step=1.0, format=FMT_INT, key="height_cm",
                        placeholder="167")
        c3.number_input("體重 kg", 0.0, 300.0, step=0.5, format=FMT_1, key="weight_kg",
                        placeholder="63")
        st.markdown("**運動習慣（FITT 原則）**")
        c1, c2 = st.columns(2)
        c1.number_input("F 頻率：每週幾次", 0, 14, step=1, key="exercise_frequency",
                        help="不運動填 0。")
        c2.number_input("T 時間：每次幾分鐘", 0.0, 300.0, step=5.0, format=FMT_INT,
                        key="exercise_minutes", help="不含熱身前的通勤與休息。")
        st.selectbox("I 強度", list(E.INTENSITIES), key="exercise_intensity",
                     format_func=E.INTENSITIES.get, help="用「說話測試」判斷：越喘強度越高。")
        st.selectbox("T 類型", list(E.EXERCISE_TYPES), key="exercise_type",
                     format_func=lambda k: E.EXERCISE_TYPES[k]["label"],
                     help="類型 × 強度決定 MET 值，用來估算運動消耗。")
        if ss.exercise_frequency and ss.exercise_minutes and ss.weight_kg:
            kcal = E.weekly_exercise_kcal(ss.weight_kg, ss.exercise_frequency, ss.exercise_minutes,
                                          ss.exercise_type, ss.exercise_intensity)
            st.caption(f"MET {E.exercise_met(ss.exercise_type, ss.exercise_intensity):g}，"
                       f"每週運動約多消耗 {kcal:,.0f} kcal（每日 {kcal / 7:,.0f} kcal）。")

    with st.expander("B. 每週三餐分配與餐費成本", expanded=False):
        st.markdown(f"**① 每週餐數分配（總計 {E.MEALS_PER_WEEK} 餐）**")
        st.caption(f"早餐、午餐、晚餐各 {E.MEALS_PER_SLOT} 餐。填自己煮的餐數，其餘自動算外食。")
        c1, c2, c3 = st.columns(3)
        c1.number_input("自煮早餐", 0, E.MEALS_PER_SLOT, step=1, key="self_breakfasts")
        c2.number_input("自煮午餐", 0, E.MEALS_PER_SLOT, step=1, key="self_lunches")
        c3.number_input("自煮晚餐", 0, E.MEALS_PER_SLOT, step=1, key="self_dinners")
        self_total = ss.self_breakfasts + ss.self_lunches + ss.self_dinners
        st.caption(f"自煮 **{self_total}** 餐＋外食 **{E.MEALS_PER_WEEK - self_total}** 餐"
                   f"（自動計算）＝ {E.MEALS_PER_WEEK} 餐")

        st.markdown("**② 外食 vs 自煮費用**")
        st.caption("如果吃外面")
        st.number_input("外食平均單餐餐費（元）", 0.0, 5_000.0, step=10.0, format=FMT_INT,
                        key="eatout_price", help="這些自煮餐如果改吃外面，平均一餐多少錢。")
        st.caption("如果自己煮")
        c1, c2 = st.columns(2)
        c1.number_input("自煮平均單餐食材費（元）", 0.0, 5_000.0, step=5.0, format=FMT_INT,
                        key="cook_cost_per_meal",
                        help="一餐用掉的食材錢，例：雞胸、白飯、蔬菜、油鹽。早餐與正餐請抓平均。")
        c2.number_input("食材浪費／損耗率（%）", 0.0, 100.0, step=1.0, key="waste_rate",
                        help=E.WASTE_EXPLAINER)

    with st.expander("C. 每週廚房工時與外食排隊時間", expanded=False):
        st.caption("自己煮要花的時間，對照吃外面要花的時間。")
        st.number_input("週末集中備餐／烹飪（小時／週）", 0.0, 40.0, step=0.5, format=FMT_1,
                        key="weekend_prep_hours", help="採買、洗切、烹煮、分裝便當的總時數。")
        st.number_input("平日每餐加熱、裝盤、清洗（分鐘／餐）", 0.0, 240.0, step=1.0, format=FMT_INT,
                        key="assembly_minutes", help="每一份自煮餐吃之前與吃完後要花的時間。")
        st.number_input("外食每餐排隊＋通勤（分鐘／餐）", 0.0, 240.0, step=1.0, format=FMT_INT,
                        key="eatout_queue_minutes",
                        help="走去店家、排隊、等餐、走回來；每一份自煮餐都省下這段時間。")

    with st.expander("D. 時間價值與每餐三大宏量營養素", expanded=False):
        st.number_input("個人目前工作時薪（估算，元）", 0.0, 100_000.0, step=10.0, format=FMT_INT,
                        key="hourly_wage",
                        help=f"參考：2026 年基本工資時薪 {E.MIN_HOURLY_WAGE_2026} 元。月薪族可用月薪 ÷ 176 小時估算。")
        st.caption("僅用於計算「煮飯時間的機會成本」，判斷把時間拿來煮飯划算，還是上班／接案划算。")
        st.checkbox("納入健康資本溢價", key="include_health_premium")
        st.number_input("自煮單餐營養溢價（元）", 0.0, 1_000.0, step=5.0, format=FMT_INT,
                        key="nutrition_premium", disabled=not ss.include_health_premium,
                        help="外食要補足高蛋白與深綠色蔬菜，每餐需多花的錢。")
        st.markdown("**每餐三大宏量營養素（g）**")
        st.caption("熱量自動換算：蛋白質×4 + 碳水×4 + 脂肪×9。問號內有常見餐點參考值。")
        for meal, label in MEAL_KEYS:
            ref = E.MEAL_MACRO_DEFAULTS[meal]
            ref_text = (f"參考：{ref['example']}，約蛋白質 {ref['protein']:.0f} g、"
                        f"碳水 {ref['carbs']:.0f} g、脂肪 {ref['fat']:.0f} g。")
            kcal = E.macro_kcal(ss[f"{meal}_protein"], ss[f"{meal}_carbs"], ss[f"{meal}_fat"])
            st.caption(f"{label}｜約 {kcal:,.0f} kcal")
            c1, c2, c3 = st.columns(3)
            c1.number_input("蛋白質", 0.0, 300.0, step=1.0, format=FMT_INT,
                            key=f"{meal}_protein", help=ref_text)
            c2.number_input("碳水", 0.0, 500.0, step=1.0, format=FMT_INT,
                            key=f"{meal}_carbs", help=ref_text)
            c3.number_input("脂肪", 0.0, 300.0, step=1.0, format=FMT_INT,
                            key=f"{meal}_fat", help=ref_text)

plan = E.UserPlan(
    sex=SEX_OPTIONS[ss.sex], age=ss.age, height_cm=ss.height_cm, weight_kg=ss.weight_kg,
    exercise_frequency=ss.exercise_frequency, exercise_intensity=ss.exercise_intensity,
    exercise_minutes=ss.exercise_minutes, exercise_type=ss.exercise_type,
    self_breakfasts=ss.self_breakfasts, self_lunches=ss.self_lunches, self_dinners=ss.self_dinners,
    eatout_price=ss.eatout_price, cook_cost_per_meal=ss.cook_cost_per_meal,
    waste_rate=ss.waste_rate / 100,
    weekend_prep_hours=ss.weekend_prep_hours, assembly_minutes=ss.assembly_minutes,
    eatout_queue_minutes=ss.eatout_queue_minutes,
    hourly_wage=ss.hourly_wage, include_health_premium=ss.include_health_premium,
    nutrition_premium=ss.nutrition_premium,
    **{f: ss[f] for f in E.MACRO_FIELDS},
)

# ---------------------------------------------------------------------------
# 輸出
# ---------------------------------------------------------------------------
st.title("個人三餐外食/自備評估系統")
st.caption("時間、餐費與營養的損益點：以每週為單位，比較自己煮與吃外面的現金、時間與營養。")
st.caption("在左側欄輸入你的三餐計畫或切換範例（手機請點左上角 »）。")

if not E.is_ready(plan):
    todo = E.input_checklist(plan)
    st.info("**請在左側欄填寫以下 5 大項目**\n"
            + "\n".join(f"- {'✓' if done else '☐'} {item}" for item, done in todo)
            + "\n\n點開側欄各區塊即可手動輸入；A 區與每餐營養素為選填。"
              f"不知道怎麼填？可以先在「範例」選單切換至「{E.AUTHOR_CASE}」查看完整試算，"
              "再把數字改成自己的。欄位旁的問號有說明與參考值。")
    footer()
    st.stop()

r = E.evaluate(plan)
n = r.nutrition

# ===========================================================================
# 重點摘要
# ===========================================================================
st.header("重點摘要")
show = {
    E.Verdict.CASH_LOSS: st.error,
    E.Verdict.OUTSOURCE: st.warning,
    E.Verdict.FIX_NUTRITION: st.warning,
    E.Verdict.STRONG_COOK: st.success,
}[r.verdict]
show(f"**{E.verdict_headline(r)}**")

st.dataframe(pd.DataFrame(E.checks_table(r)), hide_index=True, width="stretch")
with st.expander("結論規則"):
    st.markdown("第 ① 項未通過為「不建議自煮」；第 ① 項通過、第 ② 項未通過為「建議外包外食」；"
                "①② 通過、第 ③ 項未通過為「財務划算，但需補足熱量/營養素」；全部通過為「強烈建議自煮」。"
                "第 ③ 項要求每日熱量 ≥ BMR，且蛋白質、碳水達建議下限、脂肪占比在範圍內；"
                "生理資料或每餐營養素未填時略過，不影響前兩項的結論。")

for w in E.warnings(r):
    st.warning(w)

st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(E.key_points(r), start=1)))

k1, k2, k3, k4 = st.columns(4)
k1.metric("每週實省現金", E.fmt_money(r.cash_saved), f"年省約 {E.fmt_money(r.cash_saved * 52)}",
          help="同餐數改吃外食的支出 − 自煮總食材支出。沒有扣瓦斯、水電與廚具折舊，實際會少一些。")
k2.metric("廚房隱含時薪", f"{E.fmt_money(r.implied_wage)}/h",
          f"{r.implied_wage - r.plan.hourly_wage:+,.0f} 元 vs 工作時薪",
          help="廚房產出總價值 ÷ 每週廚房總工時，是平均值。"
               "划不划算要看「時薪分水嶺」：它只算比外食多花的時間，所以隱含時薪低於工作時薪，第 ② 項仍可能通過。")
k3.metric("損益兩平工時上限",
          "無上限" if math.isinf(r.breakeven_hours) else f"{r.breakeven_hours:.1f} 小時",
          None if math.isinf(r.breakeven_hours)
          else f"{r.breakeven_hours - r.kitchen_hours:+.1f} 小時緩衝",
          help="每週廚房總工時超過此值就開始虧")
k4.metric("每週經濟淨效益", E.fmt_money(r.net_benefit),
          help="廚房產出總價值 − 淨多花時間 × 工作時薪")

# ===========================================================================
# 圖表分析
# ===========================================================================
st.subheader("圖表分析：每週廚房總工時 vs 每週經濟淨效益")
x, y = "每週廚房總工時(h)", "每週經濟淨效益(元)"
sens = pd.DataFrame(E.hours_sensitivity(r, step=0.25))
label_color = "#FAFAFA" if st.context.theme.type == "dark" else "#31333F"  # 跟著深淺色主題
layers = [
    alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(strokeDash=[4, 4], color="#6B7280")
    .encode(y="y:Q"),
    alt.Chart(sens).mark_line(strokeWidth=3, color=COLOR_LINE).encode(
        x=alt.X(f"{x}:Q", title="每週廚房總工時（小時）"),
        y=alt.Y(f"{y}:Q", title="每週經濟淨效益（元）"),
        tooltip=[x, y]),
    alt.Chart(pd.DataFrame({x: [r.kitchen_hours], y: [r.net_benefit], "標記": ["目前工時"]}))
    .mark_point(size=120, filled=True, color=COLOR_NOW)
    .encode(x=f"{x}:Q", y=f"{y}:Q", tooltip=["標記", x, y]),
]
if math.isfinite(r.breakeven_hours) and r.plan.hourly_wage > 0:
    be = pd.DataFrame({x: [r.breakeven_hours], y: [0.0],
                       "標記": [f"損益兩平 {r.breakeven_hours:.2f} 小時"]})
    layers += [
        alt.Chart(be).mark_point(size=160, filled=True, shape="diamond", color=COLOR_BREAKEVEN)
        .encode(x=f"{x}:Q", y=f"{y}:Q", tooltip=["標記", x]),
        alt.Chart(be).mark_text(dy=-14, fontSize=12, color=label_color)
        .encode(x=f"{x}:Q", y=f"{y}:Q", text="標記"),
    ]
st.altair_chart(alt.layer(*layers).properties(height=320), width="stretch")
st.caption("工時低於「省下的外食排隊通勤時間」時，自煮不額外花時間，曲線呈水平；"
           "超過後每多 1 小時扣一次工作時薪。紅色菱形為損益兩平點。")

# ===========================================================================
# 計算依據
# ===========================================================================
st.divider()
st.header("計算依據")
st.caption("每一塊回答一個問題，點開想看的部分。")

with st.expander("這些數字是怎麼算出來的？（完整算式與代入值明細）"):
    st.markdown(E.calculation_details(r))

with st.expander("如果這週突然變忙、備餐超時，幾小時會開始虧錢？（工時敏感度表）"):
    if math.isinf(r.breakeven_hours):
        st.markdown("工作時薪為 0，時間不計成本，任何工時都不會虧。")
    else:
        st.markdown(f"每週廚房總工時超過 **{r.breakeven_hours:.2f} 小時** 就開始虧錢"
                    f"（目前 {r.kitchen_hours:.2f} 小時）。深青底列為損益兩平的臨界點。")
    rows = E.hours_sensitivity(r, step=0.5)
    hi = E.breakeven_row_index(rows) if math.isfinite(r.breakeven_hours) else None
    df = pd.DataFrame(rows)
    styled = df.style.apply(
        lambda row: [HIGHLIGHT_ROW if row.name == hi else "" for _ in row], axis=1
    ).format({"每週廚房總工時(h)": "{:.2f}", "每週經濟淨效益(元)": "{:,.1f}"})
    st.dataframe(styled, hide_index=True, width="stretch")

with st.expander("食材沒吃完或放到過期，會吃掉多少省下的錢？（損耗率敏感度分析）"):
    st.markdown(E.WASTE_EXPLAINER)
    st.caption("下表其他條件維持目前設定；「吃掉省下的錢」= 每週丟掉的錢 ÷ 零損耗時的每週實省現金。")
    st.dataframe(pd.DataFrame(E.waste_sensitivity(r.plan)), hide_index=True, width="stretch")

with st.expander("我的三餐熱量與三大營養素夠不夠？（FITT 運動消耗、BMR / TDEE 與宏量營養素）"):
    if n.evaluated:
        p = r.plan
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("BMR 基礎代謝", f"{n.bmr:,.0f} kcal")
        c2.metric("每日運動消耗", f"{n.exercise_kcal_day:,.0f} kcal",
                  help="FITT：(MET − 1) × 體重 × 單次時數 × 每週次數 ÷ 7")
        c3.metric("TDEE 每日總消耗", f"{n.tdee:,.0f} kcal", f"活動係數 {n.activity_factor:.2f}",
                  delta_color="off")
        c4.metric("每日預估攝取", f"{n.daily_kcal:,.0f} kcal", f"{n.daily_kcal - n.tdee:+,.0f} vs TDEE",
                  delta_color="off")
        if p.exercise_frequency and p.exercise_minutes:
            st.caption(f"FITT：每週 {p.exercise_frequency} 次 × {p.exercise_minutes:.0f} 分鐘，"
                       f"{E.EXERCISE_TYPES[p.exercise_type]['label']}，強度{E.INTENSITIES[p.exercise_intensity]}"
                       f"（MET {E.exercise_met(p.exercise_type, p.exercise_intensity):g}）"
                       f"→ {E.TRAINING_LOAD_LABEL[n.load]}。")
        else:
            st.caption("FITT：未填運動習慣，以不運動計算（TDEE = BMR × 1.2）。")
        st.markdown("**三大宏量營養素檢核**")
        st.dataframe(pd.DataFrame(E.macro_table(n)), hide_index=True, width="stretch")
    else:
        st.info("尚未填寫完整生理資料（A 區）或每餐三大營養素（D 區），第 ③ 項略過。"
                f"目前估計每日 {n.daily_kcal:,.0f} kcal（蛋白質 {n.daily_protein:.0f} g、"
                f"碳水 {n.daily_carbs:.0f} g、脂肪 {n.daily_fat:.0f} g）。")
    st.markdown("**餐盤拆解（每週）**")
    st.dataframe(pd.DataFrame(n.weekly_breakdown), hide_index=True, width="stretch")

with st.expander("系統假設與營養學資料來源（Mifflin-St Jeor、FITT、ISSN／ACSM／國健署 DRIs 與基本工資基準）"):
    st.markdown(E.ASSUMPTIONS_MD)

footer()
