#!/usr/bin/env python3
"""effective_trials_2026-12-26.py — 「N 個彼此相關的候選 ≈ 幾次獨立檢定」的捷徑，與重抽法差多少（2026-12-26）

問題：一篇論文（SSRN 7730618，只讀到摘要）主張 50 個相關 0.8 的策略變體約等於 10 次獨立檢定，一年資料下最佳者的夏普門檻是 2.79，
當成 50 次獨立則是 3.28（反推：雙尾 Šidák，N=50 → z≈3.28；N≈10 → z≈2.8，一年資料夏普標準誤 ≈ 1）。這份腳本
(A) 實作五個「有效檢定次數」估計式；(B) 用蒙地卡羅在虛無假設下找標準答案，驗上面的說法；
(C) 套到 vol_target_robustness_2026-11-20.py 的 16 組波動目標（3 標的 × 3 時段），比 Bonferroni／Šidák(N_eff)／White reality check；
(D) 套到 trend_switch_ema_macd_2026-11-16.py 的 32 個趨勢開關候選；(E) Bailey–López de Prado 期望最大夏普的試驗次數用法；
(E-2) 四支用 Bonferroni 運氣線的腳本，換成有效次數會不會翻（靜態表，資料日期 2026-12-26）。

做法（事先寫定；2026-12-26 複驗後修訂，修訂處標「複驗」）：
- A：輸入相關矩陣 R（N×N，特徵值 λ，負的截為 0；複驗：取整數部分前先 np.round(λ, 8)，避免 12.999… 被取成 12）：
  1 平均相關式 N(1−ρ̄)+ρ̄；2 Cheverud–Nyholt 1+(N−1)(1−Var(λ)/N)（Var 用樣本變異數 ddof=1）；3 Li–Ji Σ[I(λ≥1)+(λ−floor(λ))]；
  4 Galwey (Σ√λ)²/Σλ；5 參與比 (Σλ)²/Σλ²（等相關下收斂到 1/ρ²、與 N 無關，系統性偏低）。
- B：虛無（真實夏普 0）、N 個等相關 ρ、T 個日報酬；每次模擬算各策略年化夏普，取 max（單尾）與 max|·|（雙尾），取 95 百分位。
  複驗：每格跑 10 組種子、每組 20,000 次；門檻 = 10 組平均，蒙地卡羅標準誤 = 10 組標準差 ÷ √10；N* 區間 = 門檻 ±1.96 標準誤各自反解。
  N ∈ {16,32,50}、ρ ∈ {0,0.5,0.8,0.9,0.95}、T=252；另 T=1260 一格（N=50, ρ=0.8）；
  複驗加兩格對照（N=50、ρ=0.8、T=252）：多元 t 分布自由度 4（同日共用尺度、變異數標準化為 1）、共同 GARCH(1,1)（ω 0.02、α 0.08、β 0.90）。
  隱含 N* = 使 Šidák 門檻 z(1−(1−0.95^(1/N*))/sides)×SE 等於模擬 95 百分位的 N*（SE = 模擬出的單一策略夏普標準差；sides=1 單尾、2 雙尾；二分法解、可為小數）。
  另做「直接抽夏普估計值 ~ MVN(0, SE²·R)」的捷徑驗證（C 段第 6 點用同一個函式）。
- C：資料處理、expo()、成本（每次調整 10bp）與 16 組格子照抄 vol_target_robustness_2026-11-20.py；三標的（半導體＝SMH 接 ^SOX、QQQ、SPY）
  × 三時段（全期、2009 前、2010 後）。主動報酬 d_k = x_k − BH。檢定統計量 ΔSR_k = SR(x_k) − SR(BH)（年化、扣無風險，同原腳本 met）與 ΔCalmar_k。
  另建「同曝險固定配置」s_k = ē_k·BH + (1−ē_k)·無風險（ē_k = 該時段平均曝險、無成本，同原腳本 st）。
  定常重抽（Politis–Romano，平均區塊 21／63／126／252 日，5,000 次，圓形），16 條策略 + BH + 16 條固定配置 + 無風險利率共用同一組時間索引。
  ΔSharpe：維持原法——置中在觀察值，max_k(ΔSR*_k − ΔSR_k) 的分布 → 觀察 max_k ΔSR_k 的 reality check p；未校正單尾 p = P(ΔSR*_k − ΔSR_k ≥ ΔSR_k)；皆 (1+計數)/(B+1)。
  複驗：ΔCalmar 的重抽平均與觀察值差很遠（區塊重抽對最大回撤這類路徑統計量不一致），改列五個 p 只當描述：置中在觀察值、置中在重抽平均、
    各組標準化（置中在觀察值、除以各組重抽標準差）、對照改成同曝險固定配置（置中在觀察值／置中在重抽平均）。
  複驗：Šidák 的 N_eff 列兩種——主動報酬 d 的相關矩陣、區塊 21 日重抽出來的統計量（ΔSR*／ΔCalmar*）之間的相關矩陣；後者才對應被檢定的東西。
  複驗：刪掉原「重抽隱含 N*」（置中在觀察值、除以 16 組平均標準差，兩者都錯），改成各組標準化、置中在重抽平均後 max 的 95 百分位反解單尾 Šidák。
  複驗：加「曝險較低能解釋多少 Calmar 改善」表 =（固定配置 Calmar − BH Calmar）÷（策略 Calmar − BH Calmar），以 ΔCalmar 最佳組計。
  48 組合併：三標的共同期間（QQQ 2000-11 起）的 48×48 主動報酬相關矩陣；複驗：另列同平均相關的等相關矩陣與「標的內／跨標的」兩值的區塊矩陣，各自的 N*。
  第 6 點以實際相關矩陣產生多元常態夏普估計值，SE = sqrt(252/T)（T=該時段交易日數）。
- D：重用 trend_switch 腳本的函式取 32 個候選在 W1／W2／全期（複驗補）的日報酬與買進持有，算主動報酬相關矩陣；
  p 值 = 該腳本的 Calmar 增益圓形位移置換 p（副：Sharpe 差 p）。相關矩陣取各候選共同有資料的交易日（IGV／P0 W1 自 2002-07 起）。
  複驗：比較表改成同一水準並列（α=0.05 與 0.10：未校正、BH、Bonferroni、Šidák 各 N_eff）；列「最小 p 要過時 N_eff 的上限」；列 W2 年化報酬差最接近原腳本 −2pp 及格線者。
- E：SR0 = sqrt(V)·((1−γ)Φ⁻¹(1−1/N) + γΦ⁻¹(1−1/(N·e)))，γ=0.5772…。複驗：V = 2010 後 ΔSharpe 的重抽抽樣變異（區塊 21 日、16 組平均），
  N = ΔSR* 相關矩陣的五個 N_eff（< 1.5 不印，公式只在 N 大時成立），並列實際最佳 ΔSharpe；原版（V = 16 組絕對夏普的橫斷面變異）降為附註。

已知限制：B 的蒙地卡羅不含報酬自相關；C 的重抽是定常區塊（保留短期自相關，不保留長記憶），對 Calmar 不一致；
  MVN 捷徑把「夏普估計值的相關」當成「報酬相關」；C 第 6 點的 SE 用單一夏普的 sqrt(252/T)，不是 ΔSR 的標準誤（N* 與尺度無關，門檻數字的絕對值才受影響）。

用法：python3 tools/backtests/effective_trials_2026-12-26.py [--refresh] [--skip-c]
  價格快取 data/effective_trials_2026-12-26.px.pkl（首跑下載）；D 讀 data/trend_switch_ema_macd_2026-11-16.px.pkl；輸出同時寫 data/effective_trials_2026-12-26.out.txt。

首跑結論（2026-12-26；Sonnet 首版 → Opus 複驗抓到 4 個錯並修正後重跑）：
- 論文的說法成立：50 個相關 0.8 的策略，最佳者雙尾 95% 門檻模擬值 2.842±0.004（論文 2.79；當成獨立 50 次是 3.30），隱含有效次數約 11。
  厚尾（t 自由度 4）與波動叢聚下門檻差 <0.03。
- 估計式：平均相關式與 Li–Ji 最接近模擬答案；Cheverud–Nyholt、Galwey 偏高；參與比在等相關下收斂到 1/ρ²（與 N 無關），嚴重偏低、不要用。
  相關矩陣有區塊結構時（三個標的各 16 組）平均相關式會高估一倍（12.7 對隱含 6–8）。
- 有效次數要用「被檢定的統計量之間的相關」算，不是報酬相關：波動目標 16 組用主動報酬相關是 2–4 次，用重抽出來的 ΔSharpe 相關是約 5 次。
- 波動目標 16 組（2010 後）：最佳組 ΔSharpe +0.045～+0.082，reality check p 0.23–0.47，不顯著；期望最大值（N≈5）0.08–0.10，實際最佳只有 QQQ 碰到。
  ΔCalmar 不能檢定：區塊重抽重現不了觀察到的改善（QQQ 觀察 +0.280、重抽平均 +0.007～+0.093），四種算法的 p 從 0.006 到 0.19，不得引用為顯著。
  Calmar 改善只有 1–9% 能用「曝險較低」解釋，其餘來自什麼時候少抱＝重抽會破壞的路徑結構 → 只能靠 policy_shadow 的前瞻紀錄裁決。
- 趨勢開關 32 候選：2010 後窗最小 p 0.0235，有效次數要 ≤2.15 才過 0.05（實際約 5–6），0 個過；且 32 個候選年化全部少賺 >2pp（最好 −2.3pp），否決不靠檢定。
  同一水準下 BH 與「Šidák＋有效次數」過關個數相近（2000–2009 窗 α 0.05：7 對 6–7）；先前「BH 17 個」是 q<0.10 的數字。
- 四支用 Bonferroni 運氣線的研究（semi_cycle、tw_revenue、ipo_lockup、fadacai-tw index_event_study）主規格 t 全部 <1.96，任何有效次數都翻不了。
- 裁決：不改任何既有結論、不回頭重算已否決的規則。兩個 repo 都沒用 Deflated Sharpe，無處可接。以後新的參數掃描可多列一欄有效次數
  （平均相關式或 Li–Ji，用統計量相關）當參考；現行 BH 不換。
"""
import os, sys, warnings, time, importlib.util
from statistics import NormalDist
from multiprocessing import Pool
import numpy as np, pandas as pd

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__)); DATA = os.path.join(HERE, "data")
NAME = "effective_trials_2026-12-26"
OUT = os.path.join(DATA, NAME + ".out.txt"); CACHE = os.path.join(DATA, NAME + ".px.pkl")
ND = NormalDist(); ZINV = ND.inv_cdf
SEED = 20261226
NSIM = 20000; NSEED = 10; NBOOT = 5000; BLOCKS = (21, 63, 126, 252)
EST_NAMES = ["平均相關式", "Cheverud–Nyholt", "Li–Ji", "Galwey", "參與比"]
NPROC = max(1, min(10, (os.cpu_count() or 2) - 1))
CAL_WARN = "區塊重抽對最大回撤這類路徑統計量不一致，以下只當描述，不得引用為顯著"


