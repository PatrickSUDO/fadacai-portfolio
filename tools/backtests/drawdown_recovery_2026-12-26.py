"""drawdown_recovery_2026-12-26.py — 跌到某個深度之後，多久內會回到前高？歷史頻率 vs 三種模型，以及「跌得深是否預測較高報酬」
（2026-12-26 用戶；起因：Harbourfronts 部落格用兩狀態模型估南非股市跌 20% 後一年內回到前高約五成，要對台股加權報酬指數與美股做同一件事）

問題：
1. 首次觸線事件（每段回撤第一次 DD ≤ d，d = −10/−15/−20/−25/−30/−40%）之後 H = 63/126/252/504 個交易日內，
   回到前高的比例是多少？之後報酬、之後最深再跌、回復所需天數是多少？
2. 三種模型（M0 日報酬 iid 重抽、M1 定常區塊重抽〔平均區塊 63，敏感度 21 與 126〕、M2 兩狀態高斯隱馬可夫）
   在同一套事件定義下給的回復機率，與歷史頻率合不合；樣本外（前半配模型、預測後半）。
3. 以「現在的狀態」（最新 DD 與距前高天數）為條件，歷史與模型各給多少回復機率；帳戶用 equity-marks 的 DD 與距峰天數，
   套「65% P0 + 35% SPY」代理（純 P0 當對照）。
4. 所有交易日依當日 DD 分桶，之後 63/126/252 日報酬在深桶是否高於無條件；首次觸線後報酬減無條件平均，在模擬的虛無分布下有多罕見。

做法：
- 資料：台股含息 TAIEX_TR（fadacai-tw 的 data/curated/panel.parquet，symbol = TAIEX_TR，2003-01-02→；本腳本讀轉存的 CSV
  tools/backtests/data/taiex_tr_panel_2026-12-26.csv。轉存指令（唯讀 fadacai-tw）：
  uv run --directory <fadacai-tw repo> python -c "import pandas as pd; p=pd.read_parquet('data/curated/panel.parquet');
  p[p.symbol=='TAIEX_TR'][['date','adj_close']].to_csv('<本 repo>/tools/backtests/data/taiex_tr_panel_2026-12-26.csv',index=False)"）、
  yfinance ^TWII（1997-07→，不含息）、SPY（1993→）、QQQ（1999→）、半導體（SMH，2000-06 前用 ^SOX 接，做法同 vol_target_robustness_2026-11-20.py，
  起點取 ^SOX 全部歷史 1994-05→，與該腳本的 1998-04 起點不同）、P0 = 52% SMH + 33% IGV + 15% SPY 每日再平衡（IGV 2001-07→）。
  美股 auto_adjust 收盤；yfinance 下載快取在 tools/backtests/data/dr_prices_2026-12-26.csv。
- 日期對齊（2026-12-26 複驗後修正）：多檔一起下載時日期是美股與台股交易日的聯集。美股序列一律先取「SPY 有收盤的列」（美股交易日）
  再算報酬，台股序列只用 ^TWII 自己有收盤的列；pct_change 一律 fill_method=None。修正前 P0 在美股休市隔天的報酬被整天刪掉
  （約 200 天，含 2001-09-17），半導體約 208 天改用 ^SOX 報酬。
- 回撤 DD_t = P_t / max_{s≤t} P_s − 1；一段回撤自創高後開始、回到前高結束；序列第一筆當作第一個高點（樣本內最高，不是真正的歷史最高）。
- 事件結果：(a) max_{t<s≤t+H} P_s ≥ 事件當時的前高；(b) P_{t+H}/P_t − 1；(c) min_{t<s≤t+H} P_s / P_t − 1；(d) 回復天數（未回者設限）。
  事件後剩不到 H 日者，該 H 不計。回復天數的兩個中位數一律取「下中位」：第一個使累積回復比例 ≥ 50% 的天數
  （已回者用經驗分布、KM 用 Kaplan–Meier 估計，兩者定義一致，差別只在 KM 處理設限）。
- M2 重用 hmm_regime_timing_2026-11-09.py 的 numpy Baum-Welch（fit/forward），但全樣本擬合一次（K=2，兩個初值取概似較高者，最多 300 輪）；
  模擬時狀態以轉移矩陣的穩態分布起頭。每個模型每個標的模擬 2,000 條，長度同歷史。蒙地卡羅標準誤用「路徑為單位」的比率估計式
  （同一條路徑內的事件不獨立）。
- 第 2 段平均對數概似：每格的歷史事件以該模型機率計（機率截在 [0.01, 0.99]），總和除以事件總數；同一段回撤會出現在多個門檻與視窗，
  樣本彼此不獨立，只當描述。彙整另列「區間外格數隨區塊長度」的跨標的合計，以及多重比較基準：把每條 M0 模擬路徑當成一段假歷史，
  用同樣的格子（該路徑事件數 ≥ 5）數它有幾格的 Wilson 區間不含模型合併機率，報平均與「≥ 實際格數」的比例。
- 第 3 段條件：DD 在 [d−2.5pp, d+2.5pp] 且距前高交易日數在 [k/2, 2k]（條件 A），或只用 DD 條件（條件 B）。
  主欄是段等權：每段回撤只取「第一個符合條件、且之後還有 H 日資料」的交易日，結果是 k/n 段，附 Wilson 95% 區間；
  附欄是段內比例平均（每段內所有符合日的回復比例，再各段平均）、日加權（所有符合日）、最大一段占條件日數的比例。
  模型欄（M1 區塊63、M1 區塊126、M2）用同一支函式在模擬路徑上算段等權與日加權兩種（比率估計式）。
  日加權會偏低：越晚回到前高的段在條件帶裡待得越久、日數越多。
- 帳戶：equity-marks 的最新 DD 與距峰交易日數（以 SPY 交易日計）。主口徑以 65% P0 + 35% SPY 每日再平衡代理（SPY 當 VOO 停泊），
  另列純 P0 對照。個股不是指數（沒有成分汰換、報酬右偏使中位數較低），代理的回復機率偏高，方向往下、未量化。
- 第 4 段：重抽的是時間序列（定常區塊重抽，平均區塊 = H，2,000 次）再重算 DD 與分桶；列「觀察差」、重抽差的平均與百分位區間、
  以及以觀察值為中心的 basic 區間（2×觀察 − 百分位上下界）。段數 ≤ 3 的桶不給區間。區塊 = H 會把歷史的長天期相依一起抽回來，
  重抽差均不是虛無分布的平均。
- 第 4 段（續）首次觸線檢定：每條模擬路徑算「首次觸線後 H 日平均報酬 − 同路徑所有交易日的 H 日平均報酬」，以 M0、M1 區塊 21／63／126
  的路徑分布當虛無分布（只用有事件的路徑），單尾 p = 虛無 ≥ 觀察的比例；另列去掉報酬最大一筆後的差距、對數報酬版差距。
- 樣本外：後半每格事件數少，Wilson 區間寬，「幾格落在區間外」只當描述，不代表模型合格或不合格（輸出附一個檢定力例子）。

用法：python3 tools/backtests/drawdown_recovery_2026-12-26.py > tools/backtests/data/drawdown_recovery_2026-12-26.out.txt
      （--nsim N 改模擬條數，預設 2000；--quick 等同 --nsim 100，只測流程）

首跑結論（2026-12-26；Sonnet 首版 → Opus 複驗抓到日期對齊錯誤（美股休市隔天報酬變空值，P0 少 200 日）並修正後重跑）：
- 台股含息首次跌破 −20%（2003→，8 次）：一年內回前高 3/7、兩年內 5/6；模型（區塊重抽／兩狀態）一年 41–46%、兩年 69–73%。
  不含息 ^TWII（1997→，含 2000 年那段）是 2/5、2/4——含息序列從 2003 年低檔起算，是幸運樣本。
- 以現在的狀態為條件（深度 ±2.5pp、距峰日數 0.5–2 倍；歷史以回撤段計）：
  台股含息 −23.5%／54 日：半年 1/5、一年 2/5、兩年 4/5；模型 12–20%／38–45%／67–72%。
  半導體 −32.8%／130 日：一年 1/5、兩年 3/4；模型 30–40%／57–63%。
  帳戶（65% P0 + 35% SPY 當代理，−23.0%／129 日）：半年 1/5、一年 2/5、兩年 3/5；模型 17%／40%／64%。個股不是指數，實際只會更低。
- 兩狀態模型沒有比較好：對歷史事件的對數概似六個標的全部最差或次差；它的高波動狀態報酬為負且會持續，結構上抓不到大跌後的反彈。
  區塊拉到 126 日最貼近歷史（區間外 1/77 格；iid 與兩狀態各 6/77）。修正後「模型系統性低估」不成立：把 iid 路徑當假歷史，
  平均也有 4.4 格落在區間外（實際 6 格，p 0.31），只有 QQQ 勉強（3 格，p 0.09）。
- 跌得深不預測較高報酬：首次跌破 −20% 之後一年對無條件平均的差，SPY +2.0pp（p 0.36–0.57）、半導體 −11.4pp、QQQ +8.4pp（p 0.14–0.17）、
  台股含息 +14.5pp（p 0.05–0.17，去掉 2025-04 那筆剩 +3.3pp）。−30%、−40% 多為負或只有 1–3 筆。
  站得住的只有美股淺回檔後的短期反彈：SPY 首次 −10% 後 63／126 日 +5.6／+6.7pp（p 0.003–0.06）、QQQ +7.4／+11.4pp（p 0.01–0.03）、
  半導體 −10% 後 126 日 +17.0pp（p 0.005–0.03）——這是既有 cf-spx-dip／cf-vix-spike 影子在驗的同一件事，一年後差距消失。
- 裁決：不產生任何訊號、不改 R15。用途只有兩個描述性數字：熔斷期「多久回得去」的量級（以帳戶現況約四成一年內、六成多兩年內，且偏樂觀）；
  fadacai-tw 2026-11 崩跌觀察的歷史對照列（該文件已凍結，不回寫）。
"""
import sys, time, json, argparse, importlib.util, warnings
from math import comb
from pathlib import Path
import numpy as np, pandas as pd, yfinance as yf

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
ROOT = HERE.parent.parent
SEED = 20261226
DS = [-0.10, -0.15, -0.20, -0.25, -0.30, -0.40]
HS = [63, 126, 252, 504]
TEST_HS = [63, 126, 252]
BIG = 10 ** 9
CHUNK = 250
NB = 2000
BUCKETS = ["[0,-5)", "[-5,-10)", "[-10,-20)", "[-20,-30)", "<=-30"]
MODELS = [("M0", "M0 iid"), ("M1_63", "M1 區塊63"), ("M1_21", "M1 區塊21"), ("M1_126", "M1 區塊126"), ("M2", "M2 HMM")]
NULL_MODELS = ["M0", "M1_21", "M1_63", "M1_126"]
COND_MODELS = [("M1_63", "M1 區塊63"), ("M1_126", "M1 區塊126"), ("M2", "M2 HMM")]
ACCT_W_P0 = 0.65

