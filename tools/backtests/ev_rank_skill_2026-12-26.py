"""EV 預測帳的「排序能力」：EV 高的名字，實際報酬是不是真的比較高？（2026-12-26）

問題
  tools/ev_ledger.py stats 只看平均誤差（實際 − EV 的平均）與機率校準，沒有單獨看排序。
  就算整批 EV 都偏高（水平偏差），只要排序有資訊，EV 仍可拿來比較「誰比誰好」；反過來，平均誤差很小也可能完全不會排序。
  本腳本只量這件事，不下結論、不建議改規則。

資料
  research/ev-ledger.jsonl（唯讀）。每列 ticker／forecast_date／horizon_days／spot／ev_pct／p_*／fv_*／source／model／status／resolution。
  價格：yfinance auto_adjust 日收盤（還原價，算總報酬），快取在 data/ev_rank_skill_2026-12-26_px.pkl（--refresh 重抓）；
        快取缺的代號在記憶體內補抓、不寫回。未還原收盤（只用來比對登錄 spot）每次在記憶體內抓、不落地。
  更正版去重：id 去掉結尾 -rN 後相同且 forecast_date 相同的條目視為同一個預測，只留 N 最大的那筆（沒有 -rN 視為 N=0）。

共用定義
  起點比對：預測日前一個交易日收盤與 t0（≥ forecast_date 的第一個交易日）收盤，各用未還原收盤與 spot 比，取差距較小的那一天當「起點日」。
  兩個都差 > 8% → A 段標「登錄價不可驗」、B 段從主分析排除並列清單。
  分層置換 p：單尾 p1 = P(統計量_perm ≥ 觀察值)；雙尾 p2 以虛無分布中位數為中心：P(|perm − 中位數| ≥ |觀察值 − 中位數|)；分子分母各 +1。
  分層打亂時跨組成分保留，虛無分布中心不一定是 0（成對一致率不一定是 0.5），所以輸出同時印虛無中位數。

做法
  A 段　已驗收樣本（status=resolved，ev_pct 與 resolution.realized_pct 都有值）。PORTFOLIO（帳戶級）另列。
    登錄口徑：realized_pct 取自 ledger（相對登錄 spot）；SPY／SMH 取「t0 收盤 → ≤ realized_date 的最後一個收盤」報酬，excess = realized − 基準。
    收盤對收盤口徑：個股與 SPY／SMH 都從「起點日收盤」到「≤ realized_date 最後一個收盤」，還原價總報酬；ev_pct 照登錄值不換算。
    主表三列並排：原樣／去掉登錄價不可驗／去掉不可驗且去掉 ETF（ETF 以 yfinance quoteType 判定）。每列各自重算叢。
    每列報 n、叢數、Spearman ρ、Kendall τ-b、全樣本與叢內置換 p（20,000 次）、叢重抽 95% 區間（5,000 次）；叢定義照 ev_ledger.independent_n()
    （target_date 與叢錨點相差 ≤ 14 天視同一叢，貪婪法）。另報「逐一去掉一筆」ρ(ev, excess_spy) 的最小與最大值、叢內成對一致率。
    誤差拆解（pp²）：MSE_raw；扣偏差、線性再校準、只猜平均三者的留一交叉驗證 MSE；補回比例用交叉驗證版；樣本內版只列附註。
    依 horizon 帶與 model 分組（原樣，n ≥ 6 才列 ρ）；有機率與 bucket 的樣本只列各類別事前機率平均。
  B 段　未到期的 365 天預測（status=pending、horizon_days ≥ 180、ticker != PORTFOLIO、spot 與 ev_pct 有值）按市價期中評價。
    這不是驗收：預測是 365 天，這裡只看起點日後 21／63／126 個交易日與「至今」。
    個股報酬 = 還原價總報酬，從登錄 spot 起算（spot 先乘起點日的還原因子換成還原口徑）；SPY／SMH 從同一個起點日收盤起算，同口徑。
    「至今」主口徑只留持有 ≥ 21 個交易日；全體（持有 ≥ 1 日）列為敏感度。
    分桶主口徑 = 預測日的 ISO 週；敏感度：相鄰預測日 ≤ 7 日曆天單鏈併桶、同一個預測日。
    每個 h 報：n、桶數、合併 Spearman、桶內分層置換 p（20,000 次）、桶重抽 95% 區間、桶內成對一致率、Kendall τ-b、桶內百分位三分位表；
    再做 R35 門檻（ev ≥ hurdle + margin）分組、固定切點 0／10／20／30、source／model 分組、EV 組成（p_bull − p_bear；fv_base/spot − 1）。
    其他敏感度：不排除 8% 檢查；每檔只留最早一筆；每檔只留最新一筆（桶重新計算）。
  C 段　Fisher z 近似：單尾 5%、檢定力 80% 能偵測的最小 ρ（n 用樣本數與桶／叢數各算一次）。
  D 段　這個設計測不測得出來：假設 EV 完全準（365 日曆天 ≈ 252 交易日、線性累積），h 日的訊號標準差 = sd(ev) × h/252，
    期望 ρ ≈ 訊號標準差 / sd(excess_h)（兩者都用實測值）；現有 n 下單尾 5% 的檢定力（Fisher z）。另列 pending 365 天預測的到期時程。

用法：python3 ev_rank_skill_2026-12-26.py [--refresh]
輸出：stdout 與 data/ev_rank_skill_2026-12-26.out.txt
限制：唯讀 ledger；亂數 seed 固定（20261226）；沒有 scipy（名次、Kendall、常態分位數自己實作）。

首跑結論（2026-12-26；Sonnet 首版 → Opus 複驗抓到 3 個錯並修正後重跑）：
- 現在測不出來，兩邊都不能說。已驗收個股只有 13 筆／5 叢，要 ρ ≥ 0.66（以叢計 0.94）才偵測得到。
- 首版的 ρ(EV, 對 SPY 超額) −0.43 全靠 STRL 一筆：該筆登錄 spot 705.4 是補登時反推的，6/8 實際收 891.86。去掉它 −0.28，再去掉 ETF −0.06，
  改收盤對收盤 +0.11；去掉不可驗與 ETF 後逐一去掉一筆的範圍：登錄口徑 −0.24～+0.16、收盤對收盤 −0.08～+0.38。方向跟著口徑變。
- 「扣掉偏差也補不回來」同樣是 STRL 造成：去掉後扣偏差的交叉驗證 MSE 64.7 對只猜平均 42.7，仍略輸但差距在 12 筆的噪音內。
- 未到期 365 天預測的期中評價（109 筆）：21 日 ρ −0.04（n=40）、63 日 −0.01（n=29），桶內置換單尾 p 0.65／0.59。就算 EV 完全準，
  期望 ρ 也只有 0.08／0.21、檢定力 12%／29%——這個設計天生測不出來。
- 持有滿 21 日者至今 ρ −0.28（n=40，雙尾 p 0.06，換分桶法 0.05–0.29）：高 EV 三分位 −10.4pp、低 EV +7.7pp。方向為負但與 21 日那 40 筆是同一批、
  半導體 EV 較高而 SMH 同期下跌，只記方向。
- 真正能驗的時間：365 天預測 2027-06-05 起到期，6 月底前 7 筆、9 月底前 30 筆、年底前 109 筆。
- 已接進 `ev_ledger.py stats`「排序能力」一行（同預測週、同 horizon 帶內成對一致率＋桶內置換 p；成對數 <100 只記方向），到時自動出數字。
- 帳本問題：STRL 那筆已標 `spot_unverified`（平均高估 −11.43 → 去掉後 −8.23）；已驗收個股的 realized 是驗收當天盤中價（與收盤差 −2.7%～+2.0%）；
  13 筆有 6 筆是 8/3 事後補登。
"""
import sys, json, hashlib, time, warnings, re
from pathlib import Path
from statistics import NormalDist
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
T_START = time.time()
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
NAME = "ev_rank_skill_2026-12-26"
OUT = DATA / f"{NAME}.out.txt"
PKL = DATA / f"{NAME}_px.pkl"
REFRESH = "--refresh" in sys.argv
LEDGER = ROOT / "research" / "ev-ledger.jsonl"
SEED = 20261226
NPERM = 20000
NBOOT = 5000
CLUSTER_DAYS = 14          # 同 tools/ev_ledger.py
BUCKET_GAP = 7             # 敏感度：相鄰 forecast_date 相差 ≤ 7 日曆天併桶
SANITY = 0.08
MIN_HOLD_NOW = 21          # 「至今」主口徑的最短持有交易日數
TRADING_DAYS_365 = 252
HS_MAIN = [21, 63, 126, "now21"]
HLABEL = {21: "21", 63: "63", 126: "126", "now21": "至今≥21", "now": "至今全體"}
BKEY_MAIN = "bk_week"
BNAME = {"bk_week": "ISO 週", "bk_link": f"單鏈 ≤{BUCKET_GAP} 天", "bk_day": "同日"}