class Tee:
    def __init__(self, *fs): self.fs = fs
    def write(self, s):
        for f in self.fs: f.write(s)
    def flush(self):
        for f in self.fs: f.flush()


# ══════════════════════════ A 段：有效檢定次數估計式 ══════════════════════════
def neff_all(R):
    R = np.asarray(R, float); N = R.shape[0]
    lam = np.clip(np.linalg.eigvalsh((R + R.T) / 2), 0, None)
    rbar = (R.sum() - np.trace(R)) / (N * (N - 1))
    cn = 1 + (N - 1) * (1 - lam.var(ddof=1) / N)
    lr = np.round(lam, 8)
    lj = float(np.sum((lr >= 1).astype(float) + (lr - np.floor(lr))))
    gw = float(np.sqrt(lam).sum() ** 2 / lam.sum())
    pr = float(lam.sum() ** 2 / (lam ** 2).sum())
    return [N * (1 - rbar) + rbar, cn, lj, gw, pr]


def corr_stats(R):
    N = R.shape[0]; off = R[~np.eye(N, dtype=bool)]
    return float(off.mean()), float(off.min())


def sidak_thr(neff, sides, se=1.0, level=0.95):
    return ZINV(1 - (1 - level ** (1 / neff)) / sides) * se


def solve_nstar(q, sides, se=1.0, level=0.95, hi=1e5):
    """回傳 (值, 旗標)。q 為模擬 95 百分位。"""
    if q <= sidak_thr(1.0, sides, se, level): return 1.0, "≤1"
    if q >= sidak_thr(hi, sides, se, level): return float("nan"), f">{hi:.0e}"
    lo_, hi_ = 1.0, hi
    for _ in range(80):
        mid = np.sqrt(lo_ * hi_)
        if sidak_thr(mid, sides, se, level) < q: lo_ = mid
        else: hi_ = mid
    return float(np.sqrt(lo_ * hi_)), ""


def fnum(x, nd=1, flag=""):
    return f"{x:.{nd}f}{flag}" if not np.isnan(x) else f"NA{flag}"


def nstar_str(q, se_q, sides, se):
    v, f = solve_nstar(q, sides, se); lo, _ = solve_nstar(q - 1.96 * se_q, sides, se); hi, _ = solve_nstar(q + 1.96 * se_q, sides, se)
    return f"{fnum(v, 2, f)} [{fnum(lo, 2)}, {fnum(hi, 2)}]"


