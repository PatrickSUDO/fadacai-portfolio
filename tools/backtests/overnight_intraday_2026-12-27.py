#!/usr/bin/env python3
"""overnight_intraday_2026-12-27.py — 隔夜（收盤到隔天開盤）與盤中（開盤到收盤）報酬拆解，
以及「本來就要做的買賣，改在一天裡哪個時點成交」會差多少。
（2026-12-27 用戶；起因：Bespoke 統計 2026 年到 12/21 SPY 收盤買隔天開盤賣 +14.2%、開盤買收盤賣 −6.1%、
買進持有 +7.3%（到 12/24：+14.09%／−4.86%／+8.55%），另有人說 NVDA 今年隔夜 +36%、盤中 −44%；問「這能不能利用」。）

帳戶限制：不開槓桿、只做多、不做空、資本利得免稅、零佣金；新倉最短持有 30 天。所以「每天收盤買隔天開盤賣」
本身不可用（仍量它扣成本後的樣子當參考）；可能有用的是本來就要做的買賣改變成交時點（D 段）。

問題：
A 說法與歷史：SPY／NVDA 2026 年的隔夜、盤中、買進持有是否對得上；SPY／QQQ／SMH／IGV／IWM 全歷史逐年與分時段；
  集中度（最大 10 個隔夜日占比、去掉最大／最小 1%）、星期效應、前一日大漲大跌後的條件。
B 個股：宇宙（trend_switch 腳本的 HOLD+CAND+EXTRA ＋ roster.json 各桶）每檔分期；橫斷面彙總；
  2020–2022 對 2023–2026 的隔夜減盤中是否為個股固定特性。
C 單獨當策略（參考）：SPY／QQQ／SMH 只抱隔夜、只抱盤中，每邊成本 0／0.25／0.5／1／2 bp。
D 成交時點：D-1 一般情況（開盤 vs 收盤 vs 隔天開盤）；D-2 有條件（前日 ≤ −3% 後賣、≥ +3% 後買、回檔限價單成交日）；
  D-3 帳戶實際成交對照（讀 research/trade-ledger.jsonl，數字只寫輸出檔）。
E 效果在變弱還是變強：滾動 252 日日均隔夜與盤中，每年年底。

做法：
- yfinance 日線，auto_adjust=False，Open／High／Low／Close／Adj Close；adjO = Open × AdjClose/Close，adjC = AdjClose
  （High／Low 同比例）。on_t = adjO_t / adjC_{t−1} − 1（除息落在隔夜）、id_t = adjC_t / adjO_t − 1，
  (1+on)(1+id) = 收盤對收盤，印出最大誤差。每檔單獨下載，只在自己有資料的交易日上算，不用 pct_change；
  缺 Open 或 Open ≤ 0 的日子剔除（on／id 設空，上一日收盤仍保留給下一日用）並報筆數。
- 壞 Open：每檔報 Open == 前收（未還原）與 Open == 當日收盤的日數比例，分年；比例 > 5% 的年份在分期統計標 [!]。
- 累計用連乘、年化 252、t 值 Newey–West（lag 5，Bartlett）自己實作；沒有 scipy，亂數固定 seed。
- 時段：P1 = 上市～2009-12-31、P2 = 2010–2019、P3 = 2020-01-01～資料末（2026-12-24）、另 2023／2024／2025／2026 各年。
- 區塊重抽：以日為單位，區塊 21 日（移動區塊）、2,000 次；帳戶成交以「成交月份」為叢重抽 2,000 次。
- 宇宙名單是今天看得到的名單，有倖存者偏差。
- D-1：「D+1 開盤 vs D 開盤」的平均就是一天的漂移；表下並列同期宇宙等權與 SPY 的日均收盤對收盤。
- D-2(a)：另列扣掉同日宇宙等權「開盤對開盤」報酬的版本（去掉市場與漂移）。
- D-2(c)：前一晚掛著的限價買單，開盤跳空跌破限價時以開盤價成交，所以成交價 = min(開盤, 限價)；
  另列去掉「沒跳空且日內低點離限價不到 0.25%」的事件（排隊未必成交、又是結果最好的一群）。
- D-3 分割口徑：帳本 split_adj_price 有些列沒跟上分割；成交價落在 [Low×0.98, High×1.02] 之外的列，
  以 yfinance Ticker.splits（成交日之後的分割倍數連乘）把原始成交價換成今天的口徑，換完仍在範圍外才剔除。不改帳本。
- D-3 對照「當日開盤」：成交是盤中才決定的，開盤時沒有這個資訊，這一欄是選擇效果不是可得的成交價；
  每組另印「成交當下相對當日開盤」的中位數。可當反事實的只有「當日收盤」與「次日開盤」。
- D-3 exec_via：在掛單登記（order-registry）自 2026-07 下旬才有，之前的成交不可能標成 gtc-ladder；
  manual-app 幾乎全是「6 分鐘內 3 檔以上成交」推出來的，不代表誰決定（那是 origin）。另列 1–7 月／8–12 月兩版。
- D-3 手動賣單（exec_via=manual-app）加：集中度、依月份、對次日開盤 = 對收盤 + 當晚隔夜的拆解、
  5／20 個交易日後收盤（原始與扣掉該股 2026 年同天數平均漲幅），同月內打亂標籤的置換檢定（以筆、以日）、
  區間個數統計、當月 SMH 漲跌分組的 2023–2026 賣出對次日開盤。反事實只報 bp 與筆數。

用法：
  python3 tools/backtests/overnight_intraday_2026-12-27.py            # 價格快取在 data/，不存在才下載
  python3 tools/backtests/overnight_intraday_2026-12-27.py --refresh  # 強制重抓價格
輸出同時寫 tools/backtests/data/overnight_intraday_2026-12-27.out.txt（gitignore）。
帳本衍生的任何數字只出現在輸出檔；本腳本不內嵌任何成交、持股、金額。

首跑結論（2026-12-27；Sonnet 首版 → Opus 複驗抓到 4 個錯並修正後重跑）：
- 網傳數字是對的：SPY 2026 到 12/24 隔夜 +14.09%、盤中 −4.86%、買進持有 +8.55%（不含息口徑逐位相同）；NVDA 到 12/21 隔夜 +36.2%、盤中 −44.3%。
- 隔夜為正是三十年穩定的（SPY 日均 +3.4～+4.4bp，t 2.1–5.0；SMH 2020→ +12.3bp），但「盤中是虧的」不是常態：2010 後 SPY 盤中日均約 +2bp，
  2023 年宇宙盤中 +18.9bp 對隔夜 +6.0bp 剛好反過來。也不是個股固定的特性（2020–2022 對 2023–2026 的等級相關 +0.15）。
- 單獨當策略不行：「只抱隔夜」2010 後在零成本下就輸買進持有（SPY、QQQ 各時段皆是；SMH 2020→ 打平成本只有每邊 0.15bp），而且一年 250 次來回。
- 改成交時點沒有優勢：同日收盤對開盤，宇宙等權只差 2.3／6.0bp（區間含 0），未過事前門檻（≥10bp 且兩段區間不含 0）。
  「D+1 開盤比 D 開盤貴 9–17bp」就是這份倖存者名單一天的漂移（同期日均收盤對收盤 9.0／17.0bp）。
  大跌日（≤ −3%）之後隔天開盤賣或再等一天，扣掉同日宇宙漂移後 +0.4／−4.4／−15.7bp，區間全含 0。
  回檔限價單（成交 = min(開盤, 限價)）當天收盤對成交價 +12.3／+9.5／−5.5bp；去掉「只碰到限價」的事件後 −8.8／−9.2／−23.7bp，沒有可靠方向。
- 帳本實際成交：對「當日開盤」的差是選擇效果（賣單成交當下相對開盤中位已跌 122bp；梯級買單本來就是跌下來才成交），不是可得的成交價。
  首版看似顯著的「App 手動賣單比隔天開盤低 106bp」不成立：標籤是推出來的且與時期綁在一起（7 月前不可能標成掛單）、2 月兩個整批賣出日占 64%、
  同月份內打亂標籤 p 0.19–0.24（加權）、扣掉個股平均漲幅後 20 日反而是賣對的；確定由用戶決定的賣單對隔天開盤是 +47bp。
  這一段共印 198 個區間、49 個不含 0（無效果下預期約 10 個，且多數是對照開盤的選擇效果）。
- 裁決：不採用、不登影子。系統單的掛單時點不動。
- 順帶查到 trade_ledger 的分割調整價未更新（68 筆 2023–2025 成交；NOW／SMCI／TMF／TQQQ／USD／XLE 不在分割表、NVDA／ANET 舊列未重算），
  本腳本用 yfinance 分割資料自行修正，帳本未動。
"""
import argparse
import ast
import json
import math
import os
import pickle
import sys
import time
import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA = os.path.join(HERE, "data")
OUT = os.path.join(DATA, "overnight_intraday_2026-12-27.out.txt")
CACHE = os.path.join(DATA, "overnight_intraday_2026-12-27_prices.pkl")
SRC_UNIVERSE = os.path.join(HERE, "trend_switch_ema_macd_2026-11-16.py")
ROSTER = os.path.join(REPO, "research", "roster.json")
LEDGER = os.path.join(REPO, "research", "trade-ledger.jsonl")