class Tee:
    def __init__(self, path):
        self.f = open(path, "w", encoding="utf-8")

    def write(self, s):
        sys.__stdout__.write(s)
        self.f.write(s)

    def flush(self):
        sys.__stdout__.flush()
        self.f.flush()


sys.stdout = Tee(OUT)


def P(*a):
    print(*a)


def H(t):
    P("\n" + "=" * 100 + f"\n{t}\n" + "=" * 100)


# ───────────────────────── 統計工具 ─────────────────────────
def rank(a):
    a = np.asarray(a, float)
    n = len(a)
    o = np.argsort(a, kind="mergesort")
    s = a[o]
    flag = np.r_[True, s[1:] != s[:-1]]
    st = np.flatnonzero(flag)
    en = np.r_[st[1:], n]
    avg = (st + en - 1) / 2 + 1
    r = np.empty(n)
    r[o] = np.repeat(avg, en - st)
    return r


def pearson(x, y):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    if len(x) < 3:
        return np.nan
    xc = x - x.mean()
    yc = y - y.mean()
    d = np.sqrt((xc ** 2).sum() * (yc ** 2).sum())
    if d == 0:
        return np.nan
    return float((xc * yc).sum() / d)


def spearman(x, y):
    return pearson(rank(x), rank(y))


def kendall_b(x, y):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    n = len(x)
    if n < 3:
        return np.nan
    dx = np.sign(x[:, None] - x[None, :])
    dy = np.sign(y[:, None] - y[None, :])
    iu = np.triu_indices(n, 1)
    s = (dx * dy)[iu].sum()
    n0 = n * (n - 1) / 2
    n1 = (dx[iu] == 0).sum()
    n2 = (dy[iu] == 0).sum()
    d = np.sqrt((n0 - n1) * (n0 - n2))
    return float(s / d) if d > 0 else np.nan


def fnum(v, nd=3, sign=True):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "  n/a"
    return f"{v:+.{nd}f}" if sign else f"{v:.{nd}f}"


def fp(v):
    return "n/a" if v is None or np.isnan(v) else f"{v:.4f}"


def perm_run(yr, groups, nperm, rng, stat_fns, chunk=2000):
    """yr：要被打亂的向量（通常是 y 的名次）；groups：整數組編號（只在組內打亂）。
    stat_fns：list of fn(Ychunk[chunk×n]) -> array[chunk]；回傳每個 fn 的 permuted 統計（長度 nperm）。"""
    n = len(yr)
    gids = np.unique(groups)
    members = [np.flatnonzero(groups == g) for g in gids]
    outs = [[] for _ in stat_fns]
    done = 0
    while done < nperm:
        c = min(chunk, nperm - done)
        Y = np.empty((c, n))
        for idx in members:
            k = len(idx)
            if k == 1:
                Y[:, idx] = yr[idx]
            else:
                order = np.argsort(rng.random((c, k)), axis=1)
                Y[:, idx] = yr[idx][order]
        for j, fn in enumerate(stat_fns):
            outs[j].append(fn(Y))
        done += c
    return [np.concatenate(o) for o in outs]


def p_one_two(obs, perm):
    """回傳 (p1, p2, 虛無中位數)。p1 = P(perm ≥ obs)；p2 以虛無分布中位數為中心。分子分母各 +1。"""
    if obs is None or np.isnan(obs):
        return np.nan, np.nan, np.nan
    perm = np.asarray(perm, float)
    perm = perm[~np.isnan(perm)]
    if len(perm) == 0:
        return np.nan, np.nan, np.nan
    eps = 1e-12
    med = float(np.median(perm))
    p1 = (1 + np.sum(perm >= obs - eps)) / (len(perm) + 1)
    p2 = (1 + np.sum(np.abs(perm - med) >= abs(obs - med) - eps)) / (len(perm) + 1)
    return float(p1), float(p2), med


def make_rho_fn(rx):
    rxc = rx - rx.mean()
    sx = np.sqrt((rxc ** 2).sum())

    def fn(Y):
        Yc = Y - Y.mean(axis=1, keepdims=True)
        sy = np.sqrt((Yc ** 2).sum(axis=1))
        with np.errstate(invalid="ignore", divide="ignore"):
            return (Yc @ rxc) / (sx * sy)
    return fn


def make_conc_fn(ev, groups):
    """同組內 ev 不同的成對：ev 較高者 y 也較高 = 1；y 相等 = 0.5。回傳 fn 與成對索引。"""
    I, J = [], []
    for g in np.unique(groups):
        idx = np.flatnonzero(groups == g)
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                i, j = idx[a], idx[b]
                if ev[i] != ev[j]:
                    I.append(i)
                    J.append(j)
    I = np.array(I, int)
    J = np.array(J, int)
    sev = np.sign(ev[J] - ev[I]) if len(I) else np.array([])

    def fn(Y):
        if len(I) == 0:
            return np.full(len(Y), np.nan)
        sg = np.sign(Y[:, J] - Y[:, I]) * sev
        return ((sg > 0).sum(axis=1) + 0.5 * (sg == 0).sum(axis=1)) / len(I)
    return fn, I, J, sev


def conc_obs(y, I, J, sev):
    if len(I) == 0:
        return np.nan
    sg = np.sign(y[J] - y[I]) * sev
    return float(((sg > 0).sum() + 0.5 * (sg == 0).sum()) / len(I))


def boot_stat(groups, B, rng, fn):
    """以組為單位重抽；fn(idx)->stat。回傳 (lo, hi, 失敗次數)。"""
    gids = np.unique(groups)
    members = [np.flatnonzero(groups == g) for g in gids]
    m = len(members)
    out = np.empty(B)
    for b in range(B):
        ch = rng.integers(0, m, m)
        idx = np.concatenate([members[c] for c in ch])
        out[b] = fn(idx)
    ok = ~np.isnan(out)
    if ok.sum() < 10:
        return np.nan, np.nan, int((~ok).sum())
    lo, hi = np.percentile(out[ok], [2.5, 97.5])
    return float(lo), float(hi), int((~ok).sum())


ND = NormalDist()
Z95 = ND.inv_cdf(0.95)


def min_detect_rho(n, alpha=0.05, power=0.80):
    if n <= 3:
        return np.nan
    z = ND.inv_cdf(1 - alpha) + ND.inv_cdf(power)
    return float(np.tanh(z / np.sqrt(n - 3)))


def power_one_tail(rho, n):
    if n <= 3 or rho is None or np.isnan(rho):
        return np.nan
    return float(1 - ND.cdf(Z95 - np.arctanh(rho) * np.sqrt(n - 3)))