ap = argparse.ArgumentParser()
ap.add_argument("--nsim", type=int, default=2000)
ap.add_argument("--quick", action="store_true")
ARGS = ap.parse_args()
NSIM = 100 if ARGS.quick else ARGS.nsim
NB = 100 if ARGS.quick else NB

T0 = time.time()


def log(*a):
    print(*a, flush=True)


def pct(x, d=1, sign=False):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "  NA"
    return f"{x*100:+.{d}f}%" if sign else f"{x*100:.{d}f}%"


# ---------------------------------------------------------------- HMM（重用 hmm_regime_timing_2026-11-09.py）
_spec = importlib.util.spec_from_file_location("hmm_mod", HERE / "hmm_regime_timing_2026-11-09.py")
hmm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hmm)


def hmm_loglik(x, par):
    mu, sd, A, pi = par
    B = hmm.gauss(x, mu, sd) + 1e-300
    _, c = hmm.forward(B, A, pi)
    return float(np.log(c).sum())


def fit_hmm2(x):
    best = None
    s = x.std(); m = x.mean()
    inits = [None]
    A0 = np.array([[0.98, 0.02], [0.05, 0.95]])
    inits.append((np.full(2, m), s * np.array([0.5, 2.5]), A0, np.array([0.5, 0.5])))
    for ini in inits:
        par = hmm.fit(x, 2, init=ini, iters=300, tol=1e-6)
        ll = hmm_loglik(x, par)
        if best is None or ll > best[1]:
            best = (par, ll)
    return best


def stationary(A):
    w, v = np.linalg.eig(A.T)
    st = np.real(v[:, np.argmax(np.real(w))])
    return st / st.sum()


def describe_hmm(par, ll, label):
    mu, sd, A, pi = par
    st = stationary(A)
    log(f"  [{label}] HMM2 參數（日對數報酬；年化 ×252、波動 ×√252；ll={ll:.1f}）")
    for k, nm in enumerate(["狀態0（低波動）", "狀態1（高波動）"]):
        log(f"    {nm}: 年化平均 {mu[k]*252*100:+.1f}%  年化波動 {sd[k]*np.sqrt(252)*100:.1f}%  "
            f"停留機率 {A[k,k]:.4f}  預期停留 {1/(1-A[k,k]):.1f} 日  穩態佔比 {st[k]*100:.1f}%")
    log(f"    轉移矩陣 P(0→0)={A[0,0]:.4f} P(0→1)={A[0,1]:.4f} P(1→0)={A[1,0]:.4f} P(1→1)={A[1,1]:.4f}")


# ---------------------------------------------------------------- 模擬器：回傳 (n, T) 日對數報酬
def gen_m0(x, n, rng):
    T = len(x)
    return x[rng.integers(0, T, (n, T))]


def gen_m1(x, n, rng, L, T=None):
    T = len(x) if T is None else T
    nx = len(x)
    new = rng.random((n, T)) < 1.0 / L
    new[:, 0] = True
    t = np.arange(T)
    begin = np.maximum.accumulate(np.where(new, t, 0), axis=1)
    starts = rng.integers(0, nx, (n, T))
    base = np.take_along_axis(starts, begin, axis=1)
    return x[(base + t - begin) % nx]


def gen_m2(par, n, T, rng):
    mu, sd, A, pi = par
    st = stationary(A)
    u = rng.random((n, T)); z = rng.standard_normal((n, T))
    s = (rng.random(n) < st[1]).astype(np.int64)
    p1 = A[:, 1]
    out = np.empty((n, T))
    for t in range(T):
        if t > 0:
            s = (u[:, t] < p1[s]).astype(np.int64)
        out[:, t] = mu[s] + sd[s] * z[:, t]
    return out


def to_price(r):
    n = r.shape[0]
    return np.exp(np.concatenate([np.zeros((n, 1)), np.cumsum(r, axis=1)], axis=1))


# ---------------------------------------------------------------- 回撤結構與事件
def structure(P):
    M = np.maximum.accumulate(P, axis=1)
    DD = P / M - 1.0
    nh = P >= M
    idx = np.arange(P.shape[1])
    pk = np.maximum.accumulate(np.where(nh, idx, 0), axis=1)
    big = np.where(nh, idx, BIG)
    nxt = np.minimum.accumulate(big[:, ::-1], axis=1)[:, ::-1]
    return DD, pk, nxt, nh


def first_touch(DD, pk, d):
    f = DD <= d
    cs = np.cumsum(f, axis=1, dtype=np.int32)
    csp = np.take_along_axis(cs, pk, axis=1)
    return f & ((cs - csp) == 1)


def event_cells(P, DD, pk, nxt):
    n, Nn = P.shape
    shp = (len(DS), len(HS), n)
    Nc = np.zeros(shp); Kc = np.zeros(shp); Rc = np.zeros(shp)
    for a, d in enumerate(DS):
        i, t = np.nonzero(first_touch(DD, pk, d))
        if len(i) == 0:
            continue
        rt = nxt[i, t] - t
        p0 = P[i, t]
        for b, H in enumerate(HS):
            v = t + H <= Nn - 1
            iv = i[v]
            Nc[a, b] = np.bincount(iv, minlength=n)
            Kc[a, b] = np.bincount(iv[rt[v] <= H], minlength=n)
            Rc[a, b] = np.bincount(iv, weights=P[iv, t[v] + H] / p0[v] - 1.0, minlength=n)
    return Nc, Kc, Rc


