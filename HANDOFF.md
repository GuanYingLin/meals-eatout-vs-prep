# HANDOFF：個人三餐外食/自備評估系統

- Repo：https://github.com/GuanYingLin/meals-eatout-vs-prep（`main`，首次 commit `820b464`）
- 線上版：https://meals-eatout-vs-prep.streamlit.app/（Streamlit Community Cloud，GuanYingLin 帳號）
- 交接日期：2026-12-06
- 環境：Python 3.14（anaconda）、streamlit 1.58、pandas 3.0、altair 6.0、pytest 9.0

---

## 1. 專案目標與核心架構

**目標**
- 以「每週」為單位，評估把三餐改成自己煮是否划算，拆成三個帳戶：
  - 現金流：自煮 vs 全外食省多少錢
  - 時間機會成本：煮飯多花的時間 × 個人目前工作時薪，還划不划算
  - 健康營養：每日熱量 ≥ BMR，蛋白質／碳水／脂肪是否在建議範圍
- 產出四種結論：不建議自煮（現金虧損）／建議外包外食（時間成本過高）／財務划算但需補足熱量/營養素／強烈建議自煮。

**檔案結構**
- `engine.py`：純 Python 計算引擎，**不含任何 streamlit**。
  - `UserPlan` dataclass（所有輸入）、`normalize_plan()`（負數/NaN 歸零、每餐別上限 7、選項不合法改回預設）
  - `evaluate()` → `Result`（財務 + 時間 + `NutritionResult`）
  - FITT：`exercise_met()`、`weekly_exercise_kcal()`、`training_load()`；營養：`compute_nutrition()`、`macro_table()`
  - 畫面用文字與表格：`verdict_headline()`、`checks_table()`、`warnings()`、`key_points()`、`calculation_details()`
  - 敏感度：`hours_sensitivity()`（會插入精確損益兩平列）、`breakeven_row_index()`、`waste_sensitivity()`
  - 空畫面判斷：`input_checklist()`（5 大項）、`is_ready()`（必填項）
  - 常數：`CASES`（`自行輸入（清空）`=`EMPTY_PLAN`、`作者範例`）、MET 表、宏量營養素基準、`ASSUMPTIONS_MD`、頁尾資訊
- `app.py`：Streamlit 介面，只收輸入與渲染，全部呼叫 `engine`。
  - session_state 與 `UserPlan` 互轉：`ui_values()`；切換範例用 `apply_case()`（selectbox `on_change`）
  - 每次執行 `importlib.reload(engine)`，避免 Streamlit 熱更新沿用舊 engine
  - `is_ready()` 為 False 時只顯示標題 + 引導框 + 頁尾，然後 `st.stop()`
- `tests/test_engine.py`：77 個 pytest，只測 engine。
- `pytest.ini`：`pythonpath = .`、`testpaths = tests`。
- `requirements.txt`（streamlit/pandas/altair）、`requirements-dev.txt`（+ pytest）、`README.md`（算式與驗收數字）。

**核心算式**（自煮總餐數 = 自煮早 + 午 + 晚，外食 = 21 − 自煮）
- 自煮支出 = 餐數 × 單餐食材費 × (1 + 損耗率)；實省現金 = 餐數 × 外食價 − 自煮支出
- 廚房工時 = 週末備餐 + 餐數 × 每餐分鐘 ÷ 60；淨多花時間 = max(工時 − 餐數 × 排隊分鐘 ÷ 60, 0)
- 產出價值 = 實省現金 + 餐數 × 營養溢價；淨效益 = 產出價值 − 淨多花時間 × 時薪
- 損益兩平工時 = 產出價值 ÷ 時薪 + 省下排隊時間
- TDEE = BMR(Mifflin-St Jeor) × 1.2 + (MET − 1) × 體重 × 時數 × 次數 ÷ 7

## 2. 已完成進度