def greedy_clusters(target_dates):
    """同 ev_ledger.independent_n：依 target_date 排序，與叢錨點相差 > 14 天就開新叢。回傳每筆叢編號（對應原順序）。"""
    d = pd.to_datetime(pd.Series(list(target_dates))).reset_index(drop=True)
    order = np.argsort(d.values, kind="mergesort")
    cid = np.zeros(len(d), int)
    anchor = None
    c = -1
    for i in order:
        if anchor is None or (d[i] - anchor).days > CLUSTER_DAYS:
            c += 1
            anchor = d[i]
        cid[i] = c
    return cid


def single_link_buckets(dates, gap=BUCKET_GAP):
    d = pd.to_datetime(pd.Series(list(dates))).reset_index(drop=True)
    order = np.argsort(d.values, kind="mergesort")
    bid = np.zeros(len(d), int)
    b = 0
    prev = None
    for i in order:
        if prev is not None and (d[i] - prev).days > gap:
            b += 1
        bid[i] = b
        prev = d[i]
    return bid


def iso_week_buckets(dates):
    iso = pd.to_datetime(pd.Series(list(dates))).dt.isocalendar()
    return (iso["year"].astype(int) * 100 + iso["week"].astype(int)).to_numpy()


def same_day_buckets(dates):
    return pd.factorize(pd.Series(list(dates)))[0]


# ───────────────────────── 讀 ledger、更正版去重 ─────────────────────────
raw_bytes = LEDGER.read_bytes()
entries_raw = [json.loads(l) for l in raw_bytes.decode().splitlines() if l.strip()]
P(f"{NAME}")
P(f"ledger: {LEDGER.relative_to(ROOT)}  rows={len(entries_raw)}  sha256={hashlib.sha256(raw_bytes).hexdigest()[:16]}")
P(f"seed={SEED}  NPERM={NPERM}  NBOOT={NBOOT}  叢={CLUSTER_DAYS} 天  分桶主口徑={BNAME[BKEY_MAIN]}  健全性門檻={SANITY:.0%}  至今主口徑持有≥{MIN_HOLD_NOW} 交易日")

RN = re.compile(r"-r(\d+)$")


def dedup_corrections(es):
    groups = {}
    for e in es:
        m = RN.search(e["id"])
        k = int(m.group(1)) if m else 0
        groups.setdefault((RN.sub("", e["id"]), e.get("forecast_date")), []).append((k, e["id"]))
    keep, dropped = set(), []
    for g in groups.values():
        g.sort()
        keep.add(g[-1][1])
        dropped += [(old, g[-1][1]) for _, old in g[:-1]]
    return [e for e in es if e["id"] in keep], dropped


entries, DEDUP_DROPPED = dedup_corrections(entries_raw)
P(f"更正版去重（id 去 -rN 後相同且 forecast_date 相同，只留 N 最大者）：去掉 {len(DEDUP_DROPPED)} 筆"
  + ("".join(f"\n  去掉 {a} → 保留 {b}" for a, b in DEDUP_DROPPED) if DEDUP_DROPPED else ""))

resolved_all = [e for e in entries if e["status"] == "resolved"]
pending_all = [e for e in entries if e["status"] == "pending"]
P(f"resolved={len(resolved_all)}  pending={len(pending_all)}")

A_STK = [e for e in resolved_all if e["ticker"] != "PORTFOLIO" and e.get("ev_pct") is not None
         and (e.get("resolution") or {}).get("realized_pct") is not None]
A_PORT = [e for e in resolved_all if e["ticker"] == "PORTFOLIO" and e.get("ev_pct") is not None
          and (e.get("resolution") or {}).get("realized_pct") is not None]
B_ALL = [e for e in pending_all if e["ticker"] != "PORTFOLIO" and e.get("horizon_days", 0) >= 180
         and e.get("spot") is not None and e.get("ev_pct") is not None]
P(f"A 個股 n={len(A_STK)}  A PORTFOLIO n={len(A_PORT)}  B 符合條件 pending n={len(B_ALL)}")

# ───────────────────────── 價格 ─────────────────────────
tickers_B = sorted({e["ticker"] for e in B_ALL})
tickers_A = sorted({e["ticker"] for e in A_STK})
want = sorted(set(tickers_B) | set(tickers_A) | {"SPY", "SMH"})
start = min(e["forecast_date"] for e in (A_STK + A_PORT + B_ALL))
start = (pd.Timestamp(start) - pd.Timedelta(days=10)).strftime("%Y-%m-%d")

import yfinance as yf


def _norm(df):
    df = df.sort_index()
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    return df


def download(tks, start, adjust):
    df = yf.download(tks, start=start, auto_adjust=adjust, progress=False, threads=True, group_by="column")
    if isinstance(df.columns, pd.MultiIndex):
        return _norm(df["Close"].copy())
    return _norm(df[["Close"]].rename(columns={"Close": tks[0]}))


def fill_missing(df, adjust):
    for t in [t for t in want if t not in df.columns or df[t].notna().sum() == 0]:
        try:
            one = yf.download(t, start=start, auto_adjust=adjust, progress=False)
            c = one["Close"]
            if isinstance(c, pd.DataFrame):
                c = c.iloc[:, 0]
            c.index = pd.to_datetime(c.index).tz_localize(None).normalize()
            if c.notna().sum() > 0:
                df[t] = c
        except Exception:
            pass
    return df


if PKL.exists() and not REFRESH:
    px = _norm(pd.read_pickle(PKL))
    P(f"還原價：讀快取 {PKL.name}（快取缺的代號在記憶體內補抓、不寫回）")
else:
    px = download(want, start, True)
    px.to_pickle(PKL)
    P(f"還原價：yfinance 下載 {len(want)} 檔 → {PKL.name}")
px = fill_missing(px, True)
try:
    raw = fill_missing(download(want, start, False), False)
    RAW_OK = True
    P("未還原收盤：yfinance 記憶體內下載（只用來比對登錄 spot，不落地）")
except Exception as ex:  # noqa: BLE001
    raw = px.copy()
    RAW_OK = False
    P(f"⚠️ 未還原收盤下載失敗（{ex}）；改用還原價比對 spot，配息股的比對會偏")
dead = [t for t in want if t not in px.columns or px[t].notna().sum() == 0]
P(f"價格抓取失敗／無資料的代號：{dead if dead else '無'}")
spy = px["SPY"].dropna()
smh = px["SMH"].dropna()
CAL = spy.index
LAST = CAL[-1]
LI = len(CAL) - 1
P(f"SPY 交易日曆：{CAL[0].date()} → {LAST.date()}（{len(CAL)} 日）；最後收盤日 = {LAST.date()}")


def colser(df, t):
    return df[t].reindex(CAL) if t in df.columns else pd.Series(np.nan, index=CAL)


ADJC = {t: colser(px, t) for t in want}
RAWC = {t: colser(raw, t) for t in want}


def first_on_or_after(ts):
    i = CAL.searchsorted(pd.Timestamp(ts), side="left")
    return int(i) if i < len(CAL) else None


def last_on_or_before(ts):
    i = CAL.searchsorted(pd.Timestamp(ts), side="right") - 1
    return int(i) if i >= 0 else None


def ser_ret(s, i0, i1):
    """s 為以 CAL 為索引的還原收盤序列。"""
    a, b = s.get(CAL[i0], np.nan), s.get(CAL[i1], np.nan)
    if np.isnan(a) or np.isnan(b) or a == 0:
        return np.nan
    return b / a - 1