def cond_mask(DD, pk, d, k):
    Nn = DD.shape[1]
    idx = np.arange(Nn)
    dsp = idx[None, :] - pk
    m = (DD >= d - 0.025) & (DD <= d + 0.025)
    if k is not None:
        m &= (dsp >= k / 2.0) & (dsp <= 2.0 * k)
    return m


def cond_cells(DD, pk, nxt, d, k):
    """回 (Nd, Kd, Ne, Ke)，形狀 (len(HS), npaths)。d = 日加權（所有符合日）；e = 段等權（每段第一個符合且有 H 日資料的日子）。"""
    n, Nn = DD.shape
    idx = np.arange(Nn)
    m = cond_mask(DD, pk, d, k)
    rt = nxt - idx[None, :]
    shp = (len(HS), n)
    Nd = np.zeros(shp); Kd = np.zeros(shp); Ne = np.zeros(shp); Ke = np.zeros(shp)
    for b, H in enumerate(HS):
        sel = m & (idx <= Nn - 1 - H)[None, :]
        rec = rt <= H
        Nd[b] = sel.sum(1)
        Kd[b] = (sel & rec).sum(1)
        cs = np.cumsum(sel, axis=1, dtype=np.int32)
        before = np.take_along_axis(cs, pk, axis=1) - np.take_along_axis(sel, pk, axis=1)
        first = sel & ((cs - before) == 1)
        Ne[b] = first.sum(1)
        Ke[b] = (first & rec).sum(1)
    return Nd, Kd, Ne, Ke