# ══════════════════════════ B 段：蒙地卡羅 ══════════════════════════
def sim_cell(args):
    N, rho, T, nsim, seed, kind = args
    rng = np.random.default_rng(seed)
    chunk = max(20, int(4e6 // (T * N)))
    mx = []; mxa = []; ss = 0.0; ss2 = 0.0; cnt = 0
    a, b = np.sqrt(rho), np.sqrt(1 - rho)
    done = 0
    while done < nsim:
        c = min(chunk, nsim - done)
        x = b * rng.standard_normal((c, T, N))
        if rho > 0: x += a * rng.standard_normal((c, T, 1))
        if kind == "t4":   # 多元 t（自由度 4）：同日共用 χ² 尺度，變異數標準化為 1
            w = rng.chisquare(4, (c, T, 1)) / 4; x = x / np.sqrt(w) * np.sqrt(0.5)
        elif kind == "garch":   # 共同 GARCH(1,1) 波動乘數（所有策略同一條），長期變異數標準化為 1
            om, al, be = 0.02, 0.08, 0.90; hbar = om / (1 - al - be)
            eps = rng.standard_normal((c, T)); h = np.empty((c, T)); h[:, 0] = hbar
            for t in range(1, T): h[:, t] = om + al * h[:, t - 1] * eps[:, t - 1] ** 2 + be * h[:, t - 1]
            x = x * np.sqrt(h / hbar)[:, :, None]
        sr = x.mean(1) / x.std(1, ddof=1) * np.sqrt(252)
        mx.append(sr.max(1)); mxa.append(np.abs(sr).max(1))
        ss += sr.sum(); ss2 += (sr ** 2).sum(); cnt += sr.size; done += c
    mx = np.concatenate(mx); mxa = np.concatenate(mxa)
    se = np.sqrt(ss2 / cnt - (ss / cnt) ** 2)
    return dict(N=N, rho=rho, T=T, kind=kind, q1=float(np.percentile(mx, 95)), q2=float(np.percentile(mxa, 95)), se=float(se))


def sim_mvn(R, nsim=NSIM, seed=SEED):
    """夏普估計值 ~ MVN(0, R)（單位 SE=1）。回傳 (q1, q2)。"""
    R = (np.asarray(R, float) + np.asarray(R, float).T) / 2
    w, V = np.linalg.eigh(R); L = V * np.sqrt(np.clip(w, 0, None))
    rng = np.random.default_rng(seed); z = rng.standard_normal((nsim, R.shape[0])) @ L.T
    return float(np.percentile(z.max(1), 95)), float(np.percentile(np.abs(z).max(1), 95))


def equicorr(N, rho):
    return (1 - rho) * np.eye(N) + rho * np.ones((N, N))


KIND_LAB = {"normal": "常態", "t4": "多元 t 自由度 4", "garch": "共同 GARCH"}


def run_B():
    print("=" * 120)
    print(f"B 段　蒙地卡羅標準答案（虛無假設、等相關日報酬、每格 {NSEED} 組種子 × {NSIM:,} 次、95 百分位）")
    print("門檻 = 10 組種子平均，± 後為蒙地卡羅標準誤（10 組標準差 ÷ √10）；Šidák 單尾 sides=1、雙尾 sides=2；N* = 隱含有效次數，[ ] 為門檻 ±1.96 標準誤反解的區間")
    base = [(N, rho, 252, "normal") for N in (16, 32, 50) for rho in (0.0, 0.5, 0.8, 0.9, 0.95)]
    base += [(50, 0.8, 1260, "normal"), (50, 0.8, 252, "t4"), (50, 0.8, 252, "garch")]
    kc = {"normal": 0, "t4": 1, "garch": 2}
    tasks = [(N, rho, T, NSIM, hash_seed(N, rho, T, kc[k], s), k) for (N, rho, T, k) in base for s in range(NSEED)]
    t0 = time.time()
    with Pool(NPROC) as p: res = p.map(sim_cell, tasks)
    print(f"（模擬耗時 {time.time() - t0:.0f} 秒）\n")
    agg = {}
    for r in res: agg.setdefault((r["N"], r["rho"], r["T"], r["kind"]), []).append(r)
    rows = []
    for key in base:
        rs = agg[key]; N, rho, T, kind = key
        q1s = np.array([r["q1"] for r in rs]); q2s = np.array([r["q2"] for r in rs]); se = float(np.mean([r["se"] for r in rs]))
        q1, q2 = q1s.mean(), q2s.mean(); e1, e2 = q1s.std(ddof=1) / np.sqrt(len(rs)), q2s.std(ddof=1) / np.sqrt(len(rs))
        n1, f1 = solve_nstar(q1, 1, se); n2, f2 = solve_nstar(q2, 2, se)
        ne = neff_all(equicorr(N, rho))
        print(f"N={N:>2} ρ={rho:<4} T={T:>4} {KIND_LAB[kind]}｜模擬 95 百分位：單尾 {q1:.3f}±{e1:.3f}、雙尾 {q2:.3f}±{e2:.3f}（單一策略夏普 SE {se:.3f}；單次 {NSIM:,} 次的跑次間標準差 單尾 {q1s.std(ddof=1):.3f}、雙尾 {q2s.std(ddof=1):.3f}）")
        print(f"    隱含 N*：單尾 {nstar_str(q1, e1, 1, se)}、雙尾 {nstar_str(q2, e2, 2, se)}")
        if kind == "normal":
            print(f"    {'估計式':<18}{'N_eff':>8}{'Šidák 單尾門檻':>16}{'Šidák 雙尾門檻':>16}")
            for nm, v in zip(EST_NAMES, ne):
                print(f"    {nm:<18}{v:>8.2f}{sidak_thr(v, 1, se):>16.3f}{sidak_thr(v, 2, se):>16.3f}")
            print(f"    {'獨立假設 N':<18}{N:>8.2f}{sidak_thr(N, 1, se):>16.3f}{sidak_thr(N, 2, se):>16.3f}")
        rows.append((N, rho, T, kind, q1, e1, q2, e2, se, n1, f1, n2, f2, ne))
    print("\n彙總表（前 15 列 T=252 常態；其後 T=1260、厚尾、GARCH 對照）")
    print(f"{'N':>3}{'ρ':>6}{'T':>6} {'分布':<14}{'模擬單尾':>13}{'模擬雙尾':>13}{'SE':>7}{'N*單尾':>9}{'N*雙尾':>9}｜" + "".join(f"{nm[:8]:>13}" for nm in EST_NAMES))
    for N, rho, T, kind, q1, e1, q2, e2, se, n1, f1, n2, f2, ne in rows:
        print(f"{N:>3}{rho:>6.2f}{T:>6} {KIND_LAB[kind]:<14}{f'{q1:.3f}±{e1:.3f}':>13}{f'{q2:.3f}±{e2:.3f}':>13}{se:>7.3f}{fnum(n1, 2, f1):>9}{fnum(n2, 2, f2):>9}｜" + "".join(f"{v:>13.2f}" for v in ne))
    pick = lambda N, rho, T, k: next(x for x in rows if x[:4] == (N, rho, T, k))
    r = pick(50, 0.8, 252, "normal"); r5 = pick(50, 0.8, 1260, "normal"); rt = pick(50, 0.8, 252, "t4"); rg = pick(50, 0.8, 252, "garch")
    print(f"\n明確回答：N=50、ρ=0.8、T=252 雙尾 95 百分位門檻模擬值 = {r[6]:.3f}±{r[7]:.3f}（單尾 {r[4]:.3f}±{r[5]:.3f}）；對照論文 2.79（N_eff≈10 的雙尾 Šidák）與 3.28（N=50 獨立的雙尾 Šidák）。"
          f"隱含 N*：雙尾 {nstar_str(r[6], r[7], 2, r[8])}、單尾 {nstar_str(r[4], r[5], 1, r[8])}。")
    print(f"  對照純公式（SE=1）：N_eff=10 雙尾 {sidak_thr(10, 2):.3f}、N=50 雙尾 {sidak_thr(50, 2):.3f}；"
          f"2.79 對應的雙尾 N_eff = {fnum(solve_nstar(2.79, 2)[0], 2)}、3.28 對應 {fnum(solve_nstar(3.28, 2)[0], 2)}。")
    print(f"  T=1260（N=50、ρ=0.8）：模擬雙尾 {r5[6]:.3f}±{r5[7]:.3f}（SE {r5[8]:.3f}）、N*雙尾 {nstar_str(r5[6], r5[7], 2, r5[8])}、N*單尾 {nstar_str(r5[4], r5[5], 1, r5[8])}。")
    print(f"  厚尾與波動叢聚對照（N=50、ρ=0.8、T=252，雙尾）：常態 {r[6]:.3f}±{r[7]:.3f}；多元 t 自由度 4 {rt[6]:.3f}±{rt[7]:.3f}（差 {rt[6] - r[6]:+.3f}）；"
          f"共同 GARCH {rg[6]:.3f}±{rg[7]:.3f}（差 {rg[6] - r[6]:+.3f}）。真實夏普為 0 時夏普估計值的標準誤不受厚尾影響；報酬自相關未測。")
    pr = [(N, rho, neff_all(equicorr(N, rho))[4]) for rho in (0.5, 0.8) for N in (16, 50, 500)]
    print("  參與比在等相關下收斂到 1/ρ²、與 N 無關：" + "；".join(f"N={N} ρ={rho} → {v:.3f}" for N, rho, v in pr)
          + f"（1/0.5² = 4.000、1/0.8² = 1.562）。它量的是變異集中在幾個方向，不是產生極端值的機會數，所以系統性偏低。")
    q1, q2 = sim_mvn(equicorr(50, 0.8), seed=SEED + 1); se = r[8]
    n1, f1 = solve_nstar(q1, 1); n2, f2 = solve_nstar(q2, 2)
    print(f"\nMVN 捷徑驗證（N=50、ρ=0.8，夏普估計值直接抽 MVN(0,R)、SE=1、{NSIM:,} 次）：單尾 {q1:.3f}、雙尾 {q2:.3f}；N* 單尾 {fnum(n1, 2, f1)}、雙尾 {fnum(n2, 2, f2)}"
          f"｜完整模擬（T=252）已換算成 SE 單位：單尾 {r[4] / se:.3f}、雙尾 {r[6] / se:.3f}\n")


def hash_seed(*a):
    return int(np.random.SeedSequence([SEED] + [int(round(float(x) * 1000)) for x in a]).generate_state(1)[0])


# ══════════════════════════ C 段：波動目標 16 組 ══════════════════════════
def met(r, rf):
    eq = np.cumprod(1 + r); c = eq[-1] ** (252 / len(r)) - 1; m = (eq / np.maximum.accumulate(eq) - 1).min(); ex = r - rf
    return c, m, ex.mean() / ex.std() * np.sqrt(252), c / abs(m)


def expo(ret, price, target, lb, trend, thr=0.10):
    vol = ret.rolling(lb).std() * np.sqrt(252); rw = (target / vol).clip(upper=1.0).fillna(1.0)
    wk = rw.where(rw.index.weekday == 4).ffill().fillna(1.0); held = [1.0]
    for v in wk.iloc[1:]: held.append(v if abs(v - held[-1]) >= thr else held[-1])
    e = pd.Series(held, index=ret.index)
    if trend: e = e * (price > price.rolling(200).mean()).astype(float).replace(0.0, 0.5)
    return e.shift(1).fillna(1.0)


def load_px():
    if os.path.exists(CACHE) and "--refresh" not in sys.argv: return pd.read_pickle(CACHE)
    import yfinance as yf
    raw = yf.download(['^SOX', 'SMH', 'QQQ', 'SPY', '^IRX'], period='max', progress=False, auto_adjust=True)['Close']
    os.makedirs(DATA, exist_ok=True); pd.to_pickle(raw, CACHE)
    return raw


GRID = [(tg, lb, tr) for tg in (0.15, 0.20, 0.25, 0.30) for lb in (20, 60) for tr in (False, True)]
GLAB = [f"T{int(tg * 100)} L{lb}{' 趨勢' if tr else ''}" for tg, lb, tr in GRID]


def build_assets(raw):
    rfa = (raw['^IRX'] / 100 / 252).ffill()
    sox = raw['^SOX'].dropna(); rs = raw['SMH'].pct_change().reindex(sox.index); rs = rs.where(rs.notna(), sox.pct_change()).fillna(0)
    ASSETS = {'半導體': (rs['1998-04-09':], sox, rs), 'QQQ': (raw['QQQ'].pct_change().dropna()['2000-11-01':], raw['QQQ'].dropna(), raw['QQQ'].pct_change().fillna(0)),
              'SPY': (raw['SPY'].pct_change().dropna()['1994-01-03':], raw['SPY'].dropna(), raw['SPY'].pct_change().fillna(0))}
    out = {}
    for nm, (r, price, rfull) in ASSETS.items():
        rf = rfa.reindex(r.index).ffill().fillna(0.03 / 252); idx = r.index
        rv_ = r.to_numpy(copy=True); rfv = rf.to_numpy(copy=True); X = []; EXP = []
        for tg, lb, tr in GRID:
            e = expo(rfull, price, tg, lb, tr).reindex(idx).fillna(1.0).to_numpy(copy=True)
            x = e * rv_ + (1 - e) * rfv; x[1:] -= np.abs(np.diff(e)) * 0.001
            X.append(x); EXP.append(e)
        out[nm] = dict(idx=idx, bh=rv_, rf=rfv, X=np.column_stack(X), E=np.column_stack(EXP))
    return out


def boot_task(args):
    """Z 欄位：0–15 策略、16 BH、17–32 同曝險固定配置、33 無風險。共用同一組定常重抽索引。"""
    key, Z, L, B, seed, chunk = args
    n = Z.shape[0]; K = 16
    rng = np.random.default_rng(seed); t = np.arange(n)
    dsr = []; dcal = []; dcs = []; done = 0
    while done < B:
        cb = min(chunk, B - done)
        starts = rng.integers(0, n, (cb, n)); flag = rng.random((cb, n)) < 1.0 / L; flag[:, 0] = True
        last = np.maximum.accumulate(np.where(flag, t, 0), axis=1)
        idx = (np.take_along_axis(starts, last, 1) + t - last) % n
        S = Z[idx]; xs = S[:, :, :2 * K + 1]; ex = xs - S[:, :, 2 * K + 1][:, :, None]
        sr = ex.mean(1) / ex.std(1) * np.sqrt(252)
        lg = np.log1p(xs).cumsum(1); mdd = np.exp((lg - np.maximum.accumulate(lg, axis=1)).min(1)) - 1
        cal = (np.exp(lg[:, -1] * 252 / n) - 1) / np.abs(mdd)
        dsr.append(sr[:, :K] - sr[:, K:K + 1]); dcal.append(cal[:, :K] - cal[:, K:K + 1]); dcs.append(cal[:, :K] - cal[:, K + 1:2 * K + 1]); done += cb
    return key, np.vstack(dsr), np.vstack(dcal), np.vstack(dcs)


def wins_masks(idx):
    return {'全期': np.ones(len(idx), bool), '2009 前': np.asarray(idx < '2010-01-01'), '2010 後': np.asarray(idx >= '2010-01-01')}


def corr_report(label, M, quiet=False):
    R = np.corrcoef(M.T); rbar, rmin = corr_stats(R); ne = neff_all(R)
    if not quiet: print(f"  {label}：非對角平均 ρ̄ {rbar:.3f}、最小 {rmin:.3f}｜N_eff：" + "、".join(f"{nm} {v:.2f}" for nm, v in zip(EST_NAMES, ne)))
    return R, ne


def pv(cnt, B): return (1 + cnt) / (B + 1)


def p_unc(bs, obs, center):   # 各組未校正單尾 p
    c = obs if center == "obs" else bs.mean(0)
    return pv(((bs - c) >= obs).sum(0), len(bs))


def rc_p(bs, obs, center):    # White reality check（max 統計量）
    c = obs if center == "obs" else bs.mean(0)
    return pv(((bs - c).max(1) >= obs.max()).sum(), len(bs))


def rc_stud(bs, obs):         # 各組標準化（置中在觀察值、除以各組重抽標準差）
    sd = bs.std(0)
    return pv((((bs - obs) / sd).max(1) >= (obs / sd).max()).sum(), len(bs))


def nstar_boot(bs):           # 各組標準化、置中在重抽平均後 max 的 95 百分位 → 單尾 Šidák 反解
    z = (bs - bs.mean(0)) / bs.std(0)
    return solve_nstar(float(np.percentile(z.max(1), 95)), 1)


def sid(p, ne): return [min(1.0, 1 - (1 - p) ** v) for v in ne]


def run_C():
    print("=" * 120)
    print("C 段　波動目標 16 組（vol_target_robustness_2026-11-20.py 的資料處理、expo()、10bp 成本、16 組格子）")
    raw = load_px(); A = build_assets(raw)
    print(f"價格資料最後一日 {raw.index[-1].date()}；重抽 {NBOOT} 次、平均區塊 {BLOCKS} 日、{NPROC} 個行程；固定配置 = 該時段平均曝險 × BH + 其餘無風險（無成本）\n")
    cases = {}; tasks = []; tid = 0
    for nm, a in A.items():
        for wn, m in wins_masks(a['idx']).items():
            X = a['X'][m]; bh = a['bh'][m]; rf = a['rf'][m]; E = a['E'][m]; eb = E.mean(0)
            S = eb * bh[:, None] + (1 - eb) * rf[:, None]
            obs_bh = met(bh, rf); obs = [met(X[:, k], rf) for k in range(16)]; obs_s = [met(S[:, k], rf) for k in range(16)]
            cases[(nm, wn)] = dict(X=X, bh=bh, rf=rf, idx=a['idx'][m], E=E, S=S, obs_bh=obs_bh, obs=obs, obs_s=obs_s,
                                   dsr=np.array([o[2] - obs_bh[2] for o in obs]), dcal=np.array([o[3] - obs_bh[3] for o in obs]),
                                   dcs=np.array([o[3] - s[3] for o, s in zip(obs, obs_s)]))
            Z = np.column_stack([X, bh, S, rf])
            for L in BLOCKS:
                tasks.append(((nm, wn, L), Z, L, NBOOT, hash_seed(tid, L), 20)); tid += 1
    t0 = time.time()
    tasks.sort(key=lambda t: -t[1].shape[0])
    with Pool(NPROC) as p: bres = {k: (s, c, d) for k, s, c, d in p.imap_unordered(boot_task, tasks)}
    print(f"（重抽耗時 {time.time() - t0:.0f} 秒）\n")

    sumS = []; sumC = []; expo_rows = []
    for nm in A:
        for wn in ('全期', '2009 前', '2010 後'):
            cs = cases[(nm, wn)]; X, bh, rf, idx = cs['X'], cs['bh'], cs['rf'], cs['idx']
            D = X - bh[:, None]
            print("-" * 120)
            print(f"[{nm}｜{wn}｜{idx[0].date()} → {idx[-1].date()}｜{len(idx)} 日 ≈ {len(idx) / 252:.1f} 年]  買進持有 Sharpe {cs['obs_bh'][2]:.2f}／Calmar {cs['obs_bh'][3]:.2f}（CAGR {cs['obs_bh'][0] * 100:+.1f}%、MDD {cs['obs_bh'][1] * 100:.0f}%）")
            Rx, nex = corr_report("策略報酬 x 相關", X)
            Rd, ned = corr_report("主動報酬 d 相關", D)
            bs21, bc21, _ = bres[(nm, wn, 21)]
            Rs, nes = corr_report("重抽 ΔSR* 之間的相關（區塊 21 日）", bs21)
            Rc, nec = corr_report("重抽 ΔCalmar* 之間的相關（區塊 21 日）", bc21)
            print("  （Šidák 校正對應的是被檢定的統計量 ΔSR／ΔCalmar 之間的相關，不是日報酬的相關；兩種 N_eff 都列）")
            cs.update(Rd=Rd, ned=ned, Rx=Rx, nex=nex, nes=nes, nec=nec, boot_sr_var21=float(bs21.var(0).mean()))
            # 16 組表
            print(f"  {'組':<12}{'平均曝險':>8}{'ΔSharpe':>9}{'p(21)':>7}{'p(63)':>7}{'ΔCalmar':>9}{'對固定':>8}{'p21觀察':>8}{'p21平均':>8}   （p = 未校正單尾重抽 p；ΔCalmar 的 p 只當描述）")
            pS = {L: p_unc(bres[(nm, wn, L)][0], cs['dsr'], "obs") for L in BLOCKS}
            pCo = p_unc(bc21, cs['dcal'], "obs"); pCm = p_unc(bc21, cs['dcal'], "mean")
            for k in range(16):
                print(f"  {GLAB[k]:<12}{cs['E'][:, k].mean() * 100:>7.0f}%{cs['dsr'][k]:>+9.3f}{pS[21][k]:>7.3f}{pS[63][k]:>7.3f}{cs['dcal'][k]:>+9.3f}{cs['dcs'][k]:>+8.3f}{pCo[k]:>8.3f}{pCm[k]:>8.3f}")
            # ΔSharpe 最佳組
            obs = cs['dsr']; kb = int(np.argmax(obs))
            print(f"  ΔSharpe 最佳組 {GLAB[kb]} Δ {obs[kb]:+.3f}（原法：置中在觀察值）")
            print(f"  {'區塊':>6}{'未校正p':>9}{'Bonf16':>8}{'RC p':>8}{'修正N*':>9}   Šidák（d 相關 N_eff：" + "／".join(f"{n[:6]} {v:.2f}" for n, v in zip(EST_NAMES, ned))
                  + "）｜Šidák（ΔSR* 相關 N_eff：" + "／".join(f"{n[:6]} {v:.2f}" for n, v in zip(EST_NAMES, nes)) + "）")
            for L in BLOCKS:
                bs = bres[(nm, wn, L)][0]; p_raw = pS[L][kb]; rc = rc_p(bs, obs, "obs"); ns, fl = nstar_boot(bs)
                print(f"  {L:>6}{p_raw:>9.4f}{min(1, 16 * p_raw):>8.3f}{rc:>8.4f}{fnum(ns, 2, fl):>9}   " + " ".join(f"{v:.3f}" for v in sid(p_raw, ned))
                      + "　｜　" + " ".join(f"{v:.3f}" for v in sid(p_raw, nes)))
                sumS.append((nm, wn, L, GLAB[kb], obs[kb], p_raw, rc, ns, fl, ned[0], nes[0]))
            print("  （修正N* = 各組標準化、置中在重抽平均後 max 的 95 百分位，反解單尾 Šidák）")
            # ΔCalmar 最佳組
            obs = cs['dcal']; kb = int(np.argmax(obs)); obs_s = cs['dcs']
            print(f"  ΔCalmar 最佳組 {GLAB[kb]} Δ {obs[kb]:+.3f}（對同曝險固定配置 {obs_s[kb]:+.3f}；固定配置最佳 {GLAB[int(np.argmax(obs_s))]} {obs_s.max():+.3f}）——{CAL_WARN}")
            print(f"  {'區塊':>6}{'重抽平均':>9}{'落差':>8}{'RC置中觀察':>11}{'RC置中平均':>11}{'各組標準化':>11}{'固定觀察':>9}{'固定平均':>9}{'未校正p觀察':>12}{'未校正p平均':>12}{'修正N*':>9}")
            for L in BLOCKS:
                _, bc, bcs = bres[(nm, wn, L)]
                mu = bc[:, kb].mean(); r1 = rc_p(bc, obs, "obs"); r2 = rc_p(bc, obs, "mean"); r3 = rc_stud(bc, obs)
                r4 = rc_p(bcs, obs_s, "obs"); r5 = rc_p(bcs, obs_s, "mean")
                po = p_unc(bc, obs, "obs")[kb]; pm = p_unc(bc, obs, "mean")[kb]; ns, fl = nstar_boot(bc)
                print(f"  {L:>6}{mu:>+9.3f}{mu - obs[kb]:>+8.3f}{r1:>11.4f}{r2:>11.4f}{r3:>11.4f}{r4:>9.4f}{r5:>9.4f}{po:>12.4f}{pm:>12.4f}   {fnum(ns, 2, fl)}（不可靠）")
                sumC.append((nm, wn, L, GLAB[kb], obs[kb], mu, r1, r2, r3, r4, r5))
            pm21 = p_unc(bc21, obs, "mean")[kb]
            print(f"  ΔCalmar Šidák（未校正 p 置中在重抽平均、區塊 21 日 = {pm21:.4f}）：d 相關 N_eff " + " ".join(f"{v:.3f}" for v in sid(pm21, ned))
                  + "｜ΔCalmar* 相關 N_eff（" + "／".join(f"{v:.2f}" for v in nec) + "） " + " ".join(f"{v:.3f}" for v in sid(pm21, nec)) + "（不可靠）")
            ob, os_ = cs['obs'][kb], cs['obs_s'][kb]; cbh = cs['obs_bh'][3]
            expo_rows.append((nm, wn, GLAB[kb], cs['E'][:, kb].mean(), cbh, os_[3], ob[3], (os_[3] - cbh) / (ob[3] - cbh) if ob[3] != cbh else np.nan, int((cs['dcs'] > 0).sum())))

    print("\n" + "=" * 120)
    print("C 段彙總一　ΔSharpe（原法 reality check；修正N* = 各組標準化、置中在重抽平均；N_eff 只列平均相關式：d 相關／ΔSR* 相關）")
    print(f"{'標的':<6}{'時段':<8}{'區塊':>4} {'最佳組':<12}{'Δ':>8}{'未校正p':>9}{'RC p':>8}{'修正N*':>8}{'N_eff d':>9}{'N_eff ΔSR*':>11}")
    for nm, wn, L, lab, d_, p_raw, rc, ns, fl, n1, n2 in sumS:
        print(f"{nm:<6}{wn:<8}{L:>4} {lab:<12}{d_:>+8.3f}{p_raw:>9.4f}{rc:>8.4f}{fnum(ns, 2, fl):>8}{n1:>9.2f}{n2:>11.2f}")
    print("\nC 段彙總二　ΔCalmar —— " + CAL_WARN)
    print(f"{'標的':<6}{'時段':<8}{'區塊':>4} {'最佳組':<12}{'Δ':>8}{'重抽平均':>9}{'RC置中觀察':>11}{'RC置中平均':>11}{'各組標準化':>11}{'固定觀察':>9}{'固定平均':>9}")
    for nm, wn, L, lab, d_, mu, r1, r2, r3, r4, r5 in sumC:
        print(f"{nm:<6}{wn:<8}{L:>4} {lab:<12}{d_:>+8.3f}{mu:>+9.3f}{r1:>11.4f}{r2:>11.4f}{r3:>11.4f}{r4:>9.4f}{r5:>9.4f}")
    print("\nC 段彙總三　曝險較低能解釋多少 Calmar 改善（ΔCalmar 最佳組；解釋比例 =（固定配置 Calmar − BH Calmar）÷（策略 Calmar − BH Calmar））")
    print(f"{'標的':<6}{'時段':<8} {'最佳組':<12}{'平均曝險':>8}{'BH Calmar':>10}{'固定配置':>9}{'策略':>8}{'解釋比例':>9}{'16 組對固定為正':>16}")
    for nm, wn, lab, eb, cbh, cst, cx, sh, npos in expo_rows:
        print(f"{nm:<6}{wn:<8} {lab:<12}{eb * 100:>7.0f}%{cbh:>10.3f}{cst:>9.3f}{cx:>8.3f}{sh * 100:>8.0f}%{npos:>13}/16")

    # 第 5 點：48 組合併
    print("\n" + "=" * 120)
    print("C-5　三標的合併 48 組（共同期間；主動報酬 d = x − 各自買進持有）")
    print("  48 組是三個標的各 16 組：標的內相關高、跨標的相關低。平均相關式假設等相關，遇到這種區塊結構會高估。下面每個時段另列兩個理想化矩陣：")
    print("  「等相關」= 48×48 全部用實際的平均相關；「區塊」= 標的內用實際的標的內平均、跨標的用實際的跨標的平均。N* 由 MVN 模擬反解（20,000 次）。")
    common = None
    for nm, a in A.items(): common = a['idx'] if common is None else common.intersection(a['idx'])
    D48 = {}; X48 = {}
    for wn, mk in {'全期': np.ones(len(common), bool), '2009 前': np.asarray(common < '2010-01-01'), '2010 後': np.asarray(common >= '2010-01-01')}.items():
        cols = []; colx = []
        for nm, a in A.items():
            pos = a['idx'].get_indexer(common[mk]); cols.append(a['X'][pos] - a['bh'][pos][:, None]); colx.append(a['X'][pos])
        D48[wn] = np.hstack(cols); X48[wn] = np.hstack(colx)
        R, ne = corr_report(f"{wn}（{common[mk][0].date()} → {common[mk][-1].date()}，{mk.sum()} 日）d 48×48", D48[wn])
        corr_report(f"{wn} x 48×48", X48[wn])
        blocks = [R[i * 16:(i + 1) * 16, i * 16:(i + 1) * 16] for i in range(3)]
        within = np.mean([(b.sum() - 16) / (16 * 15) for b in blocks])
        tot = (R.sum() - np.trace(R)) / (48 * 47); cross = (tot * 48 * 47 - within * 3 * 16 * 15) / (48 * 47 - 3 * 16 * 15)
        print(f"      標的內平均相關 {within:.3f}、跨標的平均相關 {cross:.3f}")
        Bk = np.full((48, 48), cross)
        for i in range(3): Bk[i * 16:(i + 1) * 16, i * 16:(i + 1) * 16] = within
        np.fill_diagonal(Bk, 1.0)
        for lab, M in (("實際 d 矩陣", R), (f"等相關 ρ={tot:.3f}", equicorr(48, tot)), (f"區塊 {within:.3f}／{cross:.3f}", Bk)):
            q1, q2 = sim_mvn(M, seed=hash_seed(len(lab), mk.sum())); n1, f1 = solve_nstar(q1, 1); n2, f2 = solve_nstar(q2, 2); nv = neff_all(M)
            print(f"      {lab:<22} 平均相關式 {nv[0]:>6.2f}、Cheverud {nv[1]:>6.2f}、Galwey {nv[3]:>5.2f}、參與比 {nv[4]:>5.2f}｜N* 單尾 {fnum(n1, 2, f1)}、雙尾 {fnum(n2, 2, f2)}")

    # 第 6 點：MVN 模擬
    print("\n" + "=" * 120)
    print("C-6　以實際相關矩陣產生多元常態夏普估計值（20,000 次），隱含 N* 與五個估計式並列（SE = sqrt(252/T)；N* 與 SE 無關）")
    print(f"{'組':<22}{'N':>3}{'T日':>6}{'SE':>6}{'q95單尾':>9}{'q95雙尾':>9}{'N*單尾':>8}{'N*雙尾':>8}｜" + "".join(f"{n[:8]:>13}" for n in EST_NAMES))
    jobs = []
    for nm in A:
        for wn in ('全期', '2009 前', '2010 後'):
            cs = cases[(nm, wn)]; jobs.append((f"{nm} {wn} d", cs['Rd'], len(cs['idx']))); jobs.append((f"{nm} {wn} x", cs['Rx'], len(cs['idx'])))
    for wn in ('全期', '2009 前', '2010 後'):
        T = D48[wn].shape[0]; jobs.append((f"48 組 {wn} d", np.corrcoef(D48[wn].T), T)); jobs.append((f"48 組 {wn} x", np.corrcoef(X48[wn].T), T))
    for lab, R, T in jobs:
        se = np.sqrt(252 / T); q1, q2 = sim_mvn(R, seed=hash_seed(len(lab), T)); n1, f1 = solve_nstar(q1, 1); n2, f2 = solve_nstar(q2, 2)
        print(f"{lab:<22}{R.shape[0]:>3}{T:>6}{se:>6.3f}{q1 * se:>9.3f}{q2 * se:>9.3f}{fnum(n1, 2, f1):>8}{fnum(n2, 2, f2):>8}｜" + "".join(f"{v:>13.2f}" for v in neff_all(R)))
    return cases, A


# ══════════════════════════ D 段：趨勢開關 32 候選 ══════════════════════════
def load_trend_module():
    path = os.path.join(HERE, "trend_switch_ema_macd_2026-11-16.py")
    spec = importlib.util.spec_from_file_location("trend_switch_mod", path); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def run_D():
    print("\n" + "=" * 120)
    print("D 段　趨勢開關 32 個候選（trend_switch_ema_macd_2026-11-16.py；重用其函式與價格快取）")
    print("  比較表同一水準並列：Šidák 控制族錯誤率（任何一個錯就算錯），BH 控制錯誤發現率（過關者中錯的比例），BH 門檻隨過關個數上升；原腳本的判定口徑是 BH q<0.10、全期窗")
    m = load_trend_module(); d = m.load(); raw = d["idx"].loc[:m.END]
    rf_all = (raw["^IRX"] / 100 / 252).clip(lower=0)
    PX, VALID = {}, {}
    for t in m.ETFS:
        p = raw[t].dropna()
        if t in m.SPLICE:
            ix = raw[m.SPLICE[t]].dropna(); pre = ix.loc[:p.index[0]]; pre = pre / pre.iloc[-1] * p.iloc[0]; p = pd.concat([pre.iloc[:-1], p])
        PX[t] = p; VALID[t] = p.index[min(m.WARM, len(p) - 1)]
    cidx = PX["IGV"].index.intersection(PX["SMH"].index).intersection(PX["SPY"].index)
    R3 = pd.DataFrame({k: PX[k].reindex(cidx).pct_change() for k in m.P0W}).iloc[1:]
    ym = R3.index.to_period("M"); w = np.array([m.P0W[k] for k in R3.columns]); cur = w.copy(); pr = []
    for i in range(len(R3)):
        x = R3.values[i]; g = float((cur * x).sum()); pr.append(g); cur = cur * (1 + x) / (1 + g)
        if i + 1 < len(R3) and ym[i + 1] != ym[i]: cur = w.copy()
    p0r = pd.Series(pr, index=R3.index); PX["P0"] = (1 + p0r).cumprod(); VALID["P0"] = PX["P0"].index[m.WARM]
    cases = []

    def add(layer, asset, rule, r, e):
        cases.append(dict(layer=layer, asset=asset, rule=rule, r=r, e=e.reindex(r.index), cost=m.COST_ETF))
    for t in m.ETFS:
        r = PX[t].pct_change()
        for k, s in m.raw_states(PX[t]).items(): add(1, t, k, r, m.daily_pos(s))
    r0 = PX["P0"].pct_change()
    for src in ("SPY", "P0"):
        for k, s in m.raw_states(PX[src]).items():
            pos = m.daily_pos(s).reindex(r0.index)
            add(2, "P0", f"{k}｜訊號 {src}｜全退", r0, pos); add(2, "P0", f"{k}｜訊號 {src}｜減半", r0, 0.5 + 0.5 * pos)
    assert len(cases) == 32, len(cases)
    tot = {}
    for wn, (a, b) in (("W1 2000–2009", m.W1), ("W2 2010→", m.W2), ("全期", (m.W1[0], m.W2[1]))):
        D = {}; pc = []; ps = []; labs = []; dcg = []
        t0 = time.time()
        for c in cases:
            r = m.win_slice(c["r"], a, b, VALID[c["asset"]]).dropna(); e = c["e"].reindex(r.index).fillna(1.0)
            rf = rf_all.reindex(r.index).ffill().fillna(0)
            ret = m.strat_ret(r, rf, e, c["cost"]); bhm = m.metrics(r, rf)
            p_c, p_s, nperm = m.perm_test(r, rf, e, c["cost"], bhm["calmar"], bhm["sharpe"])
            lab = f"{c['asset']} {c['rule']}"; labs.append(lab); D[lab] = ret - r; pc.append(p_c); ps.append(p_s)
            dcg.append((m.metrics(ret, rf)["cagr"] - bhm["cagr"]) * 100)
        DF = pd.DataFrame(D).dropna(); R = np.corrcoef(DF.values.T); rbar, rmin = corr_stats(R); ne = neff_all(R)
        print("-" * 120)
        print(f"[{wn}] 主動報酬（策略 − 買進持有）共同期間 {DF.index[0].date()} → {DF.index[-1].date()}（{len(DF)} 日）；置換檢定耗時 {time.time() - t0:.0f} 秒")
        print(f"  d 相關：非對角平均 ρ̄ {rbar:.3f}、最小 {rmin:.3f}｜N_eff：" + "、".join(f"{nm} {v:.2f}" for nm, v in zip(EST_NAMES, ne)))
        pc = np.array(pc); ps = np.array(ps); q = m.bh_q(pc); qs = m.bh_q(ps)
        order = np.argsort(pc)
        print(f"  Calmar 增益置換 p 最小的 5 個：" + "；".join(f"{labs[i]} p={pc[i]:.4f}" for i in order[:5]))
        hdr = ["未校正", "BH", "Bonferroni32"] + [f"Šidák {nm[:6]} {v:.2f}" for nm, v in zip(EST_NAMES, ne)]
        print(f"  {'水準':<8}" + "".join(f"  {h:>17}" for h in hdr) + "   （過 = 個數／32；Calmar 增益 p；括弧內為 Sharpe 差 p）")
        for al in (0.05, 0.10):
            cnt = lambda p, qq: [(p < al).sum(), (qq < al).sum(), (p * 32 < al).sum()] + [(p < 1 - (1 - al) ** (1 / v)).sum() for v in ne]
            cc = cnt(pc, q); cs_ = cnt(ps, qs)
            print(f"  {'α=' + f'{al:.2f}':<8}" + "".join(f"  {f'{x}（{y}）':>17}" for x, y in zip(cc, cs_)))
        print(f"  Šidák 每檢定門檻：α=0.05 " + "／".join(f"{1 - 0.95 ** (1 / v):.4f}" for v in ne) + "；α=0.10 " + "／".join(f"{1 - 0.90 ** (1 / v):.4f}" for v in ne))
        pmin = pc[order[0]]
        print(f"  最小 p {pmin:.4f}：N_eff 要 ≤{np.log(0.95) / np.log(1 - pmin):.2f} 才會過 0.05、≤{np.log(0.90) / np.log(1 - pmin):.2f} 才會過 0.10")
        dcg = np.array(dcg); kb = int(np.argmax(dcg))
        print(f"  各候選年化報酬差（策略 − 買進持有）最大的：{labs[kb]} {dcg[kb]:+.1f}pp（原腳本及格線 −2pp）；≥ −2pp 的有 {(dcg >= -2).sum()} 個／32")
        tot[wn] = (pc, ne)
    return tot


# ══════════════════════════ E 段：Deflated Sharpe 的 SR0 ══════════════════════════
def sr0(V, N):
    g = 0.5772156649015329
    return float(np.sqrt(V) * ((1 - g) * ZINV(1 - 1 / N) + g * ZINV(1 - 1 / (N * np.e))))


def run_E(cases):
    print("\n" + "=" * 120)
    print("E 段　Bailey–López de Prado 期望最大 ΔSharpe SR0（C 段 2010 後；V = ΔSharpe 的重抽抽樣變異，區塊 21 日、16 組平均）")
    print("SR0 = sqrt(V)·((1−γ)Φ⁻¹(1−1/N) + γΦ⁻¹(1−1/(N·e)))；N = 16 與 ΔSR* 相關矩陣的五個 N_eff；N_eff < 1.5 不印（公式只在 N 大時成立）")
    for nm in ('半導體', 'QQQ', 'SPY'):
        cs = cases[(nm, '2010 後')]; V = cs['boot_sr_var21']; best = float(cs['dsr'].max()); kb = int(np.argmax(cs['dsr']))
        print(f"\n[{nm}｜2010 後]  ΔSharpe 重抽標準差 sqrt(V) {np.sqrt(V):.4f}；實際最佳 ΔSharpe {best:+.3f}（{GLAB[kb]}）")
        print(f"  {'試驗次數 N':<30}{'N':>8}{'SR0':>8}{'最佳ΔSharpe−SR0':>16}")
        print(f"  {'N=16（全當獨立）':<30}{16:>8.2f}{sr0(V, 16):>8.3f}{best - sr0(V, 16):>+16.3f}")
        for nmv, v in zip(EST_NAMES, cs['nes']):
            if v < 1.5: print(f"  {'ΔSR* 相關 ' + nmv:<30}{v:>8.2f}{'不印':>8}{'':>16}"); continue
            s0 = sr0(V, v); print(f"  {'ΔSR* 相關 ' + nmv:<30}{v:>8.2f}{s0:>8.3f}{best - s0:>+16.3f}")
    print("\n  附註（原版，不對）：原版把 V 設成 16 組「絕對夏普」的橫斷面變異、拿最佳絕對夏普減 SR0。橫斷面變異遠小於抽樣誤差（16 組高度相關），")
    print("  而且絕對夏普幾乎就是買進持有本身的夏普，所以「最佳 − SR0」量到的是買進持有，不是策略有沒有打敗買進持有。原版數字：")
    for nm in ('半導體', 'QQQ', 'SPY'):
        cs = cases[(nm, '2010 後')]; sh = np.array([o[2] for o in cs['obs']]); Vx = sh.var(ddof=1)
        print(f"    {nm}：橫斷面 sqrt(V) {np.sqrt(Vx):.4f}（重抽 ΔSharpe 是 {np.sqrt(cs['boot_sr_var21']):.4f}）、N=16 SR0 {sr0(Vx, 16):.3f}、最佳絕對夏普 {sh.max():.3f}、買進持有 {cs['obs_bh'][2]:.3f}")


# ══════════════════════════ E-2：四支 Bonferroni 運氣線腳本（靜態表） ══════════════════════════
def nmax_cross(t):
    """雙尾 5%、常態近似：統計量 |t| 要跨過 Bonferroni 線，N_eff 的上限。<1 = 任何 N_eff 都跨不過。"""
    return 0.025 / (1 - ND.cdf(abs(t)))


LUCK = [   # (腳本, N, 運氣線, 主規格 t, [(統計量說明, t, 核對狀態)], 出處)
    ("semi_cycle_smh_2026-11-22", "243", "3.71", -0.66,
     [("主樣本 72 條迴歸最大 |t|", 1.86, "已核對"), ("對稱迴歸 A 台積電長樣本正向（方向相反；2012 起 −0.99）", -3.70, "已核對"),
      ("對稱迴歸 D1 2012 起正向（長樣本 −0.11）", 3.20, "已核對")],
     "tools/backtests/data/semi_cycle_smh_2026-11-22.out.txt 第 120、325–328、356–364 行"),
    ("tw_revenue_us_customers_2026-11-22", "169", "3.62", 0.71,
     [("6 條 QQQ 合併迴歸最大（YOY 3 個月，方向相反）", -2.72, "已核對"), ("ACCEL 3 個月 2023–2025（方向相反，33 個月）", -3.13, "已核對")],
     "tools/backtests/data/tw_revenue_us_customers_2026-11-22.out.txt 第 100、187–194 行"),
    ("ipo_lockup_event_study_2026-12-04", "170（事後另 22）", "3.62", 1.33,
     [("H-B [U−10,U+5]", -2.13, "已核對"), ("H-B 事前段 [U−10,U−1]", -2.79, "已核對"),
      ("已有 15 格超過運氣線（H-A／H-B，非主假說；清單未逐一核對）", 7.51, "未逐一核對")],
     "tools/backtests/data/ipo_lockup_event_study_2026-12-04/summary.txt 第 46、295 行；腳本第 232–233 行"),
    ("fadacai-tw scripts/index_event_study", "129", "3.55（t 分布 3.65）", 1.42,
     [("刪除股生效後最高（臺灣50 刪除對 0050 的 5 日）", 2.40, "已核對"),
      ("主表最大 |t|（納入股事前窗，對配對對照）", 6.15, "未逐一核對")],
     "fadacai-tw runs/index_event_study/summary.txt 第 13 行；docs/index-event-study.md 第 256–264、454–457 行"),
]


def run_E2():
    print("\n" + "=" * 120)
    print("E-2　四支用 Bonferroni 運氣線的腳本：把試驗次數換成有效次數會不會翻（靜態表，資料日期 2026-12-26；不重跑原回測）")
    print("  「N_eff 上限」= 該統計量要跨過雙尾 5% Bonferroni 線（常態近似），有效次數要降到多少以下；< 1 表示任何 N_eff 都跨不過（|t| < 1.96）")
    print("  四支的判定都綁在寫死的 t ≥ 3.0 及格線（相當於 N_eff ≈ " + f"{nmax_cross(3.0):.1f}" + " 的運氣線），不用運氣線")
    for sc, n, line, tp, items, src in LUCK:
        print(f"\n  [{sc}] 試驗次數 {n}、運氣線 |t| ≥ {line}；主規格 t {tp:+.2f} → N_eff 上限 {nmax_cross(tp):.2f}")
        for lab, t, chk in items:
            nm_ = nmax_cross(t); nn = int(n.split("（")[0])
            print(f"    {lab}：t {t:+.2f} → " + (f"已超過現行運氣線（N={nn}），不需換算" if nm_ >= nn else f"N_eff 上限 {nm_:.2f}") + f"（{chk}）")
        print(f"    出處：{src}")


def main():
    os.makedirs(DATA, exist_ok=True)
    fo = open(OUT, "w"); sys.stdout = Tee(sys.__stdout__, fo)
    t0 = time.time()
    print(f"有效檢定次數 — {NAME}（seed {SEED}；NSIM {NSIM} × {NSEED} 組種子；NBOOT {NBOOT}）")
    print("A 段估計式：" + "、".join(EST_NAMES) + "（定義見腳本 docstring；Li–Ji 取整數部分前特徵值先四捨五入到小數 8 位；每個結果表內都有列出）\n")
    run_B(); fo.flush()
    if "--skip-c" not in sys.argv:
        cases, A = run_C(); fo.flush()
    run_D(); fo.flush()
    if "--skip-c" not in sys.argv: run_E(cases)
    run_E2()
    print(f"\n（總耗時 {time.time() - t0:.0f} 秒）")
    fo.flush()


if __name__ == "__main__":
    main()