def match_start(tk, spot, fdate):
    """spot 對「預測日前一個收盤」與「t0 收盤」（未還原），取差距小者。回傳 dict 或 None（t0 不存在）。"""
    i0 = first_on_or_after(fdate)
    if i0 is None:
        return None
    rw = RAWC.get(tk)
    devs = {}
    for i in (i0 - 1, i0):
        if i >= 0 and rw is not None and not np.isnan(rw.iloc[i]) and rw.iloc[i] != 0:
            devs[i] = spot / rw.iloc[i] - 1
    if not devs:
        return dict(i0=i0, base=None, dev=np.nan, dev_prev=np.nan, dev_t0=np.nan)
    best = min(devs, key=lambda i: abs(devs[i]))
    return dict(i0=i0, base=best, dev=float(devs[best]), dev_prev=float(devs.get(i0 - 1, np.nan)), dev_t0=float(devs.get(i0, np.nan)))


def tr_from_spot(tk, spot, base, i1):
    """還原價總報酬，從登錄 spot 起算：spot 乘起點日還原因子（還原/未還原）後當起點。"""
    a, w = ADJC[tk], RAWC[tk]
    va, vb, wb = a.iloc[i1], a.iloc[base], w.iloc[base]
    if any(np.isnan(v) for v in (va, vb, wb)) or vb == 0 or spot == 0:
        return np.nan
    return (va / vb) * (wb / spot) - 1


# ═════════════════════════════ A 段 ═════════════════════════════
H("A 段　已驗收樣本")
P("登錄口徑：realized_pct 取自 ledger（相對登錄 spot）；SPY／SMH 為「t0（≥ forecast_date 第一個交易日）收盤 → ≤ realized_date 最後一個收盤」。")
P("收盤對收盤口徑：個股與 SPY／SMH 都從起點日（前一收盤與 t0 收盤中與 spot 吻合者）收盤 → ≤ realized_date 最後一個收盤，還原價總報酬；ev_pct 不換算。")
P(f"登錄價不可驗 = spot 與前一收盤、t0 收盤（未還原）都差 > {SANITY:.0%}。")

QT = {}
for t in tickers_A:
    try:
        QT[t] = yf.Ticker(t).info.get("quoteType") or "?"
    except Exception:  # noqa: BLE001
        QT[t] = "?"
P("quoteType：" + "  ".join(f"{t}={QT[t]}" for t in tickers_A))


def a_row(e):
    r = e["resolution"]
    tk = e["ticker"]
    i0 = first_on_or_after(e["forecast_date"])
    i1 = last_on_or_before(r["realized_date"])
    spy_r = smh_r = np.nan
    if i0 is not None and i1 is not None and i1 >= i0:
        spy_r = ser_ret(spy, i0, i1) * 100
        smh_r = ser_ret(smh, i0, i1) * 100
    real = float(r["realized_pct"])
    m = match_start(tk, float(e["spot"]), e["forecast_date"])
    base = m["base"] if m else None
    verif = bool(m and base is not None and abs(m["dev"]) <= SANITY)
    real_cc = spy_cc = smh_cc = np.nan
    if base is not None and i1 is not None and i1 > base and tk in ADJC:
        real_cc = ser_ret(ADJC[tk], base, i1) * 100
        spy_cc = ser_ret(spy, base, i1) * 100
        smh_cc = ser_ret(smh, base, i1) * 100
    return dict(id=e["id"], ticker=tk, fdate=e["forecast_date"], tdate=e["target_date"], rdate=r["realized_date"],
                hz=e["horizon_days"], ev=float(e["ev_pct"]), real=real, spy=spy_r, smh=smh_r,
                ex_spy=real - spy_r, ex_smh=real - smh_r,
                real_cc=real_cc, ex_spy_cc=real_cc - spy_cc, ex_smh_cc=real_cc - smh_cc,
                dev_prev=m["dev_prev"] if m else np.nan, dev_t0=m["dev_t0"] if m else np.nan,
                start_day=("前一收盤" if (m and base == m["i0"] - 1) else "t0") if base is not None else "無",
                verif=verif, etf=(QT.get(tk) == "ETF"),
                model=e.get("model"), source=e.get("source"),
                pb=e.get("p_bull"), pm=e.get("p_base"), pr=e.get("p_bear"), bucket=(r or {}).get("bucket"))


A = sorted([a_row(e) for e in A_STK], key=lambda r: r["tdate"])
AP = [a_row(e) for e in A_PORT]

P("\n[A-0] 個股樣本逐筆（spot 偏差 = spot / 未還原收盤 − 1）")
P(f"{'ticker':7} {'forecast':10} {'realized':10} {'hz':>4} {'ev_pct':>7} {'real':>8} {'SPY':>7} {'ex_spy':>8} {'ex_smh':>8} | {'real_cc':>8} {'exspy_cc':>8} | {'偏差前收':>8} {'偏差t0':>8} 起點   可驗 ETF")
for r in A:
    P(f"{r['ticker']:7} {r['fdate']:10} {r['rdate']:10} {r['hz']:>4} {r['ev']:7.2f} {r['real']:8.2f} {r['spy']:7.2f} {r['ex_spy']:8.2f} {r['ex_smh']:8.2f} | "
      f"{r['real_cc']:8.2f} {r['ex_spy_cc']:8.2f} | {r['dev_prev'] * 100:+7.1f}% {r['dev_t0'] * 100:+7.1f}% {r['start_day']:5} {'是' if r['verif'] else '否':2} {'是' if r['etf'] else ''}")
unv = [r for r in A if not r["verif"]]
P("登錄價不可驗：" + (", ".join(f"{r['id']}（spot 對前收 {r['dev_prev'] * 100:+.1f}%、對 t0 {r['dev_t0'] * 100:+.1f}%）" for r in unv) if unv else "無"))
P("ETF：" + (", ".join(r["id"] for r in A if r["etf"]) or "無"))

try:
    sys.path.insert(0, str(ROOT / "tools"))
    import ev_ledger as _evl
    P(f"叢數交叉檢查（原樣）：本腳本貪婪叢數={len(set(greedy_clusters([r['tdate'] for r in A])))}；ev_ledger.independent_n={_evl.independent_n(A_STK)}")
except Exception as ex:  # noqa: BLE001
    P(f"（無法 import ev_ledger 交叉檢查：{ex}）")

A_VERS = [("原樣", A),
          ("去掉不可驗", [r for r in A if r["verif"]]),
          ("去不可驗且去ETF", [r for r in A if r["verif"] and not r["etf"]])]
for name, rows in A_VERS:
    cid = greedy_clusters([r["tdate"] for r in rows])
    for r, c in zip(rows, cid):
        r.setdefault("cl_by", {})[name] = int(c)
    sizes = pd.Series(cid).value_counts().sort_index()
    P(f"叢（{name}）：叢數={len(sizes)} 每叢大小={[int(v) for v in sizes.values]}；" +
      "；".join(f"叢{c}: " + ",".join(r["ticker"] for r in rows if r["cl_by"][name] == c) for c in sorted(set(cid))))

rng = np.random.default_rng(SEED)


def a_stats(rows, vname, ykey):
    ev = np.array([r["ev"] for r in rows])
    y = np.array([r[ykey] for r in rows])
    ok = ~np.isnan(y)
    ev, y = ev[ok], y[ok]
    cl = np.array([r["cl_by"][vname] for r in rows])[ok]
    rho, tau = spearman(ev, y), kendall_b(ev, y)
    fn = make_rho_fn(rank(ev))
    ry = rank(y)
    pg = perm_run(ry, np.zeros(len(y), int), NPERM, rng, [fn])[0]
    ps = perm_run(ry, cl, NPERM, rng, [fn])[0]
    g = p_one_two(rho, pg)
    s = p_one_two(rho, ps)
    lo, hi, bad = boot_stat(cl, NBOOT, rng, lambda idx: spearman(ev[idx], y[idx]))
    return dict(n=len(y), ncl=len(set(cl)), rho=rho, tau=tau, g=g, s=s, lo=lo, hi=hi, bad=bad)