def ratio_se(Kc, Nc):
    """路徑為單位的比率估計式。Kc/Nc 形狀 (..., npaths)。回 p, se。"""
    sN = Nc.sum(-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        p = Kc.sum(-1) / sN
        res = Kc - p[..., None] * Nc
        se = np.sqrt((res ** 2).sum(-1)) / sN
    return p, se


def wilson(k, n, z=1.96):
    if n == 0:
        return np.nan, np.nan
    ph = k / n
    den = 1 + z * z / n
    c = (ph + z * z / (2 * n)) / den
    h = z * np.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
    return max(0.0, c - h), min(1.0, c + h)


def wilson_vec(K, N, z=1.96):
    Ns = np.where(N > 0, N, 1.0)
    ph = K / Ns
    den = 1 + z * z / Ns
    c = (ph + z * z / (2 * Ns)) / den
    h = z * np.sqrt(ph * (1 - ph) / Ns + z * z / (4 * Ns * Ns)) / den
    return np.maximum(0.0, c - h), np.minimum(1.0, c + h)


def wilson_power(n, p_true, p_model):
    """真實機率 p_true、n 筆事件時，Wilson 95% 區間不含 p_model 的機率。"""
    s = 0.0
    for k in range(n + 1):
        lo, hi = wilson(k, n)
        if p_model < lo or p_model > hi:
            s += comb(n, k) * p_true ** k * (1 - p_true) ** (n - k)
    return s


def lower_median(v):
    v = np.sort(np.asarray(v))
    return v[(len(v) + 1) // 2 - 1]


def km(dur, obs):
    """Kaplan–Meier：回 (下中位 = 第一個 S(t) ≤ 0.5 的 t，或 None；S(t) 於 63/126/252/504)。"""
    dur = np.asarray(dur, float); obs = np.asarray(obs, bool)
    ts = np.unique(dur[obs])
    S = 1.0; med = None; surv = {}
    pts = []
    for t in ts:
        nr = (dur >= t).sum(); dd = ((dur == t) & obs).sum()
        S *= 1 - dd / nr
        pts.append((t, S))
        if med is None and S <= 0.5:
            med = t
    for H in HS:
        s = 1.0
        for t, sv in pts:
            if t <= H:
                s = sv
        surv[H] = s
    return med, surv


# ---------------------------------------------------------------- 資料
def load_assets():
    out = {}
    notes = []
    tr_csv = DATA / "taiex_tr_panel_2026-12-26.csv"
    if tr_csv.exists():
        d = pd.read_csv(tr_csv, parse_dates=["date"]).set_index("date")["adj_close"].dropna()
        out["台股含息 TAIEX_TR"] = d
        notes.append(f"台股含息：fadacai-tw data/curated/panel.parquet symbol=TAIEX_TR（轉存 {tr_csv.name}），{d.index[0].date()} → {d.index[-1].date()}，{len(d)} 筆")
        for dt, ref in (("2026-11-20", 83329.36), ("2026-10-06", 115208.0)):
            v = d.get(pd.Timestamp(dt), np.nan)
            notes.append(f"  對帳 {dt}: {v:,.2f}（文件值 {ref:,.2f}）" + (" 相符" if abs(v - ref) < 1.0 else " 不符"))
    else:
        notes.append("台股含息：找不到轉存 CSV，略過")
    cache = DATA / "dr_prices_2026-12-26.csv"
    if cache.exists():
        raw = pd.read_csv(cache, index_col=0, parse_dates=True)
    else:
        raw = yf.download(["^TWII", "SPY", "QQQ", "SMH", "^SOX", "IGV"], period="max", progress=False, auto_adjust=True)["Close"]
        raw.to_csv(cache)
    # 日期對齊：下載的日期是美股與台股交易日的聯集。台股只用 ^TWII 自己有收盤的列；美股先限縮到美股交易日（SPY 有收盤的列）
    out["台股不含息 ^TWII"] = raw["^TWII"].dropna()
    us = raw[raw["SPY"].notna()]
    notes.append(f"  日期對齊：下載聯集 {len(raw)} 列，其中美股交易日（SPY 有收盤）{len(us)} 列；美股報酬只在美股交易日上算，pct_change(fill_method=None)")
    out["SPY"] = us["SPY"].dropna()
    out["QQQ"] = us["QQQ"].dropna()
    sox = us["^SOX"].dropna()
    r_smh = us["SMH"].pct_change(fill_method=None)
    r_sox = sox.pct_change(fill_method=None)
    rs = r_smh.reindex(sox.index)
    sub = rs.isna() & r_sox.notna()
    rs = rs.where(rs.notna(), r_sox).dropna()
    notes.append(f"  半導體：SMH 報酬缺時用 ^SOX 報酬，共 {int(sub.sum())} 天，最後一天 {sub[sub].index[-1].date()}"
                 f"（SMH 第一筆收盤 {us['SMH'].first_valid_index().date()}）")
    out["半導體 SMH/^SOX"] = (1 + rs).cumprod()
    r_igv = us["IGV"].pct_change(fill_method=None); r_spy = us["SPY"].pct_change(fill_method=None)
    rr = pd.concat([rs.rename("smh"), r_igv.rename("igv"), r_spy.rename("spy")], axis=1).dropna()
    p0 = (1 + 0.52 * rr["smh"] + 0.33 * rr["igv"] + 0.15 * rr["spy"]).cumprod()
    out["P0（52%SMH+33%IGV+15%SPY）"] = p0
    for k, v in out.items():
        notes.append(f"  {k}: {v.index[0].date()} → {v.index[-1].date()}，{len(v)} 筆價格")
    # 帳戶代理：65% P0 + 35% SPY 每日再平衡（SPY 當 VOO）
    rp = p0.pct_change(fill_method=None)
    rspy = us["SPY"].reindex(p0.index).pct_change(fill_method=None)
    rb = (ACCT_W_P0 * rp + (1 - ACCT_W_P0) * rspy).dropna()
    blend = (1 + rb).cumprod()
    notes.append(f"  帳戶代理（{ACCT_W_P0*100:.0f}% P0 + {(1-ACCT_W_P0)*100:.0f}% SPY 每日再平衡）: {blend.index[0].date()} → {blend.index[-1].date()}，{len(blend)} 筆價格")
    # 限制說明用的數字
    lim = {}
    tw = out["台股不含息 ^TWII"]
    if "台股含息 TAIEX_TR" in out:
        tr = out["台股含息 TAIEX_TR"]
        s0 = tr.index[0]
        twp = tw.loc[:s0]
        lim["tr_start"] = s0; lim["tw_dd_at_tr_start"] = twp.iloc[-1] / twp.max() - 1
        lim["tw_days_yr"] = len(tr) / ((tr.index[-1] - tr.index[0]).days / 365.25)
    semi = out["半導體 SMH/^SOX"]
    p0s = p0.index[0]
    sp = semi.loc[:p0s]; spyp = out["SPY"].loc[:p0s]
    lim["p0_start"] = p0s; lim["semi_dd_at_p0"] = sp.iloc[-1] / sp.max() - 1; lim["spy_dd_at_p0"] = spyp.iloc[-1] / spyp.max() - 1
    ov = pd.concat([r_smh, r_sox], axis=1).dropna()
    yrs = len(ov) / 252
    lim["ov_start"] = ov.index[0]; lim["smh_ann"] = np.log1p(ov.iloc[:, 0]).sum() / yrs; lim["sox_ann"] = np.log1p(ov.iloc[:, 1]).sum() / yrs
    return out, notes, blend, lim


def load_account(spy_index):
    d = json.load(open(ROOT / "research" / "equity-marks.json"))
    ms = [m for m in d["marks"] if m["kind"] == "total" and not m.get("excluded")]
    mx = max(ms, key=lambda m: m["value"])
    last = max(ms, key=lambda m: m["date"])
    mxall = max(ms + d.get("manual", []), key=lambda m: m["value"])
    dd = last["value"] / mx["value"] - 1
    k = int(((spy_index > pd.Timestamp(mx["date"])) & (spy_index <= pd.Timestamp(last["date"]))).sum())
    return dict(peak=mx, last=last, dd=dd, k=k, peak_all=mxall, nmarks=len(ms))


# ---------------------------------------------------------------- 模擬主迴圈
def simulate(gen, N, nsim, seed, cond_specs=()):
    """gen(n, rng) → (n, N-1) 日對數報酬。回傳 dict：N/K/R (nd,nh,nsim)；unc (nh,nsim) 每條路徑所有交易日的 H 日平均報酬；
    cond[key] = (Nd,Kd,Ne,Ke) 各 (nh,nsim)。"""
    rng = np.random.default_rng(seed)
    shp = (len(DS), len(HS), nsim)
    res = dict(N=np.zeros(shp), K=np.zeros(shp), R=np.zeros(shp), unc=np.zeros((len(HS), nsim)),
               cond={s[0]: tuple(np.zeros((len(HS), nsim)) for _ in range(4)) for s in cond_specs})
    for c0 in range(0, nsim, CHUNK):
        n = min(CHUNK, nsim - c0)
        P = to_price(gen(n, rng))
        DD, pk, nxt, nh = structure(P)
        Nc, Kc, Rc = event_cells(P, DD, pk, nxt)
        res["N"][:, :, c0:c0 + n] = Nc; res["K"][:, :, c0:c0 + n] = Kc; res["R"][:, :, c0:c0 + n] = Rc
        for b, H in enumerate(HS):
            res["unc"][b, c0:c0 + n] = (P[:, H:] / P[:, :-H] - 1).mean(1)
        for key, d, k in cond_specs:
            arrs = cond_cells(DD, pk, nxt, d, k)
            for j in range(4):
                res["cond"][key][j][:, c0:c0 + n] = arrs[j]
    return res


def summarize(res):
    p, se = ratio_se(res["K"], res["N"])
    with np.errstate(invalid="ignore", divide="ignore"):
        mr = res["R"].sum(-1) / res["N"].sum(-1)
    out = dict(p=p, se=se, ret=mr, nev=res["N"].sum(-1))
    out["cond"] = {k: dict(day=ratio_se(v[1], v[0]) + (v[0].sum(-1),), ep=ratio_se(v[3], v[2]) + (v[2].sum(-1),))
                   for k, v in res["cond"].items()}
    return out


# ---------------------------------------------------------------- 歷史
def hist_all(P):
    P2 = P[None, :]
    DD, pk, nxt, nh = structure(P2)
    return P2, DD, pk, nxt, nh


def section1(name, P, idxdates):
    P2, DD, pk, nxt, nh = hist_all(P)
    N = len(P)
    Nc, Kc, Rc = event_cells(P2, DD, pk, nxt)
    dd1, pk1, nxt1 = DD[0], pk[0], nxt[0]
    uncond = {}
    for H in HS:
        r = P[H:] / P[:-H] - 1
        uncond[H] = (r.mean(), np.median(r), len(r), np.log1p(r).mean())
    log(f"\n=== {name}：{idxdates[0].date()} → {idxdates[-1].date()}，{N} 筆價格；最新 DD {pct(dd1[-1])}（距前高 {N-1-pk1[-1]} 個交易日，前高日 {idxdates[pk1[-1]].date()}）===")
    log(f"{'d':>5} {'H':>4} {'事件數':>6} {'回到前高':>9} {'比例':>7} {'Wilson95%':>16} {'之後報酬均':>9} {'中位':>8} {'無條件均':>9} {'無條件中位':>10} {'之後最深再跌中位':>14}")
    cells = {}
    for a, d in enumerate(DS):
        t_all = np.nonzero(first_touch(DD, pk, d)[0])[0]
        for b, H in enumerate(HS):
            n = int(Nc[a, b, 0]); k = int(Kc[a, b, 0])
            tv = t_all[t_all + H <= N - 1]
            if n:
                rets = P[tv + H] / P[tv] - 1
                mins = np.array([P[t + 1:t + H + 1].min() / P[t] - 1 for t in tv])
                lo, hi = wilson(k, n)
                mean_r, med_r, med_min = rets.mean(), np.median(rets), np.median(mins)
                cells[(a, b)] = dict(n=n, k=k, p=k / n, lo=lo, hi=hi, ret=mean_r, medret=med_r, rets=rets)
                log(f"{d*100:>4.0f}% {H:>4} {n:>6} {k:>4}/{n:<4} {k/n*100:>6.1f}% [{lo*100:5.1f}%,{hi*100:5.1f}%] {mean_r*100:>+8.1f}% {med_r*100:>+7.1f}% {uncond[H][0]*100:>+8.1f}% {uncond[H][1]*100:>+9.1f}% {med_min*100:>+13.1f}%")
            else:
                cells[(a, b)] = dict(n=0, k=0)
                log(f"{d*100:>4.0f}% {H:>4} {n:>6} {'—':>9} {'—':>7} {'—':>16} {'—':>9} {'—':>8} {uncond[H][0]*100:>+8.1f}% {uncond[H][1]*100:>+9.1f}% {'—':>14}")
    log(f"  （無條件 = 同 H 所有交易日；樣本數 " + "、".join(f"H{H}: {uncond[H][2]}" for H in HS) + "）")
    # 回復日數
    log(f"  回復所需交易日（每個 d，全部首次觸線事件；未回者為設限，設限時間 = 觸線日到資料末日）")
    log(f"  兩個中位數都是下中位：第一個使累積回復比例 ≥ 50% 的天數；已回者用經驗分布（不含設限），KM 把設限納入")
    log(f"  {'d':>5} {'事件':>5} {'已回':>5} {'設限':>5} {'已回者下中位':>12} {'KM下中位':>9} {'KM1−S(63)':>10} {'1−S(126)':>9} {'1−S(252)':>9} {'1−S(504)':>9}")
    for a, d in enumerate(DS):
        t_all = np.nonzero(first_touch(DD, pk, d)[0])[0]
        if len(t_all) == 0:
            log(f"  {d*100:>4.0f}% {0:>5}")
            continue
        rec = nxt1[t_all] < BIG
        dur = np.where(rec, nxt1[t_all] - t_all, N - 1 - t_all)
        med, S = km(dur, rec)
        rm = lower_median(dur[rec]) if rec.any() else np.nan
        log(f"  {d*100:>4.0f}% {len(t_all):>5} {int(rec.sum()):>5} {int((~rec).sum()):>5} {rm:>12.0f} {('NA' if med is None else f'{med:.0f}'):>9} "
            + " ".join(f"{(1-S[H])*100:>9.1f}%" for H in HS))
    # 事件清單
    for d in (-0.20, -0.30):
        a = DS.index(d)
        t_all = np.nonzero(first_touch(DD, pk, d)[0])[0]
        log(f"  事件清單 d={d*100:.0f}%（觸線日｜該日DD｜前高日｜距前高日數｜回到前高日｜回復日數｜該段最深DD）")
        for t in t_all:
            pki = pk1[t]
            nx = nxt1[t]
            end = nx if nx < BIG else N - 1
            tr = DD[0, pki:end + 1].min()
            rec_s = f"{idxdates[nx].date()}｜{nx - t}" if nx < BIG else "未回｜—"
            log(f"    {idxdates[t].date()}｜{dd1[t]*100:.1f}%｜{idxdates[pki].date()}｜{t-pki}｜{rec_s}｜{tr*100:.1f}%")
    return dict(cells=cells, uncond=uncond, hist=(Nc[:, :, 0], Kc[:, :, 0], Rc[:, :, 0]))


# ---------------------------------------------------------------- 第 2 段
def section2(name, hist_res, sims):
    cells = hist_res["cells"]
    log(f"\n--- {name}：歷史 vs 模型 回到前高機率（模型欄為 p ± 蒙地卡羅標準誤）---")
    hdr = f"{'d':>5} {'H':>4} {'n':>4} {'歷史':>7} {'Wilson95%':>15} | " + " ".join(f"{lab:>16}" for _, lab in MODELS)
    log(hdr)
    stat = {m: dict(out=0, tot=0, hi=0, lo=0, ll=0.0, nn=0) for m, _ in MODELS}
    for a, d in enumerate(DS):
        for b, H in enumerate(HS):
            c = cells[(a, b)]
            if c["n"] == 0:
                continue
            row = f"{d*100:>4.0f}% {H:>4} {c['n']:>4} {c['p']*100:>6.1f}% [{c['lo']*100:5.1f},{c['hi']*100:5.1f}] | "
            for m, _ in MODELS:
                p = sims[m]["p"][a, b]; se = sims[m]["se"][a, b]
                flag = ""
                if c["n"] >= 5:
                    stat[m]["tot"] += 1
                    if p < c["lo"]:
                        stat[m]["out"] += 1; stat[m]["lo"] += 1; flag = "↓"
                    elif p > c["hi"]:
                        stat[m]["out"] += 1; stat[m]["hi"] += 1; flag = "↑"
                pc = min(max(p, 0.01), 0.99) if not np.isnan(p) else np.nan
                if not np.isnan(pc):
                    stat[m]["ll"] += c["k"] * np.log(pc) + (c["n"] - c["k"]) * np.log(1 - pc)
                    stat[m]["nn"] += c["n"]
                row += f"{p*100:>8.1f}±{se*100:4.1f}%{flag:>2} "
            log(row.rstrip())
    log("  （↑/↓ = 模型機率高於/低於歷史 Wilson 區間，只標歷史事件數 ≥ 5 的格）")
    log(f"  落在 Wilson 區間外的格數（歷史事件 ≥ 5 的格）與平均對數概似（每個歷史事件；同一段回撤出現在多個門檻與視窗，不獨立，只當描述）")
    for m, lab in MODELS:
        s = stat[m]
        log(f"    {lab:<12} 區間外 {s['out']}/{s['tot']}（模型偏高 {s['hi']}、偏低 {s['lo']}）  平均對數概似 {s['ll']/s['nn']:.4f}（事件 {s['nn']}）")
    log(f"--- {name}：首次觸線後 H 日報酬平均：歷史 vs 模型 ---")
    log(f"{'d':>5} {'H':>4} {'n':>4} {'歷史':>8} | " + " ".join(f"{lab:>12}" for _, lab in MODELS))
    for a, d in enumerate(DS):
        for b, H in enumerate(HS):
            c = cells[(a, b)]
            if c["n"] == 0:
                continue
            row = f"{d*100:>4.0f}% {H:>4} {c['n']:>4} {c['ret']*100:>+7.1f}% | "
            row += " ".join(f"{sims[m]['ret'][a, b]*100:>+11.1f}%" for m, _ in MODELS)
            log(row)
    return stat


def pseudo_out_counts(res, pm, nmin=5):
    """把每條模擬路徑當成一段假歷史：該路徑事件數 ≥ nmin 的格，Wilson 區間不含模型合併機率 pm 的格數。回 (counts, cells)。"""
    K, N = res["K"], res["N"]
    lo, hi = wilson_vec(K, N)
    pmb = pm[..., None]
    ok = (N >= nmin) & ~np.isnan(pmb)
    flag = ok & ((pmb < lo) | (pmb > hi))
    return flag.sum((0, 1)), ok.sum((0, 1))


# ---------------------------------------------------------------- 第 3 段
def cond_hist(P, d, k):
    P2, DD, pk, nxt, nh = hist_all(P)
    N = len(P)
    idx = np.arange(N)
    Nd, Kd, Ne, Ke = cond_cells(DD, pk, nxt, d, k)
    m = cond_mask(DD, pk, d, k)[0]
    rt = nxt[0] - idx
    out = []
    for b, H in enumerate(HS):
        sel = m & (idx <= N - 1 - H)
        nd = int(Nd[b, 0]); kd = int(Kd[b, 0]); ne = int(Ne[b, 0]); ke = int(Ke[b, 0])
        if nd == 0:
            out.append(dict(nd=0)); continue
        e = pk[0][sel]; rec = rt[sel] <= H
        ue, cnt = np.unique(e, return_counts=True)
        pin = np.mean([rec[e == u].mean() for u in ue])
        lo, hi = wilson(ke, ne)
        out.append(dict(nd=nd, kd=kd, ne=ne, ke=ke, lo=lo, hi=hi, pin=pin, share=cnt.max() / cnt.sum()))
    return out


def section3(rows, acct_note):
    log("\n====================== 第 3 段：以現在的狀態為條件 ======================")
    log("條件 A：DD 在 [d−2.5pp, d+2.5pp] 且距前高交易日數在 [k/2, 2k]；條件 B：只用 DD 條件。d、k = 該標的最新值。")
    log("歷史主欄＝段等權：每段回撤只取第一個符合條件（且之後有 H 日資料）的交易日，k/n 是段數，附 Wilson 95% 區間。")
    log("附欄：段內平均＝每段內所有符合日的回復比例再各段平均；日加權＝所有符合日（日與日重疊；越晚回復的段日數越多，偏低）；")
    log("      最大段占比＝日數最多的一段占所有符合日的比例。有效樣本是段數，不是日數。")
    log("模型欄：同一支函式在模擬路徑上算，「段」＝段等權、「日」＝日加權，各為 p（蒙地卡羅標準誤見 ±）。同口徑才可比。")
    log(acct_note)
    for r in rows:
        log(f"\n[{r['name']}] 最新 DD {pct(r['d'])}，距前高 {r['k']} 個交易日" + (f"（{r['note']}）" if r.get("note") else ""))
        if r.get("at_peak"):
            log("  目前在前高（DD=0），無條件可套。")
            continue
        for mode, lab in (("dk", "條件 A（DD ± 2.5pp 且距峰 [k/2, 2k]）"), ("d", "條件 B（只用 DD 條件）")):
            log(f"  {lab}")
            mh = " ".join(f"{lab2+' 段/日':>24}" for _, lab2 in COND_MODELS)
            log(f"    {'H':>4} | {'段 k/n':>7} {'段等權':>7} {'Wilson95%':>15} {'段內平均':>8} {'日加權':>7} {'日數':>5} {'最大段占比':>9} | {mh}")
            for b, H in enumerate(HS):
                h = r["hist"][mode][b]
                if h["nd"] == 0:
                    hs = f"{'0/0':>7} {'NA':>7} {'—':>15} {'NA':>8} {'NA':>7} {0:>5} {'—':>9}"
                else:
                    hs = (f"{h['ke']:>3}/{h['ne']:<3} {h['ke']/h['ne']*100:>6.1f}% [{h['lo']*100:5.1f},{h['hi']*100:5.1f}] "
                          f"{h['pin']*100:>7.1f}% {h['kd']/h['nd']*100:>6.1f}% {h['nd']:>5} {h['share']*100:>8.0f}%")
                cols = []
                for m, _ in COND_MODELS:
                    c = r["sim"][m][mode]
                    pe, se_e, ne = c["ep"]; pdd, se_d, nd = c["day"]
                    if nd[b] > 0:
                        cols.append(f"{pe[b]*100:5.1f}±{se_e[b]*100:3.1f}/{pdd[b]*100:5.1f}±{se_d[b]*100:3.1f}%")
                    else:
                        cols.append("NA")
                log(f"    {H:>4} | {hs} | " + " ".join(f"{c:>24}" for c in cols))


# ---------------------------------------------------------------- 第 4 段
def bucket_masks(DD):
    return [DD > -0.05,
            (DD <= -0.05) & (DD > -0.10),
            (DD <= -0.10) & (DD > -0.20),
            (DD <= -0.20) & (DD > -0.30),
            DD <= -0.30]


def section4(name, P, x, seed):
    N = len(P)
    P2, DD, pk, nxt, nh = hist_all(P)
    epi = np.cumsum(nh[0])
    log(f"\n--- {name}：依當日 DD 分桶，之後 H 日報酬 ---")
    log("  （重抽＝定常區塊重抽、平均區塊 = H，會保留歷史的長天期相依，重抽差均不是虛無分布的平均；段數 ≤ 3 的桶不給區間）")
    for H in (63, 126, 252):
        fwd = P[H:] / P[:-H] - 1
        dd = DD[0][:N - H]
        ep = epi[:N - H]
        um = fwd.mean()
        masks = bucket_masks(dd)
        # 重抽
        rng = np.random.default_rng([seed, H])
        diffs = np.full((NB, 5), np.nan)
        for c0 in range(0, NB, CHUNK):
            n = min(CHUNK, NB - c0)
            r = gen_m1(x, n, rng, H)
            Pb = to_price(r)
            Mb = np.maximum.accumulate(Pb, axis=1)
            Db = (Pb / Mb - 1)[:, :N - H]
            fb = Pb[:, H:] / Pb[:, :N - H] - 1
            ub = fb.mean(1)
            for j, mk in enumerate(bucket_masks(Db)):
                cnt = mk.sum(1)
                with np.errstate(invalid="ignore", divide="ignore"):
                    diffs[c0:c0 + n, j] = np.where(cnt > 0, (fb * mk).sum(1) / cnt - ub, np.nan)
        log(f"  H={H}（無條件：均 {um*100:+.2f}%、中位 {np.median(fwd)*100:+.2f}%、為正 {np.mean(fwd>0)*100:.1f}%、{len(fwd)} 日）")
        log(f"    {'DD 桶':>10} {'日數':>6} {'段數':>5} {'均':>8} {'中位':>8} {'為正%':>7} {'減無條件均':>10} | {'重抽差均':>8} {'重抽2.5%':>9} {'97.5%':>8} {'basic區間':>18} {'重抽有效':>8}")
        for j, mk in enumerate(masks):
            n = int(mk.sum())
            if n == 0:
                log(f"    {BUCKETS[j]:>10} {0:>6}")
                continue
            f = fwd[mk]
            obs = f.mean() - um
            nep = len(np.unique(ep[mk]))
            col = diffs[:, j]
            ok = ~np.isnan(col)
            if nep <= 3:
                tail = "段數不足（≤ 3 段），不給區間"
            elif ok.sum() > 10:
                lo, hi = np.percentile(col[ok], [2.5, 97.5]); mb = col[ok].mean()
                bl, bh = 2 * obs - hi, 2 * obs - lo
                tail = f"{mb*100:>+7.2f}% {lo*100:>+8.2f}% {hi*100:>+7.2f}% [{bl*100:+6.2f}%,{bh*100:+6.2f}%] {ok.sum():>8}"
            else:
                tail = f"{'NA':>8}  (重抽有效 {ok.sum()})"
            log(f"    {BUCKETS[j]:>10} {n:>6} {nep:>5} {f.mean()*100:>+7.2f}% {np.median(f)*100:>+7.2f}% {np.mean(f>0)*100:>6.1f}% {obs*100:>+9.2f}% | {tail}")


def event_test(names, S1, sims_raw):
    log("\n" + "=" * 100)
    log("第 4 段（續）：首次觸線後 H 日平均報酬 − 無條件平均，在模擬虛無分布下的單尾 p")
    log("=" * 100)
    log("觀察差＝歷史事件平均報酬 − 歷史所有交易日的 H 日平均報酬。虛無分布＝每條模擬路徑的同一統計量（只用有事件的路徑），")
    log("p＝虛無 ≥ 觀察的比例。M1 區塊 21／63／126 會保留歷史的短／中／長天期相依，區塊越長越接近歷史本身，p 越保守。")
    log("去最大＝去掉報酬最大的一筆後的差距；對數版＝事件平均對數報酬 − 所有交易日平均對數報酬。M0 虛無均＝M0 路徑統計量的平均（機械偏差參考）。")
    for name in names:
        h = S1[name]
        log(f"\n[{name}]")
        log(f"  {'d':>5} {'H':>4} {'n':>3} {'觀察差':>8} {'去最大':>8} {'對數版':>8} | {'p M0':>6} {'p M1_21':>8} {'p M1_63':>8} {'p M1_126':>9} | {'M0虛無均':>8} {'有事件路徑M0':>11}")
        for a, d in enumerate(DS):
            for H in TEST_HS:
                b = HS.index(H)
                c = h["cells"][(a, b)]
                if c["n"] == 0:
                    continue
                rets = c["rets"]
                un, _, _, unl = h["uncond"][H]
                obs = rets.mean() - un
                lmo = (np.delete(rets, np.argmax(rets)).mean() - un) if len(rets) > 1 else np.nan
                lg = np.log1p(rets).mean() - unl
                ps = []; m0mean = np.nan; m0n = 0
                for m in NULL_MODELS:
                    r = sims_raw[name][m]
                    Nn = r["N"][a, b]; R = r["R"][a, b]; U = r["unc"][b]
                    ok = Nn > 0
                    dpp = R[ok] / Nn[ok] - U[ok]
                    ps.append(np.mean(dpp >= obs) if ok.any() else np.nan)
                    if m == "M0":
                        m0mean = dpp.mean() if ok.any() else np.nan; m0n = int(ok.sum())
                lmo_s = f"{'NA':>9}" if np.isnan(lmo) else f"{lmo*100:+7.1f}pp"
                log(f"  {d*100:>4.0f}% {H:>4} {c['n']:>3} {obs*100:>+7.1f}pp {lmo_s} {lg*100:>+6.1f}pp | {ps[0]:>6.3f} {ps[1]:>8.3f} {ps[2]:>8.3f} {ps[3]:>9.3f} | {m0mean*100:>+7.1f}pp {m0n:>11}")


# ---------------------------------------------------------------- 主程式
def main():
    assets, notes, blend, lim = load_assets()
    log("資料來源與對帳")
    for n in notes:
        log("  " + n)
    log(f"NSIM={NSIM}  NB={NB}  SEED={SEED}  CHUNK={CHUNK}")
    spy_idx = assets["SPY"].index
    acct = load_account(spy_idx)
    log(f"  帳戶標記（equity-marks，kind=total 且未排除，共 {acct['nmarks']} 筆）：最高 {acct['peak']['value']:,.2f}（{acct['peak']['date']}），"
        f"最新 {acct['last']['value']:,.2f}（{acct['last']['date']}）→ DD {acct['dd']*100:.2f}%，距峰 {acct['k']} 個交易日（以 SPY 交易日計）；"
        f"含 manual 後最高 {acct['peak_all']['value']:,.2f}（{acct['peak_all']['date']}）")
    log("  標記是日記快照、非每日，峰值可能被漏掉；帳戶 DD 只用來定位狀態。")

    log("\n讀這份輸出要知道的限制")
    if "tr_start" in lim:
        log(f"  1. 台股含息從 {lim['tr_start'].date()} 起算，當天 ^TWII 距 2000 年高點 {lim['tw_dd_at_tr_start']*100:.1f}%：序列從低檔起算，"
            f"沒有「2000 年起很多年回不到前高」那一段（^TWII 有）。")
    log(f"  2. P0 從 {lim['p0_start'].date()} 起算（IGV 上市），當天半導體距前高 {lim['semi_dd_at_p0']*100:.1f}%、SPY {lim['spy_dd_at_p0']*100:.1f}%："
        f"P0 的第一個「前高」是大跌之後的水準。")
    log(f"  3. 半導體 2000-06 前用 ^SOX，是不含息的價格指數；{lim['ov_start'].date()} 起兩者重疊期年化對數報酬 SMH {lim['smh_ann']*100:.2f}%、"
        f"^SOX {lim['sox_ann']*100:.2f}%（差約 {(lim['smh_ann']-lim['sox_ann'])*100:.1f}pp／年）。")
    if "tw_days_yr" in lim:
        log(f"  4. 台股一年約 {lim['tw_days_yr']:.0f} 個交易日：H=252 在台股約 {252/lim['tw_days_yr']:.2f} 年；HMM 年化一律 ×252（台股年化報酬略高估）。")
    log("  5. 有效樣本是回撤段數，不是日數：同一段回撤會同時出現在多個門檻、視窗與條件日裡。")
    log("  6. SPY、QQQ、半導體、^TWII 是活下來並一路創高的指數，P0 是事後挑的組合；模型重抽的是同一條序列的報酬，共享這個高漂移。")

    S1, S2, hmm_pars = {}, {}, {}
    cond_rows = []
    sims_store, sims_raw = {}, {}
    pseudo = {}
    p0_name = None
    for ai, (name, ser) in enumerate(assets.items()):
        P = ser.to_numpy(float)
        dates = ser.index
        N = len(P)
        x = np.diff(np.log(P))
        log("\n" + "=" * 100)
        log(f"########## {name} ##########")
        log("=" * 100)
        h1 = section1(name, P, dates)
        S1[name] = h1
        par, ll = fit_hmm2(x)
        describe_hmm(par, ll, name)
        hmm_pars[name] = (par, ll)
        P2, DD, pk, nxt, nh = hist_all(P)
        d_now = DD[0, -1]; k_now = int(N - 1 - pk[0, -1])
        specs = []
        if d_now < -1e-12:
            specs = [("dk", d_now, k_now), ("d", d_now, None)]
        is_p0 = name.startswith("P0")
        if is_p0:
            p0_name = name
            specs += [("acct_dk", acct["dd"], acct["k"]), ("acct_d", acct["dd"], None)]
        sims, raws = {}, {}
        for mi, (m, lab) in enumerate(MODELS):
            seed_seq = [SEED, ai, mi]
            if m == "M0":
                gen = lambda n, rng, x=x: gen_m0(x, n, rng)
            elif m.startswith("M1"):
                L = int(m.split("_")[1])
                gen = lambda n, rng, x=x, L=L: gen_m1(x, n, rng, L)
            else:
                gen = lambda n, rng, par=par, T=N - 1: gen_m2(par, n, T, rng)
            cs = specs if m in [c[0] for c in COND_MODELS] else ()
            res = simulate(gen, N, NSIM, seed_seq, cs)
            sims[m] = summarize(res)
            if m in NULL_MODELS:
                raws[m] = dict(N=res["N"], K=res["K"], R=res["R"], unc=res["unc"])
            log(f"  [{name}] {lab} 模擬完成（{time.time()-T0:.0f}s）")
        sims_store[name] = sims; sims_raw[name] = raws
        S2[name] = section2(name, h1, sims)
        pseudo[name] = pseudo_out_counts(raws["M0"], sims["M0"]["p"])[0]

        def mk_row(nm, d, k, key_dk, key_d, sims_=sims, P_=P, note=None):
            r = dict(name=nm, d=d, k=k, note=note)
            r["hist"] = {"dk": cond_hist(P_, d, k), "d": cond_hist(P_, d, None)}
            r["sim"] = {m: {"dk": sims_[m]["cond"][key_dk], "d": sims_[m]["cond"][key_d]} for m, _ in COND_MODELS}
            return r
        if d_now >= -1e-12:
            cond_rows.append(dict(name=name, d=d_now, k=k_now, at_peak=True))
        else:
            cond_rows.append(mk_row(name, d_now, k_now, "dk", "d"))
        if is_p0:
            p0_acct_row = mk_row("帳戶（對照：純 P0 代理）", acct["dd"], acct["k"], "acct_dk", "acct_d",
                                 note=f"峰 {acct['peak']['date']}、最新 {acct['last']['date']}；歷史與模型皆為 P0")
        section4(name, P, x, SEED + ai)
        log(f"  [{name}] 完成，累計 {time.time()-T0:.0f}s")

    # 帳戶代理：65% P0 + 35% SPY（只算第 3 段要用的模擬）
    log("\n" + "=" * 100)
    lab_b = f"帳戶代理（{ACCT_W_P0*100:.0f}% P0 + {(1-ACCT_W_P0)*100:.0f}% SPY 每日再平衡）"
    log(f"########## {lab_b}：只用於第 3 段帳戶列 ##########")
    log("=" * 100)
    Pb = blend.to_numpy(float); xb = np.diff(np.log(Pb)); Nb = len(Pb)
    Mb = np.maximum.accumulate(Pb)
    log(f"  {blend.index[0].date()} → {blend.index[-1].date()}，{Nb} 筆價格；年化波動 {xb.std()*np.sqrt(252)*100:.1f}%"
        f"（P0 {np.diff(np.log(assets[p0_name].to_numpy(float))).std()*np.sqrt(252)*100:.1f}%）；代理本身最新 DD {pct(Pb[-1]/Mb[-1]-1)}")
    parb, llb = fit_hmm2(xb)
    describe_hmm(parb, llb, lab_b)
    specs_b = [("acct_dk", acct["dd"], acct["k"]), ("acct_d", acct["dd"], None)]
    sims_b = {}
    for mi, (m, lab) in enumerate(COND_MODELS):
        if m.startswith("M1"):
            L = int(m.split("_")[1])
            gen = lambda n, rng, L=L: gen_m1(xb, n, rng, L)
        else:
            gen = lambda n, rng: gen_m2(parb, n, Nb - 1, rng)
        sims_b[m] = summarize(simulate(gen, Nb, NSIM, [SEED, 77, mi], specs_b))
        log(f"  [{lab_b}] {lab} 模擬完成（{time.time()-T0:.0f}s）")
    acct_row = dict(name=f"帳戶（主口徑：{lab_b}）", d=acct["dd"], k=acct["k"],
                    note=f"峰 {acct['peak']['date']}、最新 {acct['last']['date']}；歷史與模型皆為代理",
                    hist={"dk": cond_hist(Pb, acct["dd"], acct["k"]), "d": cond_hist(Pb, acct["dd"], None)},
                    sim={m: {"dk": sims_b[m]["cond"]["acct_dk"], "d": sims_b[m]["cond"]["acct_d"]} for m, _ in COND_MODELS})
    cond_rows.append(acct_row)
    cond_rows.append(p0_acct_row)

    # 第 1 段彙整：首次觸線 vs 無條件
    log("\n" + "=" * 100)
    log("第 1 段彙整：首次觸線事件口徑，之後 H 日報酬平均（事件數）與減無條件平均（所有交易日）")
    log("=" * 100)
    for H in (63, 126, 252):
        b = HS.index(H)
        log(f"\nH={H}：每格 = 事件平均報酬（n）｜減無條件平均")
        log(f"{'標的':<28} {'無條件均':>8} | " + " ".join(f"{d*100:>15.0f}%" for d in DS))
        for name in assets:
            h = S1[name]
            cs = []
            for a, d in enumerate(DS):
                c = h["cells"][(a, b)]
                if c["n"] == 0:
                    cs.append(f"{'—':>16}")
                else:
                    cs.append(f"{c['ret']*100:+6.1f}%({c['n']:>2})｜{(c['ret']-h['uncond'][H][0])*100:+5.1f}")
            log(f"{name:<28} {h['uncond'][H][0]*100:>+7.1f}% | " + " ".join(f"{c:>16}" for c in cs))
        log("  （同一標的內不同 d 的事件有重疊：同一段回撤的 −10% 事件與 −20% 事件共用後續路徑）")

    event_test(list(assets.keys()), S1, sims_raw)

    # OOS
    log("\n" + "=" * 100)
    log("樣本外：SPY 與 ^TWII 各切前後兩半（以日報酬數對半）；前半配 M1（區塊63）、M2，預測後半首次觸線回復比例（後半從自己的起點重算前高）")
    log("=" * 100)
    pw = wilson_power(6, 0.5, 0.3)
    log(f"檢定力：後半每格只有 1–10 筆事件。例：n=6、真實回復機率 50%、模型說 30%，Wilson 95% 區間不含 30% 的機率只有 {pw*100:.1f}%。")
    log("所以下面「幾格落在區間外」只是描述，不代表模型合格或不合格。")
    for ai, nm in ((2, "SPY"), (1, "台股不含息 ^TWII")):
        ser = assets[nm]
        P = ser.to_numpy(float); x = np.diff(np.log(P)); T = len(x); cut = T // 2
        x1, x2 = x[:cut], x[cut:]
        P2 = P[cut:]
        P2 = P2 / P2[0]
        d1 = ser.index[:cut + 1]; d2 = ser.index[cut:]
        log(f"\n[{nm}] 前半 {d1[0].date()}→{d1[-1].date()}（{len(x1)} 日報酬）｜後半 {d2[0].date()}→{d2[-1].date()}（{len(x2)} 日報酬）")
        par1, ll1 = fit_hmm2(x1)
        describe_hmm(par1, ll1, nm + " 前半")
        N2 = len(P2)
        r1 = simulate(lambda n, rng: gen_m1(x1, n, rng, 63, T=N2 - 1), N2, NSIM, [SEED, 90, ai, 1])
        r2 = simulate(lambda n, rng: gen_m2(par1, n, N2 - 1, rng), N2, NSIM, [SEED, 90, ai, 2])
        s1, s2 = summarize(r1), summarize(r2)
        Pa, DDa, pka, nxta, _ = hist_all(P2)
        Nc, Kc, Rc = event_cells(Pa, DDa, pka, nxta)
        Pbb, DDb, pkb, nxtb, _ = hist_all(P[:cut + 1])
        Nb_, Kb_, Rb_ = event_cells(Pbb, DDb, pkb, nxtb)
        log(f"  {'d':>5} {'H':>4} | {'前半 k/n':>9} {'後半 n':>6} {'後半實際':>9} {'Wilson95%':>15} | {'M1(前半)':>14} {'M2(前半)':>14}")
        cnt = {"M1": [0, 0], "M2": [0, 0]}
        for a, d in enumerate(DS):
            for b, H in enumerate(HS):
                n = int(Nc[a, b, 0]); k = int(Kc[a, b, 0])
                fh = f"{int(Kb_[a,b,0])}/{int(Nb_[a,b,0])}"
                if n == 0:
                    log(f"  {d*100:>4.0f}% {H:>4} | {fh:>9} {0:>6} {'—':>9}")
                    continue
                lo, hi = wilson(k, n)
                c1 = f"{s1['p'][a,b]*100:>6.1f}±{s1['se'][a,b]*100:4.1f}%"
                c2 = f"{s2['p'][a,b]*100:>6.1f}±{s2['se'][a,b]*100:4.1f}%"
                if n >= 5:
                    for key, s in (("M1", s1), ("M2", s2)):
                        cnt[key][1] += 1
                        if s["p"][a, b] < lo or s["p"][a, b] > hi:
                            cnt[key][0] += 1
                log(f"  {d*100:>4.0f}% {H:>4} | {fh:>9} {n:>6} {k/n*100:>8.1f}% [{lo*100:5.1f},{hi*100:5.1f}] | {c1:>14} {c2:>14}")
        log(f"  描述：後半事件 ≥5 的格共 {cnt['M1'][1]} 格，模型機率落在後半 Wilson 區間外的格數 M1 {cnt['M1'][0]}、M2 {cnt['M2'][0]}"
            f"（檢定力低，不據此判斷模型好壞）")

    acct_note = (f"帳戶列：主口徑用 {lab_b}（SPY 當 VOO 停泊），另列純 P0 對照。"
                 "帳戶持有的是個股、不是指數：沒有成分汰換、單一個股報酬右偏使中位數較低，代理給的回復機率偏高，偏差方向往下、未量化。")
    section3(cond_rows, acct_note)

    # HMM 參數彙整
    log("\n" + "=" * 100)
    log("兩狀態模型參數彙整（全樣本擬合，日對數報酬）")
    log("=" * 100)
    log(f"{'標的':<28} {'狀態0 年化均':>11} {'狀態0 年化波動':>12} {'P(0→0)':>8} {'預期停留':>9} {'穩態':>6} | {'狀態1 年化均':>11} {'狀態1 年化波動':>12} {'P(1→1)':>8} {'預期停留':>9} {'穩態':>6}")
    for nm, (par, ll) in list(hmm_pars.items()) + [(lab_b, (parb, llb))]:
        mu, sd, A, pi = par; st = stationary(A)
        log(f"{nm:<28} {mu[0]*252*100:>+10.1f}% {sd[0]*np.sqrt(252)*100:>11.1f}% {A[0,0]:>8.4f} {1/(1-A[0,0]):>8.1f}日 {st[0]*100:>5.1f}% | "
            f"{mu[1]*252*100:>+10.1f}% {sd[1]*np.sqrt(252)*100:>11.1f}% {A[1,1]:>8.4f} {1/(1-A[1,1]):>8.1f}日 {st[1]*100:>5.1f}%")

    # 第 2 段彙整
    log("\n" + "=" * 100)
    log("第 2 段彙整：各模型落在歷史 Wilson 區間外的格數（歷史事件 ≥ 5 的格）")
    log("=" * 100)
    log("每格 = 區間外/總格（偏低 L、偏高 H）｜平均對數概似；欄依區塊長度排列：M0（無相依）→ M1 21 → 63 → 126，M2 另列")
    order = [("M0", "M0 iid"), ("M1_21", "M1 區塊21"), ("M1_63", "M1 區塊63"), ("M1_126", "M1 區塊126"), ("M2", "M2 HMM")]
    log(f"{'標的':<28} " + " ".join(f"{lab:>26}" for _, lab in order))
    tot = {m: [0, 0, 0, 0] for m, _ in order}
    for nm, st in S2.items():
        cells = []
        for m, _ in order:
            s = st[m]
            tot[m][0] += s["out"]; tot[m][1] += s["tot"]; tot[m][2] += s["lo"]; tot[m][3] += s["hi"]
            cells.append(f"{s['out']}/{s['tot']}(L{s['lo']} H{s['hi']}) ll {s['ll']/s['nn']:.4f}".rjust(26))
        log(f"{nm:<28} " + " ".join(cells))
    log(f"{'合計':<28} " + " ".join(f"{tot[m][0]}/{tot[m][1]}(L{tot[m][2]} H{tot[m][3]})".rjust(26) for m, _ in order))
    log("\n多重比較基準：把每條 M0 模擬路徑當成一段假歷史，用同樣的格子（該路徑事件數 ≥ 5）數 Wilson 區間不含 M0 合併機率的格數")
    log(f"{'標的':<28} {'實際（M0）':>10} {'假歷史平均':>10} {'假歷史 ≥ 實際的比例':>18}")
    tot_obs = 0; tot_null = np.zeros(NSIM)
    for nm in S2:
        obs = S2[nm]["M0"]["out"]; nul = pseudo[nm]
        tot_obs += obs; tot_null = tot_null + nul
        log(f"{nm:<28} {obs:>10} {nul.mean():>10.2f} {np.mean(nul >= obs):>18.3f}")
    log(f"{'合計（各標的路徑 i 相加）':<28} {tot_obs:>10} {tot_null.mean():>10.2f} {np.mean(tot_null >= tot_obs):>18.3f}")
    log(f"\n總耗時 {time.time()-T0:.0f} 秒")


if __name__ == "__main__":
    main()