- [x] engine／app 完全分離，engine 可獨立測試
- [x] 作者範例驗收數字（寫在 README 與測試）：實省 1,144.5 元、隱含時薪 358.3 元/h、淨效益 1,094.5 元、損益兩平 8.02 小時、TDEE 1,942 kcal、P/C/F 103/210/52 g → 強烈建議自煮
- [x] 四種結論分支、蛋白質／碳水／脂肪／熱量各自不足的分支都有測試
- [x] 防呆：工時 0、時薪 0、自煮 0 餐、全 0 計畫、負數、NaN、損耗 > 100%、餐別 > 7、不合法選項、極大值
- [x] FITT 運動消耗（類型 × 強度 MET 表）與訓練負荷分級 → 碳水目標
- [x] 三大宏量營養素檢核（ISSN／ACSM 2016／國健署 DRIs），未填生理資料或營養素時第 ③ 項略過
- [x] 側欄 A–D 四區、預設全部收合；B 區拆成「① 餐數分配」「② 外食 vs 自煮費用」
- [x] 空畫面引導：預設「自行輸入（清空）」，必填項未齊只顯示 5 大項目清單（已填打勾）
- [x] 重點摘要（結論橫幅、三項檢查表、防呆提醒、三句白話、4 張 KPI）、工時 vs 淨效益折線圖（標示目前工時與損益兩平點）
- [x] 計算依據 5 個收合 expander；工時敏感度表的損益兩平列以深青底標示
- [x] 頁尾（作者、GitHub、資料基準、免責聲明），版面風格對齊 `~/Desktop/GitHub/10_本業/作品集_數據分析/catering-startup-risk`
- [x] `pytest` 78/78 通過（含 `test_feedback.py`）；AppTest 驗證過 4 個情境無報錯（空畫面、切作者範例、切回清空、手動填必填項）
- [x] Git 初始化並推上 GitHub `main`（倉庫位於主帳號 GuanYingLin）
- [x] 部署到 Streamlit Community Cloud：https://meals-eatout-vs-prep.streamlit.app/ ，網址已寫進 README

## 3. 踩坑紀錄與限制

**紅線（不要改）**
- `engine.py` 不得 import streamlit；所有計算與文字生成放 engine，app 只渲染。
- 開啟時預設 `自行輸入（清空）`，欄位全為空/0；必填未齊時不顯示任何結果、KPI、圖表。
- 側欄 A–D 與「計算依據」的 expander 一律預設收合。
- 本機是 MacBook Air M1、8GB RAM（見 `~/.claude/CLAUDE.md`）：Python 運算最多 2 個執行緒，指令加
  `OMP_NUM_THREADS=2 VECLIB_MAXIMUM_THREADS=2 taskpolicy -b nice -n 15`；設定檔平行度預設 ≤ 2。

**踩坑與已知做法**
- Streamlit 1.58 的 `use_container_width` 已棄用，一律用 `width="stretch"`。
- Widget 只用 `key`、不傳 `value`，值統一由 session_state 管；切換範例在 `on_change` 回呼內 `session_state.update()`，否則會出現「widget 值與 session_state 衝突」。
- 可留空的欄位（年齡、身高、體重）session_state 存 `None`，數值欄位一律存 float／int，型別混用 number_input 會報錯。
- 熱更新時 Streamlit 只重跑 app.py，engine 可能是舊版 → 保留 `importlib.reload(E)`。
- 敏感度表四捨五入後會出現 `-0.0`，engine 已用 `round(x, 1) + 0.0` 處理。
- AppTest 腳本要在專案根目錄、加 `PYTHONPATH=.` 才 import 得到 engine；`at.header` 會含側欄標題，主畫面請用 `at.main.header`；`ElementList` 不能用 `+` 串接。
- 測試寫錯過兩次（不是程式錯）：極端值案例忘了排隊時間 > 組裝時間時本來就省時；四捨五入後比對要放寬容差。改測試前先手算確認。
- 規格演變：早期耗損率只乘在正餐、早餐另有固定單價；第三版改為「單一自煮平均食材費 × (1 + 損耗率)」，作者範例驗收數字因此從 8.12 h 變 8.02 h。

**資料假設（尚未逐一查證原文）**
- 不運動者蛋白質下限 1.1 g/kg（國健署 DRIs 第八版）為記憶值，未對照原始公告。
- 每餐營養素、MET 值、外食早餐套用外食餐數值，都是粗估。

## 4. 下一步待辦清單（依優先順序）

1. **把 AppTest 腳本收進 repo**：目前只放在暫存資料夾，新增 `tests/test_app.py`（空畫面、切作者範例、切回清空、手動填必填項、側欄 expander 收合）。
2. **查證營養基準原文**：國健署 DRIs 第八版蛋白質與巨量營養素分配範圍、ISSN 2017、ACSM 2016，更新 `ASSUMPTIONS_MD` 與 README 的引用。
3. **實際開瀏覽器檢查畫面**：`streamlit run app.py` 看桌機、手機寬度與深色模式（深青底列、圖表文字顏色），目前只用 AppTest 驗證過，沒看過實際渲染。
4. **加 GitHub Actions CI**：push 時跑 `pytest`。
5. **外食早餐營養值**：目前外食早餐套用外食正餐數值，會高估熱量；考慮新增「外食早餐」餐別。
6. **README 補截圖**（空畫面與作者範例各一張）。