def a_table(title, ykeys):
    P(f"\n{title}")
    P("（單尾 p1 = P(ρ_perm ≥ ρ_obs)；雙尾 p2 以虛無分布中位數為中心；分子分母各 +1；20000 次。叢重抽 5000 次。）")
    for yk in ykeys:
        P(f"  y = {yk}")
        P(f"    {'版本':14} {'n':>3} {'叢':>3} {'Spearman':>9} {'Kendall-b':>10} | {'全樣本 p1':>9} {'p2':>7} {'虛無中位':>8} | {'叢內 p1':>8} {'p2':>7} {'虛無中位':>8} | 叢重抽 95%（失敗）")
        for name, rows in A_VERS:
            d = a_stats(rows, name, yk)
            P(f"    {name:14} {d['n']:>3} {d['ncl']:>3} {fnum(d['rho']):>9} {fnum(d['tau']):>10} | {fp(d['g'][0]):>9} {fp(d['g'][1]):>7} {fnum(d['g'][2]):>8} | "
              f"{fp(d['s'][0]):>8} {fp(d['s'][1]):>7} {fnum(d['s'][2]):>8} | [{fnum(d['lo'])}, {fnum(d['hi'])}]（{d['bad']}）")


a_table("[A-1] 主表：登錄口徑（realized_pct 相對登錄 spot；基準自 t0）", ["real", "ex_spy", "ex_smh"])
a_table("[A-1b] 收盤對收盤口徑（起點日收盤 → realized_date 收盤；個股與基準同窗、還原價）", ["real_cc", "ex_spy_cc", "ex_smh_cc"])

P("\n[A-1c] 逐一去掉一筆：ρ(ev, excess_spy) 的最小與最大值")
for yk, lab in (("ex_spy", "登錄口徑"), ("ex_spy_cc", "收盤對收盤")):
    for name, rows in A_VERS:
        ev = np.array([r["ev"] for r in rows])
        y = np.array([r[yk] for r in rows])
        vals = []
        for i in range(len(rows)):
            m = np.arange(len(rows)) != i
            vals.append((spearman(ev[m], y[m]), rows[i]["ticker"]))
        vals = [v for v in vals if not np.isnan(v[0])]
        lo_, hi_ = min(vals), max(vals)
        P(f"  {lab:6} {name:14} n={len(rows):>2}  全體 ρ={fnum(spearman(ev, y))}  最小 {fnum(lo_[0])}（去 {lo_[1]}）  最大 {fnum(hi_[0])}（去 {hi_[1]}）")

P("\n[A-2] 叢內成對一致率（分層置換 p；p2 以虛無中位數為中心）")
for name, rows in A_VERS:
    ev = np.array([r["ev"] for r in rows])
    cl = np.array([r["cl_by"][name] for r in rows])
    cfn, I, J, sev = make_conc_fn(ev, cl)
    parts = []
    for yk in ("ex_spy", "real", "ex_smh"):
        y = np.array([r[yk] for r in rows])
        o = conc_obs(y, I, J, sev)
        pp = perm_run(rank(y), cl, NPERM, rng, [cfn])[0]
        q1, q2, med = p_one_two(o, pp)
        parts.append(f"{yk}: {fnum(o, 4, False)}（p1={fp(q1)} p2={fp(q2)} 虛無中位={fnum(med, 3, False)}）")
    P(f"  {name:14} 成對數={len(I)}  " + "  ".join(parts))

P("\n[A-3] 誤差拆解（pp²；交叉驗證 = 留一：每次用其餘各筆估參數、預測被留下的那筆）")


def decomp(y, ev, spy_pred):
    n = len(y)
    err = y - ev
    raw_ = float(np.mean(err ** 2))
    bias = float(np.mean(err))
    deb_in = float(np.mean((err - bias) ** 2))
    X = np.c_[np.ones(n), ev]
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    lin_in = float(np.mean((y - X @ beta) ** 2))
    const_in = float(np.var(y))
    cv_deb, cv_lin, cv_const = [], [], []
    for i in range(n):
        m = np.arange(n) != i
        cv_deb.append((err[i] - err[m].mean()) ** 2)
        b_, *_ = np.linalg.lstsq(X[m], y[m], rcond=None)
        cv_lin.append((y[i] - X[i] @ b_) ** 2)
        cv_const.append((y[i] - y[m].mean()) ** 2)
    return dict(raw=raw_, bias=bias, deb_in=deb_in, lin_in=lin_in, a=float(beta[0]), b=float(beta[1]), const_in=const_in,
                cv_deb=float(np.mean(cv_deb)), cv_lin=float(np.mean(cv_lin)), cv_const=float(np.mean(cv_const)),
                spy=float(np.mean((y - spy_pred) ** 2)))


for name, rows in A_VERS:
    evv = np.array([r["ev"] for r in rows])
    P(f"  ── {name}（n={len(rows)}）")
    for yk, predk, note in (("real", "spy", "MSE_spy = mean((realized − SPY 同窗報酬)²)"),
                            ("ex_spy", None, "MSE_spy = mean(excess²)（預測超額 = 0）")):
        y = np.array([r[yk] for r in rows])
        pred = np.array([r[predk] for r in rows]) if predk else np.zeros(len(rows))
        d = decomp(y, evv, pred)
        P(f"    y={yk}（{note}）  平均誤差(y−ev)={d['bias']:+.2f}pp")
        P(f"      MSE_raw={d['raw']:.2f}  交叉驗證：扣偏差={d['cv_deb']:.2f}  線性再校準={d['cv_lin']:.2f}  只猜平均={d['cv_const']:.2f}  MSE_spy={d['spy']:.2f}")
        P(f"      補回比例（交叉驗證）：扣偏差 1 − cv/raw = {1 - d['cv_deb'] / d['raw']:.4f}；線性再校準 1 − cv/raw = {1 - d['cv_lin'] / d['raw']:.4f}；"
          f"扣偏差 vs 只猜平均：{'扣偏差較小' if d['cv_deb'] < d['cv_const'] else '只猜平均較小'}（{d['cv_deb']:.2f} vs {d['cv_const']:.2f}）")
        P(f"      附註（樣本內）：扣偏差={d['deb_in']:.2f}  線性={d['lin_in']:.2f}（a={d['a']:+.2f}, b={d['b']:+.3f}）  只猜平均(var)={d['const_in']:.2f}")

P("\n[A-4] 依 horizon 帶與 model 分組（原樣；n ≥ 6 才列 ρ；ρ 對 realized／excess_spy）")
evA = np.array([r["ev"] for r in A])
ysA = {k: np.array([r[k] for r in A]) for k in ("real", "ex_spy")}


def hband(h):
    return "≤14" if h <= 14 else ("15–60" if h <= 60 else "≥61")


def group_report(keyfn, label):
    grp = {}
    for i, r in enumerate(A):
        grp.setdefault(keyfn(r), []).append(i)
    P(f"依 {label}：")
    for g, idx in sorted(grp.items(), key=lambda kv: str(kv[0])):
        idx = np.array(idx)
        if len(idx) >= 6:
            P(f"  {str(g):50} n={len(idx):>3}  ρ(ev,realized)={fnum(spearman(evA[idx], ysA['real'][idx]))}  ρ(ev,excess_spy)={fnum(spearman(evA[idx], ysA['ex_spy'][idx]))}")
        else:
            P(f"  {str(g):50} n={len(idx):>3}  （n < 6，不列）")


group_report(lambda r: hband(r["hz"]), "horizon 帶")
group_report(lambda r: r["model"], "model（ledger 字串原樣）")