ETFS = ["SPY", "QQQ", "SMH", "IGV", "IWM"]
START = "1990-01-01"
END = "2026-12-28"
LAST_DAY = "2026-12-24"
PERIODS = [
    ("P1", "1900-01-01", "2009-12-31"),
    ("P2", "2010-01-01", "2019-12-31"),
    ("P3", "2020-01-01", LAST_DAY),
    ("2023", "2023-01-01", "2023-12-31"),
    ("2024", "2024-01-01", "2024-12-31"),
    ("2025", "2025-01-01", "2025-12-31"),
    ("2026", "2026-01-01", LAST_DAY),
]
PER = {p[0]: p for p in PERIODS}
COSTS = [0, 0.25, 0.5, 1, 2]
BLOCK = 21
NBOOT = 2000
SEED = 20261227
BAD_THRESH = 0.05

_fh = None


def P(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    if _fh:
        _fh.write(s + "\n")
        _fh.flush()


def table(headers, rows, indent="  "):
    rows = [[str(c) for c in r] for r in rows]
    w = [len(str(h)) for h in headers]
    for r in rows:
        for i, c in enumerate(r):
            w[i] = max(w[i], len(c))
    P(indent + "  ".join(str(h).ljust(w[i]) if i == 0 else str(h).rjust(w[i]) for i, h in enumerate(headers)))
    for r in rows:
        P(indent + "  ".join(c.ljust(w[i]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(r)))


def f(x, d=2, pct=False, sign=False):
    if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))):
        return "-"
    if pct:
        x = x * 100
    s = f"{x:+.{d}f}" if sign else f"{x:.{d}f}"
    return s


def nw_t(x, lag=5):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 30:
        return np.nan
    m = x.mean()
    e = x - m
    s = e @ e / n
    for k in range(1, lag + 1):
        w = 1 - k / (lag + 1)
        s += 2 * w * (e[k:] @ e[:-k]) / n
    if s <= 0:
        return np.nan
    return m / math.sqrt(s / n)


def ann_geo(x):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    if len(x) < 20:
        return np.nan
    g = np.prod(1 + x)
    if g <= 0:
        return -1.0
    return g ** (252 / len(x)) - 1


def maxdd(x):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    if len(x) == 0:
        return np.nan
    c = np.cumprod(1 + x)
    pk = np.maximum.accumulate(np.concatenate([[1.0], c]))[1:]
    return float((c / pk - 1).min())


def sharpe(x):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    if len(x) < 20 or x.std() == 0:
        return np.nan
    return x.mean() / x.std(ddof=1) * math.sqrt(252)


# ------------------------------------------------------------------ 資料
def yf_sym(s):
    return s.replace(".", "-")


def load_universe():
    src = open(SRC_UNIVERSE, encoding="utf-8").read()
    tree = ast.parse(src)
    lists = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id in ("HOLD", "CAND", "EXTRA"):
                    try:
                        lists[t.id] = list(ast.literal_eval(node.value))
                    except Exception:
                        pass
    base = lists.get("HOLD", []) + lists.get("CAND", []) + lists.get("EXTRA", [])
    ro = json.load(open(ROSTER, encoding="utf-8"))
    rost = []
    b = ro.get("buckets", {})
    if isinstance(b, dict):
        for v in b.values():
            if isinstance(v, list):
                rost += [x for x in v if isinstance(x, str)]
    uni = []
    for s in base + rost:
        if s not in uni:
            uni.append(s)
    return uni, base, rost