P("\n[A-5] 有機率與 bucket 的樣本（含 PORTFOLIO；樣本太小，只列描述）")
pb_rows = [r for r in (A + AP) if r["bucket"] in ("bull", "base", "bear") and r["pb"] is not None and r["pm"] is not None and r["pr"] is not None]
P(f"筆數={len(pb_rows)}（落點分布：{ {k: int(v) for k, v in pd.Series([r['bucket'] for r in pb_rows]).value_counts().items()} }）")
for cat, key in (("bull", "pb"), ("base", "pm"), ("bear", "pr")):
    ins = [r[key] for r in pb_rows if r["bucket"] == cat]
    outs = [r[key] for r in pb_rows if r["bucket"] != cat]
    P(f"  {cat}：落在該類 n={len(ins)} 事前 p_{cat} 平均={np.mean(ins) if ins else float('nan'):.2f}% ｜ 沒落在該類 n={len(outs)} 平均={np.mean(outs) if outs else float('nan'):.2f}%")
P("  （n 極小；單筆機率登錄值有 PORTFOLIO 與個股混合，僅供描述）")

P("\n[A-6] PORTFOLIO 帳戶級條目（另列，不併入主分析）")
P(f"{'forecast':10} {'realized':10} {'hz':>4} {'ev_pct':>8} {'realized':>9} {'SPY':>8} {'ex_spy':>8}")
for r in sorted(AP, key=lambda r: r["tdate"]):
    P(f"{r['fdate']:10} {r['rdate']:10} {r['hz']:>4} {r['ev']:8.2f} {r['real']:9.2f} {r['spy']:8.2f} {r['ex_spy']:8.2f}")
evP = np.array([r["ev"] for r in AP])
P(f"n={len(AP)}  ρ(ev,realized)={fnum(spearman(evP, [r['real'] for r in AP]))}  τb={fnum(kendall_b(evP, np.array([r['real'] for r in AP])))}  "
  f"ρ(ev,excess_spy)={fnum(spearman(evP, [r['ex_spy'] for r in AP]))}  τb={fnum(kendall_b(evP, np.array([r['ex_spy'] for r in AP])))}")
P("（帳戶級條目的 realized 取自 equity-marks，且 ev_pct 範圍很窄；未做置換檢定。）")

# ═════════════════════════════ B 段 ═════════════════════════════
H("B 段　未到期 365 天預測的期中按市價評價（描述，不是驗收）")
P("限制：預測期是 365 天；這裡只看起點日後 21／63／126 個交易日與「至今」。各 h 可用樣本隨 h 增加而縮小到較早期的預測，且彼此重疊（h=63 的條目都在 h=21 裡）。")
P("個股報酬 = 還原價總報酬，自登錄 spot 起算（spot × 起點日還原因子）；SPY／SMH 自同一個起點日收盤起算，同口徑。")
P(f"起點日 = 預測日前一收盤與 t0 收盤中與 spot（未還原）吻合者；兩者都差 > {SANITY:.0%} 才排除。「至今」主口徑只留持有 ≥ {MIN_HOLD_NOW} 個交易日。")

try:
    import bench_hurdle as _bh
    bench_for = _bh.bench_for
    P("基準對映：import tools/bench_hurdle.bench_for 成功（SEMI_AI → SMH；position_guard.SECTOR_ETF 的 IGV／SMH；其餘 VOO；QQQ 在該對映中不會被指派）")
    BENCH_OK = True
except Exception as ex:  # noqa: BLE001
    BENCH_OK = False
    P(f"（bench_hurdle import 失敗：{ex}；R35 門檻改用 ev_pct ≥ 20）")
cfg = json.loads((ROOT / "research" / "benchmark-hurdles.json").read_text())
HURDLE = cfg["hurdle_12m_pct"]
MARGIN = cfg["margin_pp"]
P(f"benchmark-hurdles.json：hurdle_12m_pct={HURDLE}  margin_pp={MARGIN}  → 過門檻 ev_pct ≥ hurdle + margin")

YKEYS = ("ret", "ex_spy", "ex_smh")
rows_all = []
excl = []
for e in B_ALL:
    tk = e["ticker"]
    if tk in dead:
        excl.append((e["id"], tk, e["forecast_date"], "價格下載失敗／無資料"))
        continue
    m = match_start(tk, float(e["spot"]), e["forecast_date"])
    if m is None:
        excl.append((e["id"], tk, e["forecast_date"], "forecast_date 晚於最後收盤日"))
        continue
    if m["base"] is None:
        excl.append((e["id"], tk, e["forecast_date"], "起點附近收盤缺值"))
        continue
    base = m["base"]
    r = dict(id=e["id"], ticker=tk, fdate=e["forecast_date"], ev=float(e["ev_pct"]), spot=float(e["spot"]),
             dev=m["dev"], dev_prev=m["dev_prev"], dev_t0=m["dev_t0"], base=base, shifted=(base == m["i0"] - 1),
             source=e.get("source"), model=e.get("model"), hold=LI - base, **{k: {} for k in YKEYS})
    r["fvb_up"] = (e["fv_base"] / e["spot"] - 1) * 100 if e.get("fv_base") is not None else np.nan
    r["pdiff"] = (e["p_bull"] - e["p_bear"]) if (e.get("p_bull") is not None and e.get("p_bear") is not None) else np.nan
    for h in (21, 63, 126, "now"):
        i1 = LI if h == "now" else base + h
        if i1 > LI or i1 - base < 1:
            vals = (np.nan, np.nan, np.nan)
        else:
            ret = tr_from_spot(tk, r["spot"], base, i1) * 100
            vals = (ret, ret - ser_ret(spy, base, i1) * 100, ret - ser_ret(smh, base, i1) * 100)
        for k, v in zip(YKEYS, vals):
            r[k][h] = v
    for k in YKEYS:
        r[k]["now21"] = r[k]["now"] if r["hold"] >= MIN_HOLD_NOW else np.nan
    r["bench"] = bench_for(tk) if BENCH_OK else None
    r["need"] = (HURDLE.get(r["bench"], HURDLE["VOO"]) + MARGIN) if BENCH_OK else 20.0
    rows_all.append(r)

bad = [r for r in rows_all if abs(r["dev"]) > SANITY]
main_rows = [r for r in rows_all if abs(r["dev"]) <= SANITY]
P(f"\n[B-0] 條目帳：符合條件 {len(B_ALL)} → 可評價 {len(rows_all)}；健全性（spot 與前收、t0 收盤都差 > {SANITY:.0%}）排除 {len(bad)}；主分析 n={len(main_rows)}")
P("下載失敗／其他排除：" + (str(excl) if excl else "無"))
P(f"起點日：對到預測日前一收盤 {sum(r['shifted'] for r in rows_all)} 筆、對到 t0 收盤 {sum(not r['shifted'] for r in rows_all)} 筆；"
  f"主分析 |spot 偏差| 中位數 {np.median([abs(r['dev']) for r in main_rows]) * 100:.2f}%、最大 {max(abs(r['dev']) for r in main_rows) * 100:.2f}%")
P("健全性檢查排除清單：")
for r in sorted(bad, key=lambda r: -abs(r["dev"])):
    P(f"  {r['id']:42} fdate={r['fdate']} spot={r['spot']:.2f} 對前收={r['dev_prev'] * 100:+.1f}% 對t0={r['dev_t0'] * 100:+.1f}%")
if not bad:
    P("  無")
P("spot 偏差 > 2% 但未排除的條目（供檢查）：" + ("；".join(f"{r['id']} {r['dev'] * 100:+.1f}%（{'前收' if r['shifted'] else 't0'}）" for r in main_rows if abs(r["dev"]) > 0.02) or "無"))
hn = np.array([r["hold"] for r in main_rows if r["hold"] >= 1])
P(f"『至今』持有交易日數（主分析、持有 ≥ 1 日，= 至今全體的樣本）：n={len(hn)} min={hn.min()} p25={np.percentile(hn, 25):.0f} median={np.median(hn):.0f} p75={np.percentile(hn, 75):.0f} max={hn.max()}；"
      f"持有 0 日（起點日 = 最後收盤日）{sum(1 for r in main_rows if r['hold'] < 1)} 筆不列入")
for h in (21, 63, 126, "now21", "now"):
    P(f"  h={HLABEL[h]}：可用 n={sum(1 for r in main_rows if not np.isnan(r['ex_spy'][h]))}")
P(f"R35 門檻對映（主分析）：{ {k: int(v) for k, v in pd.Series([r['bench'] for r in main_rows]).value_counts().items()} }；required ev = {sorted(set(r['need'] for r in main_rows))}")


def assign_buckets(rows):
    if not rows:
        return
    fd = [r["fdate"] for r in rows]
    for key, arr in (("bk_week", iso_week_buckets(fd)), ("bk_link", single_link_buckets(fd)), ("bk_day", same_day_buckets(fd))):
        for r, x in zip(rows, arr):
            r[key] = int(x)


assign_buckets(main_rows)
P(f"\n[B-0b] 分桶（主分析 n={len(main_rows)}）")
for key in ("bk_week", "bk_link", "bk_day"):
    bs = pd.Series([r[key] for r in main_rows]).value_counts().sort_index()
    P(f"  {BNAME[key]}：桶數={len(bs)}；≥2 筆的桶={int((bs >= 2).sum())}；每桶大小（依時間順序）={[int(v) for v in bs.values]}")
P(f"主分析檔數={len(set(r['ticker'] for r in main_rows))}；同檔多筆預測的檔：" +
  str({t: int(n) for t, n in pd.Series([r['ticker'] for r in main_rows]).value_counts().items() if n > 1}))


def avail(rows, h, ykey):
    return [r for r in rows if not np.isnan(r[ykey][h])]


def pct_within_bucket(ev, bk):
    """桶內百分位（中位名次）；單筆桶回傳 nan。"""
    out = np.full(len(ev), np.nan)
    for b in np.unique(bk):
        idx = np.flatnonzero(bk == b)
        if len(idx) < 2:
            continue
        rk = rank(ev[idx])
        out[idx] = (rk - 0.5) / len(idx)
    return out


def analyze(rows, h, ykey, bkey=BKEY_MAIN, full=True):
    rs = avail(rows, h, ykey)
    n = len(rs)
    if n < 5:
        P(f"  h={HLABEL[h]}：n={n} 太少，略")
        return None
    ev = np.array([r["ev"] for r in rs])
    y = np.array([r[ykey][h] for r in rs])
    bk = np.array([r[bkey] for r in rs])
    nb = len(set(bk))
    nb2 = int((pd.Series(bk).value_counts() >= 2).sum())
    rho = spearman(ev, y)
    tau = kendall_b(ev, y)
    rng_l = np.random.default_rng(SEED)
    cfn, I, J, sev = make_conc_fn(ev, bk)
    rfn = make_rho_fn(rank(ev))
    ps = perm_run(rank(y), bk, NPERM, rng_l, [rfn, cfn])
    p1, p2, med = p_one_two(rho, ps[0])
    conc = conc_obs(y, I, J, sev)
    cp1, cp2, cmed = p_one_two(conc, ps[1])
    lo, hi, badn = boot_stat(bk, NBOOT, rng_l, lambda idx: spearman(ev[idx], y[idx]))
    P(f"  h={HLABEL[h]:>7} n={n:>3} 桶={nb:>2}（≥2 筆 {nb2}）ρ={fnum(rho)} τb={fnum(tau)} 分層置換 p1={fp(p1)} p2={fp(p2)} 虛無中位={fnum(med)} "
      f"桶重抽95%[{fnum(lo)}, {fnum(hi)}]（失敗{badn}）")
    P(f"          桶內成對一致率={fnum(conc, 4, False)}（{len(I)} 對；p1={fp(cp1)} p2={fp(cp2)} 虛無中位={fnum(cmed, 4, False)}）")
    if full:
        pc = pct_within_bucket(ev, bk)
        ok = ~np.isnan(pc)
        P(f"      桶內百分位三分位（排除單筆桶 {int((~ok).sum())} 筆；餘 n={int(ok.sum())}）：")
        P(f"      {'三分位':8} {'n':>4} {'y 平均':>9} {'y 中位數':>9} {'y>0 比例':>9} {'ev_pct 平均':>12}")
        for name, lo_, hi_ in (("低 1/3", 0, 1 / 3), ("中 1/3", 1 / 3, 2 / 3), ("高 1/3", 2 / 3, 1.01)):
            mm = ok & (pc >= lo_) & (pc < hi_)
            if mm.sum() == 0:
                P(f"      {name:8} {0:>4}")
                continue
            P(f"      {name:8} {int(mm.sum()):>4} {y[mm].mean():9.2f} {np.median(y[mm]):9.2f} {np.mean(y[mm] > 0):9.3f} {ev[mm].mean():12.2f}")
    return dict(n=n, nb=nb, rho=rho)


YNAME = {"ex_spy": "excess vs SPY（主口徑）", "ex_smh": "excess vs SMH", "ret": "原始 ret（不扣基準）"}
H(f"B-1　合併排序統計（主分析；分桶 = {BNAME[BKEY_MAIN]}；同檔多筆全留；至今只留持有 ≥ {MIN_HOLD_NOW} 日）")
res_main = {}
for yk in ("ex_spy", "ret", "ex_smh"):
    P(f"\n── y = {YNAME[yk]} ──（單位 pp；三分位表的 y 與其一致）")
    for h in HS_MAIN:
        res_main[(yk, h)] = analyze(main_rows, h, yk, full=True)

H("B-1s　敏感度（y = excess vs SPY；簡表）")
P(f"\n── 至今全體（持有 ≥ 1 日），分桶 = {BNAME[BKEY_MAIN]}（輸入 n={len(main_rows)}）──")
res_main[("ex_spy", "now")] = analyze(main_rows, "now", "ex_spy", full=True)
for key in ("bk_link", "bk_day"):
    P(f"\n── 分桶 = {BNAME[key]}（輸入 n={len(main_rows)}）──")
    for h in HS_MAIN + ["now"]:
        analyze(main_rows, h, "ex_spy", bkey=key, full=False)
variants = {}
all_rows_b = [dict(r) for r in rows_all]
assign_buckets(all_rows_b)
variants[f"不排除 {SANITY:.0%} 檢查"] = all_rows_b
byt = {}
for r in main_rows:
    byt.setdefault(r["ticker"], []).append(r)
early = [dict(min(v, key=lambda r: r["fdate"])) for v in byt.values()]
late = [dict(max(v, key=lambda r: r["fdate"])) for v in byt.values()]
assign_buckets(early)
assign_buckets(late)
variants["每檔只留最早一筆（桶重算）"] = early
variants["每檔只留最新一筆（桶重算）"] = late
for name, rows in variants.items():
    P(f"\n── {name}，分桶 = {BNAME[BKEY_MAIN]}（輸入 n={len(rows)}）──")
    for h in HS_MAIN + ["now"]:
        analyze(rows, h, "ex_spy", full=False)

# ─────────── 門檻切分 ───────────
H(f"B-2　門檻切分（主分析；y = excess vs SPY 與 原始 ret；桶重抽用 {BNAME[BKEY_MAIN]}）")