def load_ledger():
    rows = []
    for line in open(LEDGER, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        if r.get("is_option"):
            continue
        rows.append(r)
    return pd.DataFrame(rows)


def download(tickers, refresh):
    cache = {}
    if os.path.exists(CACHE) and not refresh:
        cache = pickle.load(open(CACHE, "rb"))
    need = [t for t in tickers if t not in cache]
    if need:
        import yfinance as yf
        P(f"[資料] 下載 {len(need)} 檔 ...")
        for i in range(0, len(need), 30):
            chunk = need[i:i + 30]
            try:
                raw = yf.download(chunk, start=START, end=END, auto_adjust=False, progress=False,
                                  group_by="ticker", threads=True)
            except Exception as e:
                P(f"  批次失敗 {e}")
                raw = None
            for t in chunk:
                df = None
                if raw is not None:
                    try:
                        df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                        df = df.dropna(how="all")
                    except Exception:
                        df = None
                if df is None or len(df) == 0:
                    for _ in range(2):
                        try:
                            d1 = yf.download(t, start=START, end=END, auto_adjust=False, progress=False)
                            if isinstance(d1.columns, pd.MultiIndex):
                                d1.columns = d1.columns.get_level_values(0)
                            d1 = d1.dropna(how="all")
                            if len(d1):
                                df = d1
                                break
                        except Exception:
                            pass
                        time.sleep(1)
                cache[t] = df if df is not None and len(df) else pd.DataFrame()
        pickle.dump(cache, open(CACHE, "wb"))
    return cache


def prep(raw):
    """回傳含 on／id／cc／還原 OHLC／壞 Open 旗標的 DataFrame。"""
    df = raw[["Open", "High", "Low", "Close", "Adj Close"]].copy()
    df.index = pd.to_datetime(df.index).tz_localize(None) if getattr(df.index, "tz", None) else pd.to_datetime(df.index)
    df = df[~df.index.duplicated()].sort_index()
    df = df.dropna(subset=["Close", "Adj Close"])
    df = df[(df["Close"] > 0) & (df["Adj Close"] > 0)]
    fac = df["Adj Close"] / df["Close"]
    o = pd.DataFrame(index=df.index)
    o["Open"], o["High"], o["Low"], o["Close"] = df["Open"], df["High"], df["Low"], df["Close"]
    o["adjO"] = df["Open"] * fac
    o["adjH"] = df["High"] * fac
    o["adjL"] = df["Low"] * fac
    o["adjC"] = df["Adj Close"]
    o["prevAdjC"] = o["adjC"].shift(1)
    o["prevClose"] = o["Close"].shift(1)
    openok = df["Open"].notna() & (df["Open"] > 0)
    o["openok"] = openok
    o["on"] = np.where(openok, o["adjO"] / o["prevAdjC"] - 1, np.nan)
    o["id"] = np.where(openok, o["adjC"] / o["adjO"] - 1, np.nan)
    o["cc"] = o["adjC"] / o["prevAdjC"] - 1
    o["valid"] = o["on"].notna() & o["id"].notna()
    o["eqp"] = openok & np.isclose(o["Open"], o["prevClose"], rtol=1e-5, atol=0) & o["prevClose"].notna()
    o["eqc"] = openok & np.isclose(o["Open"], o["Close"], rtol=1e-5, atol=0)
    o["nextAdjO"] = o["adjO"].where(openok).shift(-1)
    o["rD1"] = o["nextAdjO"] / o["adjO"].where(openok) - 1  # D+1 開盤 / D 開盤 − 1
    o.loc[~openok, "rD1"] = np.nan
    return o


def years_in(a, b):
    return range(int(a[:4]), int(b[:4]) + 1)


class Bad:
    """壞 Open 年度比例與標記。"""

    def __init__(self, D):
        self.yr = {}
        self.flag = {}
        for s, d in D.items():
            x = d[d.openok]
            g = x.groupby(x.index.year)
            r = pd.DataFrame({"n": g.size(), "eqp": g["eqp"].mean(), "eqc": g["eqc"].mean()})
            self.yr[s] = r
            self.flag[s] = {int(y): (float(row.eqp), float(row.eqc)) for y, row in r.iterrows()
                            if row.eqp > BAD_THRESH or row.eqc > BAD_THRESH}

    def mark(self, s, a, b):
        ys = [y for y in self.flag.get(s, {}) if int(a[:4]) <= y <= int(b[:4])]
        if not ys:
            return ""
        if len(ys) > 6:
            return f"[!]{ys[0]}..{ys[-1]}({len(ys)}y)"
        return "[!]" + ",".join(str(y) for y in ys)


def sl(d, a, b):
    return d.loc[a:b]


def pstat(d, a, b):
    x = sl(d, a, b)
    x = x[x.valid]
    n = len(x)
    if n == 0:
        return None
    on, idr, cc = x.on.values, x.id.values, x.cc.values
    return dict(n=n, on=on.mean() * 1e4, id=idr.mean() * 1e4, t_on=nw_t(on), t_id=nw_t(idr),
                cum_on=np.prod(1 + on) - 1, cum_id=np.prod(1 + idr) - 1, bh=np.prod(1 + cc) - 1,
                ann_on=ann_geo(on), ann_id=ann_geo(idr), ann_bh=ann_geo(cc), x=x)


def year_share(d, a, b):
    x = sl(d, a, b)
    x = x[x.valid]
    k = n = 0
    for y, g in x.groupby(x.index.year):
        if len(g) < 100:
            continue
        n += 1
        if np.prod(1 + g.on.values) > np.prod(1 + g.id.values):
            k += 1
    return f"{k}/{n}"


def block_ci(s, c, rng, block=BLOCK, B=NBOOT):
    """s、c = 每個日曆日的 (總和, 筆數)；回傳比率 Σs/Σc 的 95% 區間（移動區塊）。"""
    N = len(s)
    if N < 5 or c.sum() == 0:
        return (np.nan, np.nan)
    b = min(block, N)
    nb = -(-N // b)
    starts = rng.integers(0, N - b + 1, size=(B, nb))
    idx = (starts[:, :, None] + np.arange(b)).reshape(B, -1)[:, :N]
    num = s[idx].sum(1)
    den = c[idx].sum(1)
    m = np.where(den > 0, num / np.where(den > 0, den, 1), np.nan)
    return tuple(np.nanpercentile(m, [2.5, 97.5]))


def cluster_ci(vals, w, groups, rng, B=NBOOT):
    vals = np.asarray(vals, float)
    w = np.asarray(w, float)
    um, inv = np.unique(np.asarray(groups), return_inverse=True)
    M = len(um)
    if M < 3:
        return (np.nan, np.nan), (np.nan, np.nan)
    sw = np.bincount(inv, weights=w * vals)
    sww = np.bincount(inv, weights=w)
    sx = np.bincount(inv, weights=vals)
    sn = np.bincount(inv).astype(float)
    idx = rng.integers(0, M, size=(B, M))
    wm = sw[idx].sum(1) / np.where(sww[idx].sum(1) == 0, np.nan, sww[idx].sum(1))
    em = sx[idx].sum(1) / sn[idx].sum(1)
    return tuple(np.nanpercentile(wm, [2.5, 97.5])), tuple(np.nanpercentile(em, [2.5, 97.5]))


# ------------------------------------------------------------------ 主程式
def main():
    global _fh
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    os.makedirs(DATA, exist_ok=True)
    _fh = open(OUT, "w", encoding="utf-8")
    t0 = time.time()
    rng = np.random.default_rng(SEED)

    uni, base, rost = load_universe()
    led = load_ledger()
    led["ysym"] = led["symbol"].map(yf_sym)
    tr_syms = sorted(set(led["ysym"]))
    need = []
    for s in ETFS + ["NVDA"] + uni + tr_syms:
        if s not in need:
            need.append(s)
    cache = download(need, args.refresh)
    D = {}
    for s in need:
        r = cache.get(s)
        if r is None or len(r) == 0:
            continue
        try:
            D[s] = prep(r)
        except Exception as e:
            P(f"[資料] {s} 處理失敗 {e}")
    uni = [s for s in uni if s in D]
    P("=" * 100)
    P("overnight_intraday_2026-12-27  隔夜 vs 盤中")
    P(f"價格資料最後一個交易日：{max(d.index.max() for d in D.values()).date()}（SPY：{D['SPY'].index.max().date()}）")
    P(f"宇宙：HOLD+CAND+EXTRA {len(base)} 檔、roster 各桶 {len(rost)} 檔，去重後 {len(uni)} 檔有資料。")
    P("名單是今天看得到的，有倖存者偏差。")
    P("宇宙：" + ",".join(uni))
    miss = [s for s in (base + rost) if s not in D]
    P(f"下載不到資料的宇宙代號：{miss if miss else '無'}")
    qual = []
    for s in ETFS + ["NVDA"] + uni:
        if s not in qual:
            qual.append(s)
    bad = Bad({s: D[s] for s in qual})

    # ---------------- 資料品質
    P("\n" + "=" * 100)
    P("資料品質")
    ident = 0.0
    for s in qual:
        d = D[s]
        v = d[d.valid]
        ident = max(ident, float(np.abs((1 + v.on) * (1 + v.id) - (1 + v.cc)).max()))
    P(f"恆等式 (1+on)(1+id) = 收盤對收盤：所有檔最大誤差 {ident:.3e}")
    rows = []
    for s in qual:
        d = D[s]
        ok = d[d.openok]
        n_drop = int((~d.openok).sum())
        ext = int(((d.on.abs() > 0.25) | (d.id.abs() > 0.25)).sum())
        fl = bad.flag.get(s, {})
        fls = ",".join(f"{y}:{a*100:.0f}/{b*100:.0f}" for y, (a, b) in sorted(fl.items()))
        if len(fls) > 90:
            fls = fls[:90] + "..."
        rows.append([s, d.index[0].date(), len(d), n_drop, f(ok.eqp.mean(), 1, pct=True), f(ok.eqc.mean(), 1, pct=True), ext, fls or "-"])
    table(["sym", "first", "rows", "dropOpen", "O=prevC%", "O=C%", "|on|or|id|>25%", ">5%年(eqp/eqc %)"], rows)
    P("  dropOpen = 缺 Open 或 Open ≤ 0 而剔除的日數；O=prevC% = Open 等於前日收盤（未還原）的日數比例；O=C% = Open 等於當日收盤。")
    for s in ETFS:
        P(f"\n  {s} 分年壞 Open 比例（%）：Open==前收 / Open==當日收盤")
        r = bad.yr[s]
        rows = [[int(y), int(row.n), f(row.eqp, 1, pct=True), f(row.eqc, 1, pct=True),
                 "[!]" if (row.eqp > BAD_THRESH or row.eqc > BAD_THRESH) else ""] for y, row in r.iterrows()]
        table(["year", "n", "O=prevC%", "O=C%", "flag"], rows)

    # ---------------- A-1
    P("\n" + "=" * 100)
    P("A-1  2026 年自 2025-12-31 收盤起：隔夜累計／盤中累計／買進持有（連乘）")
    bes = {"2026-12-21": {"SPY": (14.2, -6.1, 7.3), "NVDA": (36.0, -44.0, None)},
           "2026-12-24": {"SPY": (14.09, -4.86, 8.55)}}
    rows = []
    for end in ["2026-12-21", "2026-12-24"]:
        for s in ["SPY", "NVDA"]:
            d = D[s]
            x = d.loc["2026-01-01":end]
            x = x[x.valid]
            on, idr, cc = x.on.values, x.id.values, x.cc.values
            on_r = (x.Open / x.prevClose - 1).values
            id_r = (x.Close / x.Open - 1).values
            cc_r = (x.Close / x.prevClose - 1).values
            res = {
                "還原(連乘)": (np.prod(1 + on) - 1, np.prod(1 + idr) - 1, np.prod(1 + cc) - 1),
                "不還原(連乘)": (np.prod(1 + on_r) - 1, np.prod(1 + id_r) - 1, np.prod(1 + cc_r) - 1),
                "還原(日報酬相加)": (on.sum(), idr.sum(), cc.sum()),
                "不還原(日報酬相加)": (on_r.sum(), id_r.sum(), cc_r.sum()),
            }
            ref = bes.get(end, {}).get(s)
            for k, (a_, b_, c_) in res.items():
                rows.append([end, s, k, len(x), f(a_, 2, pct=True, sign=True), f(b_, 2, pct=True, sign=True), f(c_, 2, pct=True, sign=True)])
            if ref:
                rows.append([end, s, "Bespoke/網傳", "", f(ref[0], 2, sign=True), f(ref[1], 2, sign=True), f(ref[2], 2, sign=True) if ref[2] is not None else "-"])
                a_, b_, c_ = res["還原(連乘)"]
                r_, q_, w_ = res["不還原(連乘)"]
                rows.append([end, s, "差(還原連乘−網傳)pp", "", f(a_ * 100 - ref[0], 2, sign=True), f(b_ * 100 - ref[1], 2, sign=True),
                             f(c_ * 100 - ref[2], 2, sign=True) if ref[2] is not None else "-"])
                rows.append([end, s, "差(不還原連乘−網傳)pp", "", f(r_ * 100 - ref[0], 2, sign=True), f(q_ * 100 - ref[1], 2, sign=True),
                             f(w_ * 100 - ref[2], 2, sign=True) if ref[2] is not None else "-"])
            rows.append(["", "", "", "", "", "", ""])
    table(["到", "sym", "口徑", "days", "隔夜%", "盤中%", "買進持有%"], rows)
    P("  網傳 NVDA 只給隔夜 +36、盤中 −44。差距 > 0.3pp 時的可能原因：含息與否（上表兩個口徑）、連乘或相加、起算日（本表自 2025-12-31 收盤起）、")
    P("  資料源開盤價的定義（yfinance 的 Open 取自官方開盤集合競價或首筆成交，與其他來源可能差幾個 bp）。")

    # ---------------- A-2
    P("\n" + "=" * 100)
    P("A-2  五檔 ETF：逐年與分時段")
    for s in ETFS:
        d = D[s]
        P(f"\n{s}（{d.index[0].date()}→）逐年（%，連乘）；* = 該年壞 Open 比例 > 5%")
        x = d[d.valid]
        rows = []
        for y, g in x.groupby(x.index.year):
            on_c = np.prod(1 + g.on.values) - 1
            id_c = np.prod(1 + g.id.values) - 1
            bh = np.prod(1 + g.cc.values) - 1
            rows.append([int(y) if y not in bad.flag[s] else f"{y}*", len(g), f(on_c, 1, pct=True, sign=True), f(id_c, 1, pct=True, sign=True),
                         f(bh, 1, pct=True, sign=True), "Y" if on_c > id_c else ""])
        table(["year", "n", "隔夜", "盤中", "買進持有", "隔夜>盤中"], rows)
        P(f"\n{s} 分時段")
        rows = []
        for name, a, b in PERIODS:
            ps = pstat(d, a, b)
            if not ps:
                continue
            rows.append([name, ps["n"], f(ps["on"], 2, sign=True), f(ps["t_on"], 2), f(ps["id"], 2, sign=True), f(ps["t_id"], 2),
                         f(ps["ann_on"], 1, pct=True, sign=True), f(ps["ann_id"], 1, pct=True, sign=True), f(ps["ann_bh"], 1, pct=True, sign=True),
                         year_share(d, a, b), bad.mark(s, a, b)])
        table(["period", "n", "隔夜bp", "t", "盤中bp", "t", "隔夜年化%", "盤中年化%", "BH年化%", "隔夜>盤中年數", "壞Open"], rows)
    P("  隔夜>盤中年數：時段內 (≥100 個有效日的) 日曆年中，隔夜累計 > 盤中累計的年數／總年數。t = Newey–West(lag 5)。")

    # ---------------- A-3
    P("\n" + "=" * 100)
    P("A-3  集中度：最大 10 個隔夜日占隔夜累計對數報酬；去掉最大 1% 與最小 1% 的日子後的日均（bp）")
    for s in ETFS:
        d = D[s]
        rows = []
        for name, a, b in PERIODS:
            ps = pstat(d, a, b)
            if not ps:
                continue
            on = ps["x"].on.values
            idr = ps["x"].id.values
            lg = np.log1p(on)
            tot = lg.sum()
            top = np.sort(lg)[::-1][:10].sum()
            k = int(len(on) * 0.01)

            def trim(v):
                v = np.sort(v)
                return v[k:len(v) - k].mean() * 1e4 if k > 0 else v.mean() * 1e4

            rows.append([name, ps["n"], f(tot, 3, sign=True), f(top, 3), f(top / tot if abs(tot) > 1e-9 else np.nan, 2),
                         f(on.mean() * 1e4, 2, sign=True), f(trim(on), 2, sign=True), f(idr.mean() * 1e4, 2, sign=True), f(trim(idr), 2, sign=True),
                         bad.mark(s, a, b)])
        P(f"\n{s}")
        table(["period", "n", "隔夜對數累計", "最大10日合計", "占比", "隔夜均bp", "去1%/1%後", "盤中均bp", "去1%/1%後", "壞Open"], rows)
    P("  占比 = 最大 10 個隔夜日的對數報酬合計 ÷ 時段隔夜對數報酬合計；合計為負或接近 0 時占比不具意義。")

    # ---------------- A-4
    P("\n" + "=" * 100)
    P("A-4  星期效應：隔夜依「該隔夜結束在星期幾」分組的日均隔夜（bp）；星期一那組是週末")
    for s in ETFS:
        d = D[s]
        rows = []
        for name in ["P1", "P2", "P3", "2026"]:
            _, a, b = PER[name]
            x = sl(d, a, b)
            x = x[x.valid]
            row = [name, len(x)]
            for k in range(5):
                g = x[x.index.dayofweek == k]
                row.append(f"{g.on.mean()*1e4:+.2f}({len(g)})" if len(g) else "-")
            row.append(bad.mark(s, a, b))
            rows.append(row)
        P(f"\n{s}（括號為天數）")
        table(["period", "n", "Mon", "Tue", "Wed", "Thu", "Fri", "壞Open"], rows)

    # ---------------- A-5
    P("\n" + "=" * 100)
    P("A-5  條件：前一日收盤對收盤 ≤ −2%／≥ +2%／其餘 之後的次日隔夜與次日盤中（日均 bp 與 NW t；子樣本 t 以子樣本序列計）")
    for s in ETFS:
        d = D[s]
        d = d.assign(prev=d.cc.shift(1))
        rows = []
        for name in ["P1", "P2", "P3"]:
            _, a, b = PER[name]
            x = sl(d, a, b)
            x = x[x.valid & x.prev.notna()]
            for lab, m in [("<=-2%", x.prev <= -0.02), (">=+2%", x.prev >= 0.02), ("其餘", (x.prev > -0.02) & (x.prev < 0.02))]:
                g = x[m]
                rows.append([name, lab, len(g), f(g.on.mean() * 1e4, 2, sign=True) if len(g) else "-", f(nw_t(g.on.values), 2),
                             f(g.id.mean() * 1e4, 2, sign=True) if len(g) else "-", f(nw_t(g.id.values), 2), bad.mark(s, a, b)])
        P(f"\n{s}")
        table(["period", "前一日", "n", "次日隔夜bp", "t", "次日盤中bp", "t", "壞Open"], rows)

    # ---------------- B
    P("\n" + "=" * 100)
    P("B  個股宇宙（倖存者偏差：名單是今天看得到的）")
    P("\nB-1  每檔分期：日均隔夜、盤中（bp）、NW t、累計（%）；依 P3『隔夜 − 盤中』由大到小排序")
    ps3 = {s: pstat(D[s], *PER["P3"][1:]) for s in uni}
    order = sorted(uni, key=lambda s: -(ps3[s]["on"] - ps3[s]["id"]) if ps3[s] else 1e9)
    for name in ["P2", "P3", "2026"]:
        _, a, b = PER[name]
        rows = []
        for s in order:
            ps = pstat(D[s], a, b)
            if not ps or ps["n"] < 20:
                rows.append([s, "-", "-", "-", "-", "-", "-", "-", "-", "-"])
                continue
            rows.append([s, ps["n"], f(ps["on"], 1, sign=True), f(ps["id"], 1, sign=True), f(ps["on"] - ps["id"], 1, sign=True),
                         f(ps["t_on"], 1), f(ps["t_id"], 1), f(ps["cum_on"], 0, pct=True, sign=True), f(ps["cum_id"], 0, pct=True, sign=True),
                         bad.mark(s, a, b)])
        P(f"\n  [{name}]  （排序固定為 P3 差值順序；'-' = 該期不足 20 日）")
        table(["sym", "n", "隔夜bp", "盤中bp", "差bp", "t_on", "t_id", "累計隔夜%", "累計盤中%", "壞Open"], rows)

    # 矩陣
    ON = pd.concat({s: D[s].on for s in uni}, axis=1)
    ID = pd.concat({s: D[s].id for s in uni}, axis=1)
    CCm = pd.concat({s: D[s].cc for s in uni}, axis=1)
    VAL = pd.concat({s: D[s].valid for s in uni}, axis=1).fillna(False).astype(bool)
    ON = ON.where(VAL)
    ID = ID.where(VAL)
    ew_on = ON.mean(axis=1)
    ew_id = ID.mean(axis=1)
    cnt = VAL.sum(axis=1)

    def flagmask(years_by_sym):
        m = pd.DataFrame(False, index=ON.index, columns=ON.columns)
        for s in ON.columns:
            ys = years_by_sym.get(s, {})
            if ys:
                m[s] = ON.index.year.isin(list(ys.keys()))
        return m

    FM = flagmask(bad.flag)
    ew_on_x = ON.mask(FM).mean(axis=1)
    ew_id_x = ID.mask(FM).mean(axis=1)

    P("\nB-2  橫斷面彙總：宇宙等權（每日先對當日有資料的個股取平均，再對期間取日均）")
    rows = []
    for name in ["P2", "P3", "2023", "2024", "2025", "2026"]:
        _, a, b = PER[name]
        o = ew_on.loc[a:b].dropna()
        i_ = ew_id.loc[a:b].dropna()
        ox = ew_on_x.loc[a:b].dropna()
        ix = ew_id_x.loc[a:b].dropna()
        ntk = tk = 0
        for s in uni:
            ps = pstat(D[s], a, b)
            if ps and ps["n"] >= 100:
                tk += 1
                if ps["on"] > ps["id"]:
                    ntk += 1
        rows.append([name, len(o), f(cnt.loc[a:b].mean(), 1), f(o.mean() * 1e4, 2, sign=True), f(nw_t(o.values), 2),
                     f(i_.mean() * 1e4, 2, sign=True), f(nw_t(i_.values), 2),
                     f((o.mean() - i_.mean()) * 1e4, 2, sign=True), f(ox.mean() * 1e4, 2, sign=True), f(ix.mean() * 1e4, 2, sign=True),
                     f"{ntk}/{tk}", f(ntk / tk if tk else np.nan, 2)])
    table(["period", "days", "平均檔數", "EW隔夜bp", "t", "EW盤中bp", "t", "差bp", "隔夜(剔壞Open檔年)", "盤中(剔壞Open檔年)", "隔夜>盤中檔數", "比例"], rows)
    P("  隔夜>盤中檔數：期間內有 ≥100 個有效日的個股，各自日均隔夜 > 日均盤中的檔數／檔數。剔壞Open檔年 = 把 Open==前收或==收盤比例 >5% 的檔年設為空後重算的等權。")

    P("\nB-3  持續性：每檔 (日均隔夜 − 日均盤中)，2020–2022 對 2023–2026 的橫斷面等級相關（Spearman；各窗 ≥200 個有效日的個股）")
    r1, r2, r1o, r2o, r1i, r2i = [], [], [], [], [], []
    for s in uni:
        a1 = pstat(D[s], "2020-01-01", "2022-12-31")
        a2 = pstat(D[s], "2023-01-01", LAST_DAY)
        if a1 and a2 and a1["n"] >= 200 and a2["n"] >= 200:
            r1.append(a1["on"] - a1["id"])
            r2.append(a2["on"] - a2["id"])
            r1o.append(a1["on"]); r2o.append(a2["on"]); r1i.append(a1["id"]); r2i.append(a2["id"])

    def spear(x, y):
        rx = pd.Series(x).rank().values
        ry = pd.Series(y).rank().values
        return float(np.corrcoef(rx, ry)[0, 1])

    rows = []
    for lab, x, y in [("隔夜−盤中", r1, r2), ("隔夜", r1o, r2o), ("盤中", r1i, r2i)]:
        rho = spear(x, y)
        prng = np.random.default_rng(SEED + 7)
        cnt_ge = 0
        for _ in range(5000):
            if abs(spear(x, prng.permutation(y))) >= abs(rho):
                cnt_ge += 1
        rows.append([lab, len(x), f(rho, 3, sign=True), f((cnt_ge + 1) / 5001, 4)])
    table(["量", "檔數", "Spearman rho", "置換p(雙尾,5000)"], rows)
    P("  置換 p 假設各檔獨立；個股報酬彼此相關，實際有效檔數較少，p 偏樂觀。")

    # ---------------- C
    P("\n" + "=" * 100)
    P("C  單獨當策略（參考）：只抱隔夜（收盤買、隔天開盤賣；盤中空手、現金不計息）／只抱盤中。每天兩邊各付成本 c bp。")
    P("   Sharpe 以 rf=0 計；打平 BH 年化所需每邊成本（bp）= 使策略年化等於買進持有年化的 c；0 成本即低於 BH 則寫 none。")
    for s in ["SPY", "QQQ", "SMH"]:
        d = D[s]
        rows = []
        for name, a, b in PERIODS:
            x = sl(d, a, b)
            x = x[x.valid]
            if len(x) < 100:
                continue
            bh = x.cc.values
            rows.append([name, "買進持有", "-", len(x), f(ann_geo(bh), 1, pct=True, sign=True), f(sharpe(bh), 2), f(maxdd(bh), 1, pct=True), "-", bad.mark(s, a, b)])
            for lab, col in [("只抱隔夜", "on"), ("只抱盤中", "id")]:
                r = x[col].values
                ab = ann_geo(bh)

                def annc(c):
                    return ann_geo((1 + r) * (1 - c / 1e4) ** 2 - 1)

                if annc(0) < ab:
                    be = "none"
                elif annc(500) >= ab:
                    be = ">500"
                else:
                    lo, hi = 0.0, 500.0
                    for _ in range(60):
                        mid = (lo + hi) / 2
                        if annc(mid) >= ab:
                            lo = mid
                        else:
                            hi = mid
                    be = f"{lo:.2f}"
                for c in COSTS:
                    rn = (1 + r) * (1 - c / 1e4) ** 2 - 1
                    rows.append([name, lab, c, len(x), f(ann_geo(rn), 1, pct=True, sign=True), f(sharpe(rn), 2), f(maxdd(rn), 1, pct=True),
                                 be if c == 0 else "", bad.mark(s, a, b) if c == 0 else ""])
        P(f"\n{s}")
        table(["period", "策略", "每邊cost bp", "n", "年化%", "Sharpe", "MaxDD%", "打平BH成本bp", "壞Open"], rows)

    # ---------------- D-1
    P("\n" + "=" * 100)
    P("D-1  一般情況：假設 D 日開盤前已決定要買（賣）。以『D 日開盤』成交為基準，另兩個時點平均便宜（賣得較高）多少 bp。")
    P("      買：便宜 = −(對照價/基準價 − 1)；賣：較高 = +(對照價/基準價 − 1)。對照『D 日收盤』= 盤中報酬 id；對照『D+1 日開盤』= adjO_{D+1}/adjO_D − 1。")
    P("      正數 = 該時點比 D 日開盤好。賣出數字與買入數字大小相同、正負號相反。")
    allsyms = ETFS + uni
    for name in ["P2", "P3", "2026"]:
        _, a, b = PER[name]
        rows = []
        for s in allsyms:
            x = sl(D[s], a, b)
            xi = x[x.valid]
            xd = x[x.valid & x.rD1.notna()]
            if len(xi) < 20:
                rows.append([s, "-", "-", "-", "-", "-", ""])
                continue
            c_ = -xi.id.mean() * 1e4
            n_ = -xd.rD1.mean() * 1e4 if len(xd) else np.nan
            rows.append([s, len(xi), f(c_, 1, sign=True), f(n_, 1, sign=True), f(-c_, 1, sign=True), f(-n_, 1, sign=True), bad.mark(s, a, b)])
        P(f"\n  [{name}]")
        table(["sym", "n", "買:收盤較便宜bp", "買:D+1開盤較便宜bp", "賣:收盤較高bp", "賣:D+1開盤較高bp", "壞Open"], rows)
    # 等權 + 區塊重抽
    D1ID = pd.concat({s: D[s].id.where(D[s].valid) for s in allsyms}, axis=1)
    D1R = pd.concat({s: D[s].rD1.where(D[s].valid) for s in allsyms}, axis=1)
    cal = D["SPY"].index
    P("\n  等權彙總（每日先對有資料的檔取平均；95% 區間 = 日為單位區塊重抽，區塊 21 日、2,000 次）")
    rows = []
    for gname, cols in [("宇宙等權", uni), ("五檔ETF等權", ETFS)]:
        for name in ["P2", "P3", "2026"]:
            _, a, b = PER[name]
            for lab, M, sgn in [("收盤 vs 開盤", D1ID, 1), ("D+1開盤 vs 開盤", D1R, 1)]:
                ser = M[cols].mean(axis=1).loc[a:b].dropna()
                s_ = np.nan_to_num(ser.values) * -1
                c_ = np.ones(len(ser))
                lo, hi = block_ci(s_, c_, rng)
                m = -ser.mean()
                rows.append([gname, name, lab, len(ser), "買:較便宜", f(m * 1e4, 2, sign=True), f(lo * 1e4, 2, sign=True), f(hi * 1e4, 2, sign=True)])
                rows.append([gname, name, lab, len(ser), "賣:較高", f(-m * 1e4, 2, sign=True), f(-hi * 1e4, 2, sign=True), f(-lo * 1e4, 2, sign=True)])
    table(["群組", "period", "對照", "days", "方向", "平均bp", "95%低", "95%高"], rows)
    P("  同期日均收盤對收盤（bp；「D+1 開盤 vs D 開盤」的平均 ≈ 一天的漂移，晚一天買 = 少賺一天的預期報酬）：")
    rows = []
    for name in ["P2", "P3", "2026"]:
        _, a, b = PER[name]
        rows.append([name, f(CCm.loc[a:b].mean(axis=1).mean() * 1e4, 2, sign=True),
                     f(D1R[uni].mean(axis=1).loc[a:b].mean() * 1e4, 2, sign=True),
                     f(D["SPY"].cc.loc[a:b].mean() * 1e4, 2, sign=True),
                     f(pd.concat({s: D[s].cc for s in ETFS}, axis=1).loc[a:b].mean(axis=1).mean() * 1e4, 2, sign=True)])
    table(["period", "宇宙等權日均cc", "宇宙等權D+1開盤/開盤", "SPY日均cc", "五檔ETF等權日均cc"], rows)

    # ---------------- D-2
    P("\n" + "=" * 100)
    P("D-2  有條件情況（宇宙個股；事件 = 個股日；平均、中位數、95% 區間 = 日為單位區塊重抽〔區塊 21 日、2,000 次〕）")
    cal_idx = {}
    ev = {}
    for s in uni:
        d = D[s].copy()
        d["prev"] = d.cc.shift(1)
        ev[s] = d
    EWR = D1R[uni].mean(axis=1)  # 同日宇宙等權「D+1 開盤 / D 開盤 − 1」
    P("  (a') = (a) 第二列扣掉同日宇宙等權的「D+1 開盤 / D 開盤」（事件股本身也在等權裡），去掉市場與漂移。")
    P("  (c) 前一晚掛限價 = 前收×0.97 的買單：跳空開在限價下以開盤價成交，所以成交價 = min(開盤, 限價)。")
    P("      (c-x) 去掉「沒跳空且日內低點離限價不到 0.25%」的事件：排隊未必成交，而它們是收盤反彈最好的一群。")
    for name in ["P2", "P3", "2026"]:
        _, a, b = PER[name]
        dates = cal.to_series().loc[a:b].index
        N = len(dates)
        pos = pd.Index(dates)
        coll = {k: ([], []) for k in ["a1", "a2", "a3", "b", "c2", "c2x", "c3", "ct"]}
        for s, d in ev.items():
            x = d.loc[a:b]
            m_a = (x.prev <= -0.03) & x.valid
            m_b = (x.prev >= 0.03) & x.valid
            m_c = (x.adjL > 0) & x.prevAdjC.notna() & (x.adjL <= 0.97 * x.prevAdjC) & x.adjC.notna()
            for key, mask, val in [
                ("a1", m_a, -x.id * 1e4),
                ("a2", m_a & x.rD1.notna(), -x.rD1 * 1e4),
                ("a3", m_a & x.rD1.notna() & EWR.reindex(x.index).notna(), -(x.rD1 - EWR.reindex(x.index)) * 1e4),
                ("b", m_b, -x.id * 1e4),
            ]:
                g = val[mask]
                coll[key][0].extend(g.index.tolist())
                coll[key][1].extend(g.values.tolist())
            fill = 0.97 * x.prevAdjC
            fill2 = np.minimum(fill, x.adjO.where(x.openok, fill))
            g2 = ((x.adjC / fill2 - 1) * 1e4)[m_c]
            coll["c2"][0].extend(g2.index.tolist()); coll["c2"][1].extend(g2.values.tolist())
            touch = x.openok & (x.adjO >= fill) & (x.adjL >= fill * 0.9975)
            g2x = ((x.adjC / fill2 - 1) * 1e4)[m_c & ~touch]
            coll["c2x"][0].extend(g2x.index.tolist()); coll["c2x"][1].extend(g2x.values.tolist())
            gt = touch[m_c].astype(float) * 100
            coll["ct"][0].extend(gt.index.tolist()); coll["ct"][1].extend(gt.values.tolist())
            g3 = (x.adjO.where(x.openok) < fill)[m_c & x.openok].astype(float) * 100
            coll["c3"][0].extend(g3.index.tolist()); coll["c3"][1].extend(g3.values.tolist())
        P(f"\n  [{name}]")
        rows = []
        labels = {"a1": "(a) 前日≤−3%後：開盤賣比收盤賣好(bp)", "a2": "(a) 前日≤−3%後：開盤賣比再隔一天開盤賣好(bp)",
                  "a3": "(a') 同上第二列，扣同日宇宙等權開盤對開盤(bp)",
                  "b": "(b) 前日≥+3%後：收盤買比開盤買便宜(bp)",
                  "c2": "(c) 日內低點≤前收−3%：收盤相對成交價min(開盤,限價)(bp)",
                  "c2x": "(c-x) 同上，去掉沒跳空且低點離限價<0.25%(bp)"}
        for key in ["a1", "a2", "a3", "b", "c2", "c2x"]:
            idxs, vals = coll[key]
            if not vals:
                rows.append([labels[key], 0, "-", "-", "-", "-", "-"])
                continue
            vals = np.asarray(vals, float)
            p = pos.get_indexer(pd.DatetimeIndex(idxs))
            ok = p >= 0
            sm = np.bincount(p[ok], weights=vals[ok], minlength=N)
            ct = np.bincount(p[ok], minlength=N).astype(float)
            lo, hi = block_ci(sm, ct, rng)
            extra = ""
            if key in ("c2", "c2x"):
                extra = f"{(vals < 0).mean()*100:.1f}%"
            rows.append([labels[key], len(vals), f(vals.mean(), 1, sign=True), f(np.median(vals), 1, sign=True),
                         f(lo, 1, sign=True), f(hi, 1, sign=True), extra])
        table(["條件", "事件數", "平均bp", "中位數bp", "95%低", "95%高", "收盤<成交價比例"], rows)
        idxs, vals = coll["c3"]
        if vals:
            P(f"  (c) 補充：事件日中開盤已低於限價 (前收×0.97) 的比例（跳空穿價，以開盤價成交）= {np.mean(vals):.1f}%（事件 {len(vals)}）")
        idxs, vals = coll["ct"]
        if vals:
            P(f"  (c) 補充：沒跳空且日內低點離限價不到 0.25% 的事件比例 = {np.mean(vals):.1f}%（事件 {len(vals)}）")

    # ---------------- D-3
    P("\n" + "=" * 100)
    P("D-3  帳戶實際成交（只讀 research/trade-ledger.jsonl 非選擇權列；僅報 bp 與筆數）")
    d3(led, D, rng)

    # ---------------- E
    P("\n" + "=" * 100)
    P("E  滾動 252 日日均隔夜與盤中（bp），每年最後一個交易日的值")
    rows = []
    series = {}
    for s in ["SPY", "QQQ", "SMH"]:
        x = D[s][D[s].valid]
        series[s] = (x.on.rolling(252).mean() * 1e4, x.id.rolling(252).mean() * 1e4)
    series["宇宙EW"] = (ew_on.dropna().rolling(252).mean() * 1e4, ew_id.dropna().rolling(252).mean() * 1e4)
    for y in range(2010, 2027):
        row = [y]
        for k in ["SPY", "QQQ", "SMH", "宇宙EW"]:
            o, i_ = series[k]
            oo = o.loc[:f"{y}-12-31"].dropna()
            ii = i_.loc[:f"{y}-12-31"].dropna()
            if len(oo) and oo.index[-1].year == y:
                row += [f(oo.iloc[-1], 1, sign=True), f(ii.iloc[-1], 1, sign=True)]
            else:
                row += ["-", "-"]
        row.append(int(cnt.loc[:f"{y}-12-31"].iloc[-1]) if y <= 2026 else "")
        rows.append(row)
    table(["year", "SPY隔夜", "SPY盤中", "QQQ隔夜", "QQQ盤中", "SMH隔夜", "SMH盤中", "EW隔夜", "EW盤中", "EW檔數"], rows)

    P(f"\n完成，耗時 {time.time()-t0:.0f} 秒。輸出檔 {OUT}")
    _fh.close()


# ------------------------------------------------------------------ D-3
def fetch_splits(syms):
    """yfinance Ticker.splits → {sym: Series(ratio, index=生效日)}；失敗的代號略過並報。"""
    import yfinance as yf
    out = {}
    for s in syms:
        for _ in range(3):
            try:
                sp = yf.Ticker(s).splits
                idx = pd.DatetimeIndex(sp.index)
                if idx.tz is not None:
                    idx = idx.tz_localize(None)
                out[s] = pd.Series(sp.values.astype(float), index=idx.normalize())
                break
            except Exception as e:
                err = e
                time.sleep(1)
        else:
            P(f"    {s} 分割資料取得失敗 {err}")
    return out


def d3(led, D, rng):
    L = led.copy()
    L["price"] = L["price"].astype(float)
    L["px"] = L["split_adj_price"].where(L["split_adj_price"].notna(), L["price"]).astype(float)
    L["date"] = pd.to_datetime(L["date"])
    L["year"] = L["date"].dt.year
    L["month"] = L["date"].dt.month
    L["ym"] = L["date"].dt.strftime("%Y-%m")
    L["notional"] = L["notional"].astype(float)
    P(f"  帳本非選擇權列 {len(L)} 筆；有 exec_time {int((L.exec_time.fillna('') != '').sum())} 筆；年別：" +
      ", ".join(f"{y}:{n}" for y, n in L.groupby('year').size().items()))
    recs = []
    unmatched = nodata = 0
    for i, r in L.iterrows():
        d = D.get(r.ysym)
        if d is None:
            nodata += 1
            continue
        if r.date not in d.index:
            unmatched += 1
            continue
        k = d.index.get_loc(r.date)
        row = d.iloc[k]
        nxt = d.iloc[k + 1] if k + 1 < len(d) and (d.index[k + 1] - r.date).days <= 7 else None
        rec = dict(i=i, Open=row.Open if row.openok else np.nan, Close=row.Close, High=row.High, Low=row.Low,
                   fac=row.adjC / row.Close, cc=row.cc,
                   nextOpen=(nxt.Open if nxt is not None and nxt.openok else np.nan))
        for h in (5, 20):
            rec[f"aC{h}"] = d.adjC.iloc[k + h] if k + h < len(d) else np.nan
        recs.append(rec)
    R = pd.DataFrame(recs).set_index("i")
    L = L.join(R, how="left")
    has = L.Close.notna()
    P(f"  無價格資料的代號 {nodata} 筆；成交日不在價格資料內 {unmatched} 筆；可比對 {int(has.sum())} 筆。")
    miss_syms = sorted(set(L.loc[L.Close.isna(), 'symbol']))
    P(f"  比對不到的代號：{miss_syms if miss_syms else '無'}")

    def inr(px):
        return has & L.Low.notna() & L.High.notna() & (px >= L.Low * 0.98) & (px <= L.High * 1.02)

    out0 = has & ~inr(L.px)
    P(f"  分割口徑：帳本 split_adj_price 落在當日 [Low×0.98, High×1.02] 之外 {int(out0.sum())} 筆（可比對 {int(has.sum())} 筆中）；"
      "以 yfinance Ticker.splits 把原始成交價 ÷ 成交日之後的分割倍數連乘，換成今天的口徑")
    L["split_fixed"] = False
    if out0.sum():
        o = L[out0]
        P("    原本範圍外的列：年別 " + ", ".join(f"{y}:{n}" for y, n in o.groupby('year').size().items()) +
          "；依代號（筆數；成交價/當日收盤 中位數）" +
          ", ".join(f"{k}:{len(g)}（{(g.px / g.Close).median():.2f}）" for k, g in o.groupby("symbol")))
        spl = fetch_splits(sorted(set(o.ysym)))
        for i in o.index:
            ss = spl.get(L.at[i, "ysym"])
            if ss is None or len(ss) == 0:
                continue
            after = ss[(ss.index > L.at[i, "date"]) & (ss > 0)]
            if len(after) == 0:
                continue
            fac = float(np.prod(after.values))
            cand = L.at[i, "price"] / fac
            if L.at[i, "Low"] * 0.98 <= cand <= L.at[i, "High"] * 1.02:
                L.at[i, "px"] = cand
                L.at[i, "split_fixed"] = True
    inrng = inr(L.px)
    out = has & ~inrng
    P(f"    以分割資料修正後回到範圍內 {int(L.split_fixed.sum())} 筆；仍在範圍外而剔除 {int(out.sum())} 筆；保留 {int(inrng.sum())} 筆")
    if L.split_fixed.sum():
        P("    修正列年別：" + ", ".join(f"{y}:{n}" for y, n in L[L.split_fixed].groupby('year').size().items()))
    if out.sum():
        o = L[out]
        P("    仍剔除列依代號（筆數；成交價/當日收盤 中位數）：" +
          ", ".join(f"{k}:{len(g)}（{(g.px / g.Close).median():.2f}）" for k, g in o.groupby("symbol")))
    strict = inrng & (L.px >= L.Low * 0.999) & (L.px <= L.High * 1.001)
    P(f"  其中落在嚴格 [Low, High]（容差 0.1%）內的有 {int(strict.sum())} 筆（{strict.sum()/max(inrng.sum(),1)*100:.1f}%）")
    L = L[inrng].copy()
    # 時區判斷
    P("\n  exec_time 時區判斷")
    T = L[L.exec_time.fillna("") != ""].copy()
    tt = pd.to_datetime(T.exec_time)
    T["mod"] = tt.dt.hour * 60 + tt.dt.minute + tt.dt.second / 60
    P(f"    有 exec_time 且通過價位檢查：{len(T)} 筆；時間範圍 {int(T['mod'].min())//60:02d}:{int(T['mod'].min())%60:02d} → {int(T['mod'].max())//60:02d}:{int(T['mod'].max())%60:02d}")
    hist = T.groupby((T["mod"] // 30) * 30).size()
    P("    以 30 分鐘為格的筆數（掛鐘時間）：" + ", ".join(f"{int(k)//60:02d}:{int(k)%60:02d}={v}" for k, v in hist.items()))
    rows = []
    best = (-1, 0)
    for k in range(-6, 15):
        lo_, hi_ = 570 + k * 60, 960 + k * 60
        fr = ((T["mod"] >= lo_) & (T["mod"] < hi_)).mean()
        rows.append([f"{k:+d}h", f"{(lo_//60)%24:02d}:{lo_%60:02d}-{(hi_//60)%24:02d}:{hi_%60:02d}", f(fr, 1, pct=True)])
        if fr > best[0] + 1e-9 or (abs(fr - best[0]) < 1e-9 and abs(k) < abs(best[1])):
            best = (fr, k)
    P("    假設掛鐘 = 美東 + k 小時，落在常規盤 (美東 9:30–16:00) 內的比例：")
    table(["k", "對應掛鐘窗", "落在窗內%"], rows, indent="      ")
    off = best[1]
    P(f"    → 落在窗內比例最高的是 k = {off:+d}h（{best[0]*100:.1f}%）。")
    T["et"] = T["mod"] - off * 60

    def bpd(a, b):
        return (a / b - 1) * 1e4
    T["d_open"] = bpd(T.px, T.Open).abs()
    T["d_close"] = bpd(T.px, T.Close).abs()
    m_open = (T.et >= 570) & (T.et < 575)
    m_mid = (T.et >= 660) & (T.et < 900)
    m_close = (T.et >= 945) & (T.et < 960)
    P(f"    價位佐證（假設 k = {off:+d}h）：開盤後 5 分鐘內 {int(m_open.sum())} 筆，成交價對當日開盤 |差| 中位 {T.loc[m_open,'d_open'].median():.1f}bp；"
      f"11:00–15:00 {int(m_mid.sum())} 筆，對開盤 |差| 中位 {T.loc[m_mid,'d_open'].median():.1f}bp；"
      f"收盤前 15 分鐘 {int(m_close.sum())} 筆，對收盤 |差| 中位 {T.loc[m_close,'d_close'].median():.1f}bp、中段對收盤 {T.loc[m_mid,'d_close'].median():.1f}bp。")
    L["et"] = np.nan
    L.loc[T.index, "et"] = T["et"]

    def sess(x):
        if pd.isna(x):
            return None
        if 570 <= x < 600:
            return "開盤後30分"
        if 600 <= x < 930:
            return "中段"
        if 930 <= x <= 960:
            return "收盤前30分"
        return "盤前盤後"
    L["session"] = L["et"].map(sess)

    # 差 bp（正 = 這筆成交比對照時點好）
    buy = L.side == "BOUGHT"
    for nm, col in [("開盤", "Open"), ("收盤", "Close"), ("次日開盤", "nextOpen")]:
        L[nm] = np.where(buy, L[col] / L.px - 1, L.px / L[col] - 1) * 1e4
    L["atfill"] = (L.px / L.Open - 1) * 1e4  # 成交當下相對當日開盤（不分買賣方向）
    pxadj = L.px * L.fac
    for h in (5, 20):  # 正 = 這筆成交比 h 個交易日後收盤好
        L[f"後{h}日收盤"] = np.where(buy, L[f"aC{h}"] / pxadj - 1, pxadj / L[f"aC{h}"] - 1) * 1e4
    L["origin"] = L["origin"].fillna("None")
    L["exec_via"] = L["exec_via"].fillna("None")

    cic = {"n": 0, "ex": 0}

    def grp(mask, title, ref):
        rows = []
        for lab, m in mask:
            g = L[m & L[ref].notna()]
            if len(g) == 0:
                rows.append([lab, 0, "-", "-", "-", "-", "-", "-", "-", "-"])
                continue
            v = g[ref].values
            w = g.notional.values
            wm = (v * w).sum() / w.sum()
            (wl, wh), (el, eh) = cluster_ci(v, w, g.ym.values, rng)
            for lo_, hi_ in ((wl, wh), (el, eh)):
                if not (np.isnan(lo_) or np.isnan(hi_)):
                    cic["n"] += 1
                    cic["ex"] += int(lo_ > 0 or hi_ < 0)
            rows.append([lab, len(g), f(wm, 1, sign=True), f(v.mean(), 1, sign=True), f(np.median(v), 1, sign=True),
                         f(wl, 1, sign=True), f(wh, 1, sign=True), f(el, 1, sign=True), f(eh, 1, sign=True),
                         f(np.nanmedian(g.atfill.values), 1, sign=True)])
        P(f"\n  {title}（對照 {ref}；正數 = 這筆成交比對照時點好；n = 有該對照價的筆數；最後一欄 = 成交當下相對當日開盤的中位數）")
        if ref == "開盤":
            P("    ⚠ 成交是盤中才決定的，開盤時沒有這個資訊；這一欄是選擇效果，不是可得的成交價。")
        table(["組", "n", "金額加權bp", "等權bp", "中位bp", "加權CI低", "加權CI高", "等權CI低", "等權CI高", "成交vs開盤中位bp"], rows, indent="    ")

    EXEC_NOTE = ("    ⚠ exec_via 標籤的限制：在掛單登記（order-registry）自 2026-07 下旬才有，之前的成交不可能標成 gtc-ladder；"
                 "manual-app 幾乎全是「6 分鐘內 3 檔以上成交」推出來的，不代表誰決定（誰決定看 origin）。")
    for ref in ["開盤", "收盤", "次日開盤"]:
        masks = []
        for side, sm in [("買", buy), ("賣", ~buy)]:
            for y in [2023, 2024, 2025, 2026]:
                masks.append((f"{side} {y}", sm & (L.year == y)))
        grp(masks, "買／賣 × 年份", ref)
    for ref in ["開盤", "收盤", "次日開盤"]:
        for dim in ["origin", "exec_via", "session"]:
            vals = [v for v in L.loc[L.year == 2026, dim].dropna().unique()]
            order_s = ["開盤後30分", "中段", "收盤前30分", "盤前盤後"]
            vals = [v for v in order_s if v in vals] if dim == "session" else sorted(vals)
            windows = [("", L.year == 2026)]
            if dim == "exec_via":
                windows += [(" 1–7月", (L.year == 2026) & (L.month <= 7)), (" 8–12月", (L.year == 2026) & (L.month >= 8))]
            for wlab, wm_ in windows:
                masks = []
                for side, sm in [("買", buy), ("賣", ~buy)]:
                    for v in vals:
                        masks.append((f"{side} 2026{wlab} {dim}={v}", sm & wm_ & (L[dim] == v)))
                if dim == "exec_via":
                    P("")
                    P(EXEC_NOTE)
                grp(masks, f"2026{wlab} 依 {dim}", ref)
    P(f"\n  本段（D-3 上面各表）共印 {cic['n']} 個 95% 區間（加權與等權各算一個），其中 {cic['ex']} 個不含 0；"
      f"若完全沒有效果，預期約 {cic['n'] * 0.05:.1f} 個不含 0。各表是同一批成交的重複切法，彼此不獨立；"
      "對照開盤的格子另有選擇效果，天生容易不含 0。")

    # ---------------- 手動賣單（exec_via=manual-app）細看
    P("\n  D-3 細看：2026 年 exec_via=manual-app 的賣單（對照 次日開盤；正 = 賣得比次日開盤高）")
    s26 = L[(L.year == 2026) & ~buy]
    man = s26[(s26.exec_via == "manual-app") & s26["次日開盤"].notna()].copy()

    def wmean(g, col):
        g = g[g[col].notna()]
        return (g[col] * g.notional).sum() / g.notional.sum() if len(g) else np.nan

    if len(man):
        Wt = man.notional.sum()
        man["contrib"] = man["次日開盤"] * man.notional / Wt
        tot = man.contrib.sum()
        P(f"    全部 n={len(man)}：金額加權 {wmean(man, '次日開盤'):+.1f}bp、等權 {man['次日開盤'].mean():+.1f}bp、中位 {man['次日開盤'].median():+.1f}bp")
        o = man.sort_values("contrib")
        rows = []
        for k in [1, 3, 5, 10]:
            r_ = o.iloc[k:]
            rows.append([f"去掉最差 {k} 筆", len(r_), f(wmean(r_, '次日開盤'), 1, sign=True), f(r_['次日開盤'].mean(), 1, sign=True),
                         f(r_['次日開盤'].median(), 1, sign=True)])
        bym = man.groupby("ym").agg(n=("次日開盤", "size"), contrib=("contrib", "sum"))
        bym["wmean"] = man.groupby("ym").apply(lambda g: wmean(g, "次日開盤"))
        worst_m = (bym.contrib * np.sign(tot)).idxmax()
        r_ = man[man.ym != worst_m]
        rows.append([f"去掉占比最大的月份（{worst_m}，占 {bym.contrib[worst_m]/tot*100:.0f}%）", len(r_),
                     f(wmean(r_, '次日開盤'), 1, sign=True), f(r_['次日開盤'].mean(), 1, sign=True), f(r_['次日開盤'].median(), 1, sign=True)])
        table(["版本", "n", "金額加權bp", "等權bp", "中位bp"], rows, indent="    ")
        P("    依月份（貢獻 = 該月對全組金額加權平均的貢獻 bp，合計 = 全組加權平均）：")
        table(["月份", "n", "該月加權bp", "貢獻bp"],
              [[ym, int(rw.n), f(rw.wmean, 1, sign=True), f(rw.contrib, 1, sign=True)] for ym, rw in bym.iterrows()], indent="      ")
        P(f"    月份個數：加權平均為負 {int((bym.wmean < 0).sum())} 個月、為正 {int((bym.wmean > 0).sum())} 個月")

        # 拆解
        P("\n    拆解：對次日開盤 ≈ 對當日收盤 −（當晚隔夜：次日開盤/當日收盤 − 1）（對數近似）")
        rows = []
        grp_defs = [("exec_via=manual-app", s26.exec_via == "manual-app"), ("exec_via=gtc-ladder", s26.exec_via == "gtc-ladder"),
                    ("origin=system", s26.origin == "system"), ("origin=user", s26.origin == "user")]
        for lab, m in grp_defs:
            g = s26[m & s26["次日開盤"].notna()].copy()
            if len(g) == 0:
                continue
            g["ov"] = (g.nextOpen / g.Close - 1) * 1e4
            g["tick_on"] = g.ysym.map(lambda t: D[t].loc["2026-01-01":LAST_DAY].on.mean() * 1e4)
            rows.append([lab, len(g), f(wmean(g, '次日開盤'), 1, sign=True), f(wmean(g, '收盤'), 1, sign=True),
                         f(wmean(g, 'ov'), 1, sign=True), f(g.ov.mean(), 1, sign=True), f(g.tick_on.mean(), 1, sign=True)])
        table(["組（2026 賣）", "n", "對次日開盤加權", "對收盤加權", "當晚隔夜加權", "當晚隔夜等權", "同批代號2026日均隔夜(逐筆平均)"], rows, indent="      ")

        # 之後 5／20 日
        P("\n    成交價對 h 個交易日後收盤（還原口徑；正 = 賣得比之後收盤高）。扣基準 = 加上該股 2026 年任一天起算 h 日平均漲幅（正 = 賣後跑輸自己的平均）")
        rows = []
        for h in (5, 20):
            col = f"後{h}日收盤"
            base = {}
            for t in s26.ysym.unique():
                d = D[t]
                base[t] = (d.adjC.shift(-h) / d.adjC - 1).loc["2026-01-01":LAST_DAY].mean() * 1e4
            for lab, m in grp_defs:
                g = s26[m & s26[col].notna()].copy()
                if len(g) == 0:
                    continue
                g["ex"] = g[col] + g.ysym.map(base)
                rows.append([f"{h}日", lab, len(g), f(wmean(g, col), 1, sign=True), f(g[col].mean(), 1, sign=True), f(g[col].median(), 1, sign=True),
                             f(wmean(g, 'ex'), 1, sign=True), f(g.ex.mean(), 1, sign=True), f(g.ex.median(), 1, sign=True)])
        table(["h", "組（2026 賣）", "n", "原始加權", "原始等權", "原始中位", "扣基準加權", "扣基準等權", "扣基準中位"], rows, indent="      ")

        # 置換檢定
        P("\n    置換檢定：2026 賣單（有次日開盤）在同一成交月份內打亂 exec_via 標籤 5,000 次，統計量 = manual-app − 其他（對次日開盤），雙尾 p")
        S = s26[s26["次日開盤"].notna()].copy()
        S["lab"] = (S.exec_via == "manual-app")
        prng = np.random.default_rng(SEED + 11)
        rows = []
        for unit in ["筆", "日"]:
            if unit == "筆":
                U = pd.DataFrame({"ym": S.ym.values, "lab": S.lab.values, "sw": (S["次日開盤"] * S.notional).values,
                                  "w": S.notional.values, "sx": S["次日開盤"].values, "n": 1.0})
            else:
                S["blk"] = S.date.dt.strftime("%Y-%m-%d") + "_" + S.lab.astype(str)
                gb = S.groupby("blk")
                U = pd.DataFrame({"ym": gb.ym.first(), "lab": gb.lab.first(),
                                  "sw": gb.apply(lambda g: (g["次日開盤"] * g.notional).sum()),
                                  "w": gb.notional.sum(), "sx": gb["次日開盤"].sum(), "n": gb.size().astype(float)})
            lab = U.lab.values.astype(bool)
            sw, w_, sx, n_ = U.sw.values, U.w.values, U.sx.values, U.n.values
            grps = [np.where(U.ym.values == m)[0] for m in np.unique(U.ym.values)]
            for kind in ["加權", "等權"]:
                def st(l):
                    if kind == "加權":
                        return sw[l].sum() / w_[l].sum() - sw[~l].sum() / w_[~l].sum()
                    return sx[l].sum() / n_[l].sum() - sx[~l].sum() / n_[~l].sum()
                obs = st(lab)
                c = 0
                for _ in range(5000):
                    l = lab.copy()
                    for g in grps:
                        l[g] = prng.permutation(lab[g])
                    if abs(st(l)) >= abs(obs):
                        c += 1
                rows.append([f"以{unit}為單位", kind, len(U), int(lab.sum()), f(obs, 1, sign=True), f((c + 1) / 5001, 4)])
        table(["單位", "平均", "單位數", "manual單位數", "差bp", "p"], rows, indent="      ")
        both = S.groupby("ym").lab.agg(lambda x: x.any() and (~x).any())
        P(f"      兩種標籤都有的月份：{','.join(m for m, v in both.items() if v)}（其餘月份打亂不改變任何東西）")

    # ---------------- SMH 當月漲跌
    P("\n  2023–2026 賣出對次日開盤，依「當月 SMH 報酬」正負分組（月報酬 = SMH 還原收盤月底對月底）")
    sm = D["SMH"].adjC.resample("ME").last().pct_change()
    sm.index = sm.index.strftime("%Y-%m")
    SL = L[~buy & L["次日開盤"].notna()].copy()
    SL["smh_m"] = SL.ym.map(sm)
    rows = []
    for lab, m in [(str(y), SL.year == y) for y in [2023, 2024, 2025, 2026]] + [("2023–2025", SL.year <= 2025), ("2023–2026", SL.year <= 2026),
                                                                              ("2026 manual-app", (SL.year == 2026) & (SL.exec_via == "manual-app"))]:
        row = [lab]
        for mm in [SL.smh_m > 0, SL.smh_m <= 0]:
            g = SL[m & mm]
            row += [len(g), f(wmean(g, '次日開盤'), 1, sign=True), f(g['次日開盤'].mean(), 1, sign=True) if len(g) else "-",
                    f(g['次日開盤'].median(), 1, sign=True) if len(g) else "-"]
        rows.append(row)
    table(["賣出", "SMH漲月n", "加權bp", "等權bp", "中位bp", "SMH跌月n", "加權bp", "等權bp", "中位bp"], rows, indent="    ")
    P("    2026 各月 SMH 報酬：" + ", ".join(f"{k[5:]}:{v*100:+.1f}%" for k, v in sm.loc["2026-01":"2026-12"].items()))

    # 反事實（只報 bp 與筆數）
    P("\n  反事實（2026 年）：假設改在對照時點以對照價成交（不考慮限價能否成交、流動性）。只列決定之後才發生的時點；")
    P("  「改在當日開盤」用了開盤時還沒有的資訊，不列。bp = Σ 名目 × (買：(成交價−對照價)/成交價；賣：(對照價−成交價)/成交價) ÷ 該組名目 × 1e4；正 = 反事實較好。")
    rows = []
    c26 = L[L.year == 2026]
    for lab, side_m, ref in [("買進改在當日收盤", c26.side == "BOUGHT", "Close"), ("賣出改在當日收盤", c26.side == "SOLD", "Close"),
                             ("賣出改在次日開盤", c26.side == "SOLD", "nextOpen")]:
        g = c26[side_m & c26[ref].notna()]
        sgn = np.where(g.side == "BOUGHT", g.px - g[ref], g[ref] - g.px)
        bp = (g.notional * sgn / g.px).sum() / g.notional.sum() * 1e4
        rows.append([lab, len(g), f(bp, 1, sign=True)])
    table(["情境", "筆數", "佔該組成交金額bp"], rows, indent="    ")
    P(f"  2026 年保留筆數 {len(c26)}（買 {int((c26.side=='BOUGHT').sum())}／賣 {int((c26.side=='SOLD').sum())}）。")


if __name__ == "__main__":
    main()