def split_table(rows, passfn, label, hs=(63, "now21")):
    P(f"\n── {label} ──")
    for yk in ("ex_spy", "ret"):
        for h in hs:
            rs = avail(rows, h, yk)
            if not rs:
                P(f"  y={yk} h={HLABEL[h]}：無樣本")
                continue
            m = np.array([passfn(r) for r in rs])
            y = np.array([r[yk][h] for r in rs])
            bk = np.array([r[BKEY_MAIN] for r in rs])

            def stat(mask):
                return (int(mask.sum()), float(y[mask].mean()) if mask.any() else np.nan, float(np.median(y[mask])) if mask.any() else np.nan)

            a, b = stat(m), stat(~m)
            diff = a[1] - b[1] if a[0] and b[0] else np.nan
            mdiff = a[2] - b[2] if a[0] and b[0] else np.nan
            rng_l = np.random.default_rng(SEED)

            def fn(idx, y=y, m=m):
                mm = m[idx]
                if mm.all() or (~mm).all():
                    return np.nan
                return y[idx][mm].mean() - y[idx][~mm].mean()
            lo, hi, badn = boot_stat(bk, NBOOT, rng_l, fn)
            P(f"  y={yk:6} h={HLABEL[h]:>7} | 過 n={a[0]:>3} 平均={a[1]:8.2f} 中位={a[2]:8.2f} | 不過 n={b[0]:>3} 平均={b[1]:8.2f} 中位={b[2]:8.2f} | "
              f"平均差={fnum(diff, 2)} 中位差={fnum(mdiff, 2)} 桶重抽95%[{fnum(lo, 2)}, {fnum(hi, 2)}]（失敗{badn}）")


split_table(main_rows, lambda r: r["ev"] >= r["need"], "R35 門檻：ev_pct ≥ 該檔基準 hurdle + 10pp" + ("" if BENCH_OK else "（對映失敗，改 ev_pct ≥ 20）"))
for cut in (0, 10, 20, 30):
    split_table(main_rows, lambda r, cut=cut: r["ev"] >= cut, f"固定切點 ev_pct ≥ {cut}")

# ─────────── source / model ───────────
H("B-3　依 source 與 model 分組（n ≥ 10 才列；y = excess vs SPY；ρ 為該組內 Spearman，n 為該 h 可用數）")
for gk in ("source", "model"):
    grp = {}
    for r in main_rows:
        grp.setdefault(r[gk], []).append(r)
    P(f"\n依 {gk}（ledger 字串原樣）：")
    for g, rs in sorted(grp.items(), key=lambda kv: -len(kv[1])):
        if len(rs) < 10:
            P(f"  {str(g):55} 總 n={len(rs):>3}（< 10，不列）")
            continue
        parts = []
        for h in (63, "now21"):
            ra = avail(rs, h, "ex_spy")
            if len(ra) >= 10:
                parts.append(f"h={HLABEL[h]}: n={len(ra)} ρ={fnum(spearman([r['ev'] for r in ra], [r['ex_spy'][h] for r in ra]))}")
            else:
                parts.append(f"h={HLABEL[h]}: n={len(ra)}（<10）")
        P(f"  {str(g):55} 總 n={len(rs):>3}  " + "  |  ".join(parts))

# ─────────── EV 組成 ───────────
H("B-4　EV 的組成（y = excess vs SPY；主分析；只報數字）")
for name, key in (("ρ(p_bull − p_bear, excess)", "pdiff"), ("ρ(fv_base/spot − 1, excess)", "fvb_up")):
    for h in (63, "now21"):
        ra = [r for r in avail(main_rows, h, "ex_spy") if not np.isnan(r[key])]
        x = np.array([r[key] for r in ra])
        y = np.array([r["ex_spy"][h] for r in ra])
        P(f"  {name:32} h={HLABEL[h]:>7} n={len(ra):>3} ρ={fnum(spearman(x, y))}  τb={fnum(kendall_b(x, y))}")
P("  參照 ρ(ev_pct, excess)：" + "；".join(f"h={HLABEL[h]}: {fnum(res_main[('ex_spy', h)]['rho']) if res_main.get(('ex_spy', h)) else 'n/a'}" for h in HS_MAIN + ["now"]))

# ═════════════════════════════ C 段 ═════════════════════════════
H("C 段　檢定力（Fisher z 近似；單尾 α=5%、檢定力 80%：能偵測的最小 ρ）")
P(f"min ρ = tanh((z_0.95 + z_0.80) / √(n − 3))；n ≤ 3 無定義。n 分別用樣本數與桶／叢數代入（B 段桶 = {BNAME[BKEY_MAIN]}）。")
P(f"{'樣本':28} {'n(樣本)':>8} {'min ρ':>8} | {'n(桶/叢)':>9} {'min ρ':>8}")
for name, rows in A_VERS:
    ncl = len(set(r["cl_by"][name] for r in rows))
    P(f"{'A ' + name:28} {len(rows):>8} {fnum(min_detect_rho(len(rows))):>8} | {ncl:>9} {fnum(min_detect_rho(ncl)):>8}")
for h in HS_MAIN + ["now"]:
    rs = avail(main_rows, h, "ex_spy")
    nb = len(set(r[BKEY_MAIN] for r in rs))
    P(f"{'B 主分析 h=' + HLABEL[h]:28} {len(rs):>8} {fnum(min_detect_rho(len(rs))):>8} | {nb:>9} {fnum(min_detect_rho(nb)):>8}")
P("對照格（n → min ρ）：" + "  ".join(f"{n}:{min_detect_rho(n):.3f}" for n in (5, 8, 10, 13, 20, 30, 50, 80, 110)))

# ═════════════════════════════ D 段 ═════════════════════════════
H("D 段　這個設計測不測得出來（假設 EV 完全準）")
P(f"訊號標準差 = sd(ev) × h/{TRADING_DAYS_365}（365 日曆天 ≈ {TRADING_DAYS_365} 交易日、線性累積）；期望 ρ ≈ 訊號標準差 / sd(excess_h)；sd 用該 h 可用樣本實測（ddof=1）。")
P("檢定力 = 1 − Φ(z_0.95 − atanh(期望 ρ)·√(n − 3))（Fisher z，單尾 5%，以樣本數 n 計，未計桶內相關，偏樂觀）。")
P(f"{'h':>6} {'n':>4} {'sd(ev)':>8} {'訊號sd':>8} {'sd(excess)':>10} {'期望 ρ':>8} {'檢定力':>8} {'80%需 n':>8}")
for h in (21, 63, 126):
    rs = avail(main_rows, h, "ex_spy")
    if len(rs) < 3:
        P(f"{h:>6} {len(rs):>4}  樣本不足")
        continue
    ev = np.array([r["ev"] for r in rs])
    y = np.array([r["ex_spy"][h] for r in rs])
    sdev, sdy = float(np.std(ev, ddof=1)), float(np.std(y, ddof=1))
    sig = sdev * h / TRADING_DAYS_365
    rho_e = sig / sdy if sdy > 0 else np.nan
    need = int(np.ceil(((Z95 + ND.inv_cdf(0.80)) / np.arctanh(rho_e)) ** 2 + 3)) if rho_e and rho_e > 0 else None
    P(f"{h:>6} {len(rs):>4} {sdev:8.2f} {sig:8.2f} {sdy:10.2f} {rho_e:8.3f} {power_one_tail(rho_e, len(rs)):8.3f} {need if need else 'n/a':>8}")

pend365 = [e for e in entries if e["status"] == "pending" and e.get("horizon_days") == 365]
pend365_raw = [e for e in entries_raw if e["status"] == "pending" and e.get("horizon_days") == 365]
tds = sorted(pd.Timestamp(e["target_date"]) for e in pend365)
P(f"\n到期時程：pending 365 天預測 {len(pend365)} 筆（去重前 {len(pend365_raw)} 筆）；最早到期 {tds[0].date() if tds else 'n/a'}（"
  + (", ".join(sorted({e['id'] for e in pend365 if pd.Timestamp(e['target_date']) == tds[0]})) if tds else "") + "）；最晚 "
  + (str(tds[-1].date()) if tds else "n/a"))
P("  累計到期筆數：" + "  ".join(f"≤{q}：{sum(1 for d in tds if d <= pd.Timestamp(q))}" for q in ("2027-03-31", "2027-06-30", "2027-09-30", "2027-12-31")))

P(f"\n完成。耗時 {time.time() - T_START:.1f} 秒。輸出檔：{OUT.relative_to(ROOT)}")
