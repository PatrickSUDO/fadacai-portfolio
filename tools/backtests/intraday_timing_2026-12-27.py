#!/usr/bin/env python3
"""intraday_timing_2026-12-27.py — 用小時線看「一天之內哪個時點成交比較好」。
（2026-12-27 用戶「繼續研究找出最好的交易時間點，看能不能改」；前一支 overnight_intraday_2026-12-27.py 用日線
只能比開盤與收盤兩個時點，結論是兩點沒有可靠差別；這支補上一天之內的各個時點。）

系統現在的成交時點（要檢驗的就是這些）：
  收盤前那一輪（美東 15:40–15:58）：防守賣單用貼近市價的當日限價單，在收盤前成交；
  收盤後那一輪（16:15–19:00）：掛隔日生效的限價單 → 實際在隔天開盤成交；
  早上簡報（美東約 11:00）：買單（撿回起手倉、加碼）用當下即時價掛限價單；
  停泊 ETF（VOO）的買賣：沒有固定時點。
帳戶限制：只做多、不開槓桿、零佣金、不做一個月內的來回——所以只研究「本來就要做的單在哪個時點成交」，不研究日內來回策略。

問題（各段）：
  A 一天之內的平均路徑：各時點相對 09:30、相對前日收盤的平均報酬；每小時段報酬；當日最高／最低價落在哪一小時；每小時振幅。
  B 買單（決定在開盤前已做好）：改在 10:30…16:00、次日 09:30 買，平均便宜多少 bp；條件版 = 跳空向上／向下、前一日大漲。
  C 賣單（決定在前一日收盤已做好；對應收盤後那一輪）：前日大跌的股票，隔日 09:30 賣 vs 改在隔日其他時點、再隔日開盤。
  D 賣單（盤中正在破位；對應收盤前那一輪）：15:30 已跌超過 3% 的股票，15:30 賣 vs 16:00、次日各時點。
  E 第一個小時預告後面嗎（開盤第一小時、最後半小時、跳空）。
  F 開盤後一小時的細節（5 分鐘線，約 60 日，只當描述）。
  G 帳本裡有成交時間的單，若等到後面某時點才成交會差多少 bp（只印 bp／筆數）。
  多重比較：B、C、D 所有「條件 × 替代時點」的全期格子彙成一張表（雙尾 p、BH q、事前門檻只標記）。

做法：
- 資料：yfinance interval="1h"、period="730d"、prepost=False（約 2024-01-30 起，每天 7 根：09:30…15:30，最後一根 30 分鐘）；
  interval="5m"、period="60d"（A-4 拆解、F 段）；日線 auto_adjust=False（Open／Close／Adj Close）。EODHD 盤中無權限（403）不用。
  較長樣本（檢定力對照、洗盤日、C 跳空子條件的日線版）用日線 2010→：快取 data/intraday_timing_2026-12-27_daily_long.pkl，
  不存在時先從前一支腳本的快取 data/overnight_intraday_2026-12-27_prices.pkl 取，再不足才下載。
- 時點（都是該日價格）：T0930 = 第一根 Open；T1030…T1530 = 對應那根的 Open；T1600 = 最後一根 Close。
  半天交易日（資料中最後一根早於 15:30 者）：實測 yfinance 的半天日少了 12:30–13:00 那根，取不到 13:00 收盤價，這些日子整日剔除。
  資料殘缺日（全部檔都只有 1–2 根）同樣整日剔除。
  T1600 = 最後一根小時線的 Close；實測與日線正式收盤的差中位數約 2bp、>0.3% 的檔日約 0.2%，改用日線 Close 對主要格子影響 ≤1bp。
- 還原口徑：日內比值用小時線（原始價）；跨日比值 = 日線 adjO_t / adjC_{t−1}（除息落在隔夜）串接兩端的小時線日內比值：
  第 t 日時點 x 到第 t+1 日時點 y 的對數報酬 = ln(T1600_t/T_x,t) + ln(adjO_{t+1}/adjC_t) + ln(T_y,t+1/T0930_{t+1})。
  目標時點是次日／再隔日 09:30 時，最後一項為 0，只用日線 adjO，不要求目標日的小時線有效（否則會依目標日的資料品質——多為大跳空日——篩掉事件）。
- 計量口徑：
  買單（B 段、G 段買單）= 1 − 替代價 ÷ 基準價（正 = 替代時點較便宜）。不用倒數「基準價 ÷ 替代價 − 1」：那是「同樣的錢多買幾股」的比率，
  即使價格沒有任何可預測的走勢，平均值也會被窗口內的變異數推高（凸性），日內約 4–9bp、跨一天約 15–20bp，會讓替代時點看起來較便宜。
  固定金額買進時，兩個時點買到的部位在之後同一時點的價值差，期望值正好是 −(替代價 ÷ 基準價 − 1)。
  賣單（C、D 段、G 段賣單）= 替代價 ÷ 基準價 − 1（同樣股數賣出的金額差，本來就是正確口徑）。
- 資料健全性（先印）：小時線第一根 Open 對日線 Open、最後一根 Close 對日線 Close 的相對差，中位數與 |差|>0.3% 的日數比例；
  任一端 |差|>1% 的「檔日」剔除；日內任一根對前一根 |跳空|>40% 的檔日剔除（未做分割調整的徵兆）。
  實測被剔除的幾乎都在開盤端（小時線首筆成交與日線正式開盤價不同），多為個股大跳空日；剔除拆解與這些檔日的隔夜／盤中幅度另印。
- 統計單位一律是「日」：先算每日橫斷面等權平均（宇宙、ETF 各一），再對日序列做 10 日移動區塊重抽 20,000 次（95% 區間；樣本 <40 日時區塊縮為 N//4），另報 Newey–West（lag 5）t。
  條件版：每日先對當日符合條件的個股取平均，只有「有事件的日子」進序列（事件日等權）；區塊在這條壓縮後的日序列上取。
  另列「按事件數加權」= 全期事件報酬總和 ÷ 事件數（區間以日區塊重抽比率）。亂數固定 seed。
  「扣非事件股」= 減去當日非事件宇宙個股同一段報酬的等權平均（至少 5 檔）；原口徑（減去含事件股的全宇宙等權）另列一欄，
  兩者關係為 原口徑 ≈ (1 − f) ×（事件股 − 非事件股），f = 當日事件股占宇宙有效檔數的比例（各條件印出 f 的事件日平均）。
- 分年：2024（自 01-30）、2025、2026（到 12-24），另給全期。
- 宇宙：trend_switch_ema_macd_2026-11-16.py 的 HOLD+CAND+EXTRA（ast 解析）加 research/roster.json 各桶，有倖存者偏差（今天看得到的名單）。
- 多重比較格子（B、C、D，不含洗盤日附表）：雙尾 p 兩種——重抽 p = 2·min(P(重抽均值 ≤ 0), P(≥ 0))（+1 平滑，20,000 次下限約 0.0001）、
  常態近似 p（全期平均 ÷ 重抽標準誤）；BH 以重抽 p 計。
  事前門檻（只標記不下結論）：全期平均 ≥ 10bp、全期區間不含 0、三個年度同號、至少兩個年度區間不含 0、ETF 等權同號
  （條件版格子的 ETF 欄 = 同一條件套在五檔 ETF 上；事件日 <10 日視為 n/a 不通過）。
- 檢定力：八成檢定力（雙尾 5%）的最小效果 = 2.80 × 重抽標準誤（只看全期區間）；通過整套事前門檻（不含 ETF 條件）所需效果以常態近似、
  各年獨立計算。陽性對照 = 隔夜（前日收盤 → T0930），走同一套流程與門檻；並以日線 2010→ 的對應版本當較長樣本。
- 洗盤日：照系統規則（tools/auto_exec.py 的 washout 確認；基準 = tools/trade_ledger.py 的 SEMI_AI 名單對 SMH、其餘對 SPY）用日線 2010→ 重算。
  事件 = 個股收盤對收盤 ≤ −3%（代理「收盤破線」）且自身基準當日 ≤ −2%；比較「觸發當日收盤賣」與「第一個基準 > −2% 的收盤才賣」（10 個交易日內），
  未扣與扣自身基準同一段。小時線的舊定義（一律用 SMH）降為附表、不進多重比較。
- G 段帳本衍生數字只出現在輸出檔，只印 bp／筆數／比例；本腳本不內嵌任何成交、持股、金額。G 段未做多重比較控制、筆數小，只當描述。

用法：
  python3 tools/backtests/intraday_timing_2026-12-27.py            # 價格快取在 data/，不存在才下載
  python3 tools/backtests/intraday_timing_2026-12-27.py --refresh  # 強制重抓價格
輸出同時寫 tools/backtests/data/intraday_timing_2026-12-27.out.txt（gitignore）。

首跑結論（2026-12-27；Sonnet 首版 → Opus 複驗抓到 5 個錯並修正後重跑）：
- 沒有找到值得改的成交時點。能下的結論是「同一天之內各時點的差別若存在，大概在 10bp 以內，這 2.9 年的小時線分不出來」，不是「確定沒有」。
- 買單（開盤前已決定）：10:30／11:30／16:00 相對開盤買 +1.9／+2.0／−3.3bp，區間全含 0；跳空向上、向下、前日大漲後也一樣。
  唯一顯著的是拖到隔天開盤才買：貴 20.5bp [−34.4, −5.5]，三年同號——就是一天的漂移。決定要買就不要拖；早上簡報約 11:00 下單不必動。
- 賣單（前日跌 ≥3%、隔日開盤賣為基準）：隔日各時點 −9～+3bp，區間含 0；再等一天未扣 +35bp，扣掉同日沒事的個股後 +7.8bp [−19, +33]。
  收盤前已跌 ≥3% 時，15:30 賣對比當日收盤 +1.6bp、對比次日開盤 +2.4bp（扣非事件股），區間含 0。收盤前那一輪與收盤後那一輪都不必動。
- 100 格裡唯一過整套事前門檻的是「前日跌 ≥3% 且隔日再跳空向下 ≥1% → 不在那個開盤賣、再等一天」：未扣 +89bp [+25, +149]、
  扣非事件股 +62bp [+8, +112]，日線 2010→ +32bp [+10, +54]。但多重比較 q 0.36、去掉最大 10 個事件日剩 +9bp、2017–23 那段是 +9bp（區間含 0）、
  名單有倖存者偏差（偏向跌後反彈）。而且系統已經是這樣做的：收盤後掛的賣單限價 = 前收 ×0.997，隔天跳空向下 ≥1% 時根本不會成交。不需要新增規則。
- 波動才是一天之內真正不同的東西：最低價 54%、最高價 52% 落在第一小時，但依各小時振幅做隨機模擬也是 50%——純粹是波動集中在開盤，
  不代表可預測。第一小時中位振幅 255bp（之後 80–130bp）；去掉前 10 分鐘後仍是下一小時的 1.5 倍。
- 第一小時不預告其餘時段（最高組減最低組 −8.4bp，區間含 0）。
- 洗盤確認規則照系統實際定義用日線 2010→ 重算：等到非洗盤收盤再賣未扣 +39.9bp [+2.6, +76.2]，扣自身基準 +3.8bp [−9.7, +16.2]——
  賺到的是大盤反彈不是個股效果；沒有害處，不動。
- 檢定力：我事前訂的門檻太嚴。已知存在的隔夜效果（宇宙 +16.2bp [+5.8, +26.1]）在同一套門檻下也不通過（卡在「至少兩個年度區間不含 0」）；
  真效果要 17–47bp 才有八成機率通過。日線 2010→ 的「收盤買對開盤買」是 −3.9bp [−7.8, +0.2]。
- 帳本（只當描述、未做多重比較）：用戶自己決定的買單若等到次日收盤便宜約 147bp（39 筆、前 3 個成交日占 52%）——像追價後一天多的回落，
  與 R40（急漲不追）同方向，樣本太小不另立規則。
- 裁決：成交時點不改、不登影子。限制：EODHD 盤中資料無權限，yfinance 小時線只有約 730 個交易日。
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
OUT = os.path.join(DATA, "intraday_timing_2026-12-27.out.txt")
C_H = os.path.join(DATA, "intraday_timing_2026-12-27_hourly.pkl")
C_5 = os.path.join(DATA, "intraday_timing_2026-12-27_5m.pkl")
C_D = os.path.join(DATA, "intraday_timing_2026-12-27_daily.pkl")
C_S = os.path.join(DATA, "intraday_timing_2026-12-27_splits.pkl")
C_DL = os.path.join(DATA, "intraday_timing_2026-12-27_daily_long.pkl")
C_DL_SEED = os.path.join(DATA, "overnight_intraday_2026-12-27_prices.pkl")
SRC_UNIVERSE = os.path.join(HERE, "trend_switch_ema_macd_2026-11-16.py")
ROSTER = os.path.join(REPO, "research", "roster.json")
LEDGER = os.path.join(REPO, "research", "trade-ledger.jsonl")
TRADE_LEDGER_PY = os.path.join(REPO, "tools", "trade_ledger.py")
LONG_START = "2010-01-01"

ETFS = ["SPY", "QQQ", "SMH", "IGV", "IWM"]
EXTRA_ETF = ["VOO"]
DAILY_START = "2023-12-01"
DAILY_END = "2026-12-28"
TP = ["0930", "1030", "1130", "1230", "1330", "1430", "1530", "1600"]
TPL = ["09:30", "10:30", "11:30", "12:30", "13:30", "14:30", "15:30", "16:00"]
SEG = ["09:30-10:30", "10:30-11:30", "11:30-12:30", "12:30-13:30", "13:30-14:30", "14:30-15:30", "15:30-16:00"]
BAR_DUR = np.array([1, 1, 1, 1, 1, 1, 0.5])
PERIODS = [("全期", 2000, 2100), ("2024", 2024, 2024), ("2025", 2025, 2025), ("2026", 2026, 2026)]
BLOCK = 10
NBOOT = 20000
CHUNK = 2000
NSIM = 20000
SEED = 20261227
MIN_NONEV = 5
Z80 = 1.959964 + 0.841621
DROP_THRESH = 0.01
HEALTH_THRESH = 0.003
JUMP_THRESH = 0.40
MIN_UNI = 10
MIN_ETF = 3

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


def fnum(x, d=1, sign=True):
    if x is None or (isinstance(x, (float, np.floating)) and (np.isnan(x) or np.isinf(x))):
        return "-"
    return f"{x:+.{d}f}" if sign else f"{x:.{d}f}"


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


def yf_sym(s):
    return s.replace(".", "-")


# ------------------------------------------------------------------ 資料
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
    excl = set(ETFS + EXTRA_ETF + ro.get("cash_equivalents", []) + ro.get("benchmark_parking", []))
    uni = []
    for s in base + rost:
        if s not in uni and s not in excl:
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


def _extract(raw, t, multi):
    try:
        df = raw[t] if multi else raw
        df = df.dropna(how="all")
        return df
    except Exception:
        return None


def dl(tickers, cachepath, refresh, label, **kw):
    import yfinance as yf
    cache = {}
    if os.path.exists(cachepath) and not refresh:
        cache = pickle.load(open(cachepath, "rb"))
    need = [t for t in tickers if t not in cache or len(cache[t]) == 0]
    if need:
        P(f"[資料] {label}：下載 {len(need)} 檔 ...")
        for i in range(0, len(need), 15):
            chunk = need[i:i + 15]
            raw = None
            try:
                raw = yf.download(chunk, group_by="ticker", progress=False, threads=True, auto_adjust=False, **kw)
            except Exception as e:
                P(f"  批次失敗 {e}")
            multi = raw is not None and isinstance(raw.columns, pd.MultiIndex)
            for t in chunk:
                df = _extract(raw, t, multi) if raw is not None else None
                if df is None or len(df) == 0:
                    # 逐檔重試；上市不滿 730 天的檔，yfinance 的 730d 會整個失敗，改用較短的 period 補抓
                    tries = [kw]
                    if "period" in kw and kw.get("interval") == "1h":
                        tries += [dict(kw, period=p_) for p_ in ("600d", "365d", "180d", "60d")]
                    for kw2 in tries:
                        try:
                            d1 = yf.download(t, progress=False, auto_adjust=False, **kw2)
                            if isinstance(d1.columns, pd.MultiIndex):
                                d1.columns = d1.columns.get_level_values(0)
                            d1 = d1.dropna(how="all")
                            if len(d1):
                                df = d1
                                if kw2 is not kw:
                                    P(f"  {t}: period={kw2['period']}（較短，上市不滿窗口）")
                                break
                        except Exception:
                            pass
                        time.sleep(0.5)
                cache[t] = df if df is not None and len(df) else pd.DataFrame()
            time.sleep(0.5)
        pickle.dump(cache, open(cachepath, "wb"))
    return cache


def daily_frame(raw):
    df = raw[["Open", "Close", "Adj Close"]].copy()
    df.index = pd.to_datetime(df.index)
    if getattr(df.index, "tz", None) is not None:
        df.index = df.index.tz_localize(None)
    df.index = df.index.normalize()
    df = df[~df.index.duplicated()].sort_index()
    df = df.dropna(subset=["Close", "Adj Close"])
    df = df[(df["Close"] > 0) & (df["Adj Close"] > 0)]
    fac = df["Adj Close"] / df["Close"]
    out = pd.DataFrame(index=df.index)
    out["Open"] = df["Open"].where(df["Open"] > 0)
    out["Close"] = df["Close"]
    out["adjO"] = out["Open"] * fac
    out["adjC"] = df["Adj Close"]
    return out


# ------------------------------------------------------------------ 統計
def _block_idx(rng, N, b, B):
    nb = -(-N // b)
    starts = rng.integers(0, N - b + 1, size=(B, nb))
    return (starts[:, :, None] + np.arange(b)).reshape(B, -1)[:, :N]


def eff_block(N, block=BLOCK):
    """樣本太少時縮短區塊（N < 4×區塊 → 區塊 = N//4，至少 1），避免 N ≤ 區塊時只剩一種抽法、區間退化成一點。"""
    return max(1, min(block, N // 4))


def boot_means(x, rng, block=BLOCK, B=NBOOT):
    N = len(x)
    b = eff_block(N, block)
    out = np.empty(B)
    for s in range(0, B, CHUNK):
        k = min(CHUNK, B - s)
        out[s:s + k] = x[_block_idx(rng, N, b, k)].mean(1)
    return out


def Phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def p_two(bm):
    B = len(bm)
    a = (np.sum(bm <= 0) + 1) / (B + 1)
    b = (np.sum(bm >= 0) + 1) / (B + 1)
    return min(1.0, 2 * min(a, b))


def p_norm(m, se):
    if se is None or np.isnan(se) or se <= 0 or np.isnan(m):
        return np.nan
    return 2 * (1 - Phi(abs(m / se)))


def one_stat(x, rng, with_boot=True):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n == 0:
        return dict(n=0, m=np.nan, lo=np.nan, hi=np.nan, t=np.nan, p=np.nan, se=np.nan, pn=np.nan)
    m = x.mean() * 1e4
    if n < 5 or not with_boot:
        return dict(n=n, m=m, lo=np.nan, hi=np.nan, t=nw_t(x), p=np.nan, se=np.nan, pn=np.nan)
    bm = boot_means(x, rng) * 1e4
    lo, hi = np.percentile(bm, [2.5, 97.5])
    se = float(bm.std())
    return dict(n=n, m=m, lo=lo, hi=hi, t=nw_t(x), p=p_two(bm), se=se, pn=p_norm(m, se))


def period_stats(sr, rng, with_boot=True):
    out = {}
    yrs = sr.index.year
    for name, y0, y1 in PERIODS:
        x = sr[(yrs >= y0) & (yrs <= y1)].dropna().values
        out[name] = one_stat(x, rng, with_boot)
    return out


def cell_str(st, dec=1):
    if st is None or st["n"] == 0 or np.isnan(st["m"]):
        return "-"
    if np.isnan(st["lo"]):
        return f"{st['m']:+.{dec}f} [n={st['n']}]"
    return f"{st['m']:+.{dec}f} [{st['lo']:+.{dec}f},{st['hi']:+.{dec}f}]"


def ratio_boot(S, C, rng, block=BLOCK, B=NBOOT):
    """S、C：(N 日, K 組) 的每日總和與筆數；回傳 K 組比率 ΣS/ΣC 與 (K 組 + 末組減首組) 的 95% 區間。"""
    N, K = S.shape
    if N < 5 or C.sum() == 0:
        return None
    with np.errstate(invalid="ignore", divide="ignore"):
        m = S.sum(0) / C.sum(0)
    b = eff_block(N, block)
    mb = np.empty((B, K))
    for s in range(0, B, CHUNK):
        k = min(CHUNK, B - s)
        idx = _block_idx(rng, N, b, k)
        with np.errstate(invalid="ignore", divide="ignore"):
            mb[s:s + k] = S[idx].sum(1) / C[idx].sum(1)
    ci = np.nanpercentile(mb, [2.5, 97.5], axis=0)
    d = mb[:, K - 1] - mb[:, 0]
    dci = np.nanpercentile(d, [2.5, 97.5])
    return dict(m=m, lo=ci[0], hi=ci[1], n=C.sum(0), d=m[K - 1] - m[0], dlo=dci[0], dhi=dci[1], nd=N)


def gate_pass_prob(delta, sef, sey):
    """真效果 delta（bp）時通過事前門檻（不含 ETF 條件）的機率：常態近似，各年獨立。
    全期：平均 ≥ 10 且區間不含 0；年度：三年皆正、至少兩年區間不含 0。"""
    if np.isnan(sef) or any(np.isnan(s) for s in sey):
        return np.nan
    pf = Phi((delta - max(10.0, 1.959964 * sef)) / sef)
    A, Bp, Cp = [Phi(delta / s) for s in sey]
    a, b, c = [Phi(delta / s - 1.959964) for s in sey]
    py = a * b * Cp + a * c * Bp + b * c * A - 2 * a * b * c
    return pf * py


def delta_for(prob, sef, sey):
    for d in np.arange(0, 3000, 0.5):
        pp = gate_pass_prob(d, sef, sey)
        if np.isnan(pp):
            return np.nan
        if pp >= prob:
            return d
    return np.nan


def load_semi():
    try:
        tree = ast.parse(open(TRADE_LEDGER_PY, encoding="utf-8").read())
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "SEMI_AI":
                        return set(ast.literal_eval(node.value))
    except Exception:
        pass
    return None


def load_daily_long(syms, refresh):
    """日線 2010→：自己的快取 → 前一支腳本的快取 → 下載。"""
    cache = {}
    if os.path.exists(C_DL) and not refresh:
        cache = pickle.load(open(C_DL, "rb"))
    need = [s for s in syms if s not in cache or len(cache[s]) == 0]
    if need and os.path.exists(C_DL_SEED):
        seed = pickle.load(open(C_DL_SEED, "rb"))
        for s in need:
            if s in seed and len(seed[s]):
                cache[s] = seed[s]
        need = [s for s in syms if s not in cache or len(cache[s]) == 0]
    if need:
        pickle.dump(cache, open(C_DL, "wb"))
        cache = dl(syms, C_DL, False, "日線 2010→", start="2009-12-01", end=DAILY_END)
    else:
        pickle.dump(cache, open(C_DL, "wb"))
    return cache


def long_frame(raw):
    d = raw.copy()
    d.index = pd.to_datetime(d.index)
    if getattr(d.index, "tz", None) is not None:
        d.index = d.index.tz_localize(None)
    d.index = d.index.normalize()
    d = d[~d.index.duplicated()].sort_index().dropna(subset=["Close", "Adj Close"])
    d = d[(d["Close"] > 0) & (d["Adj Close"] > 0)]
    f = d["Adj Close"] / d["Close"]
    o = d["Open"].where((d["Open"] > 0) & (d["Open"] != d["Close"]))  # 壞 Open（≤0 或 = 收盤）設空
    return pd.DataFrame({"aO": o * f, "aC": d["Adj Close"]})


def arcsine_shares(dur):
    """無漂移、等波動布朗運動：最低（最高）點落在各段的理論比例（反正弦定律）。"""
    edges = np.r_[0, np.cumsum(dur)] / np.sum(dur)
    F = (2 / np.pi) * np.arcsin(np.sqrt(edges))
    return np.diff(F)


def sim_extreme_shares(var_per_bar, rng, nsim=NSIM):
    """各根小時線的變異數 ∝ var_per_bar（最後一根 30 分鐘），逐分鐘模擬 nsim 條無漂移路徑；回傳最低、最高點落在各根的比例。"""
    mins = [60] * 6 + [30]
    v = np.concatenate([np.full(m, var_per_bar[k] / m) for k, m in enumerate(mins)])
    bar_of_pt = np.concatenate([[0], np.repeat(np.arange(7), mins)])
    lo_c = np.zeros(7)
    hi_c = np.zeros(7)
    for s in range(0, nsim, CHUNK):
        k = min(CHUNK, nsim - s)
        inc = rng.standard_normal((k, len(v))) * np.sqrt(v)
        path = np.concatenate([np.zeros((k, 1)), np.cumsum(inc, 1)], 1)
        lo_c += np.bincount(bar_of_pt[np.argmin(path, 1)], minlength=7)
        hi_c += np.bincount(bar_of_pt[np.argmax(path, 1)], minlength=7)
    return lo_c / nsim, hi_c / nsim


# ------------------------------------------------------------------ 建面板
class Panels:
    pass


def build(H, DY, syms):
    """H：小時線 dict；DY：日線 dict。回傳 Panels。"""
    spy = H["SPY"].copy()
    loc = spy.index.tz_localize(None) if getattr(spy.index, "tz", None) is not None else spy.index
    cal = pd.DatetimeIndex(sorted(set(loc.normalize())))
    D = len(cal)
    N = len(syms)
    cal_prev = pd.Series(cal, index=cal).shift(1)
    OP = np.full((7, D, N), np.nan)
    HI = np.full((7, D, N), np.nan)
    LO = np.full((7, D, N), np.nan)
    CL = np.full((7, D, N), np.nan)
    dO = np.full((D, N), np.nan)
    dC = np.full((D, N), np.nan)
    dCp = np.full((D, N), np.nan)
    G = np.full((D, N), np.nan)
    CC = np.full((D, N), np.nan)
    have_h = np.zeros(N, bool)
    for j, s in enumerate(syms):
        h = H.get(s)
        if h is not None and len(h):
            h = h.dropna(subset=["Open", "Close"])
            ix = h.index.tz_localize(None) if getattr(h.index, "tz", None) is not None else h.index
            hh = ix.hour
            mm = ix.minute
            keep = (mm == 30) & (hh >= 9) & (hh <= 15)
            d = ix[keep].normalize()
            bi = (hh[keep] - 9).astype(int)
            di = cal.get_indexer(d)
            ok = di >= 0
            hk = h[keep]
            for arr, col in ((OP, "Open"), (HI, "High"), (LO, "Low"), (CL, "Close")):
                arr[bi[ok], di[ok], j] = hk[col].values[ok]
            have_h[j] = ok.any()
        dy = DY.get(s)
        if dy is not None and len(dy):
            prevd = pd.Series(dy.index, index=dy.index).shift(1)
            g = np.log(dy["adjO"] / dy["adjC"].shift(1))
            cc = dy["adjC"] / dy["adjC"].shift(1) - 1
            good_prev = np.array((prevd.reindex(cal) == cal_prev).values, dtype=bool)
            good_prev[0] = True
            g = g.reindex(cal).values.astype(float)
            cc = cc.reindex(cal).values.astype(float)
            g[~good_prev] = np.nan
            cc[~good_prev] = np.nan
            G[:, j] = g
            CC[:, j] = cc
            dO[:, j] = dy["Open"].reindex(cal).values
            dC[:, j] = dy["Close"].reindex(cal).values
            cp_ = dy["Close"].shift(1).reindex(cal).values.astype(float)
            cp_[~good_prev] = np.nan
            dCp[:, j] = cp_
    # 半天交易日：沒有任何（至少 20% 的）檔有第 7 根
    pres_any = (~np.isnan(CL)).any(0)  # (D,N)
    pres_last = ~np.isnan(CL[6])
    npres = pres_any.sum(1)
    nlast = pres_last.sum(1)
    # 每日所有檔中最後一根的最大位置：6 = 全日；2–3 = 半天（13:00 收，12:30 那根可能缺）；<2 = 資料殘缺日
    lastidx = np.where(pres_any.any(1), (6 - np.argmax((~np.isnan(CL)).any(2)[::-1], axis=0)), -1)
    half = (npres >= 10) & (nlast <= 0.2 * np.maximum(npres, 1)) & (lastidx >= 2) & (lastidx <= 3)
    broken = (npres >= 10) & (nlast <= 0.2 * np.maximum(npres, 1)) & (lastidx < 2)
    PX = np.full((8, D, N), np.nan)
    for i in range(7):
        PX[i] = OP[i]
    PX[7] = np.where(half[:, None], CL[3], CL[6])
    for i in (4, 5, 6):
        PX[i][half, :] = np.nan
        HI[i][half, :] = np.nan
        LO[i][half, :] = np.nan
        OP[i][half, :] = np.nan
        CL[i][half, :] = np.nan
    p = Panels()
    p.cal, p.syms, p.half, p.broken = cal, syms, half, broken
    p.PX_raw, p.OP, p.HI, p.LO, p.CL = PX.copy(), OP, HI, LO, CL
    p.dO, p.dC, p.dC_prev, p.Graw, p.CCraw = dO, dC, dCp, G, CC
    return p


def health(p, uni, etf):
    """檢查並剔除；回傳報告所需的資料。"""
    syms = p.syms
    PX = p.PX_raw
    relO = PX[0] / p.dO - 1
    relC = PX[7] / p.dC - 1
    # 日內跳空檢查
    jump = np.zeros(relO.shape, bool)
    for k in range(1, 7):
        with np.errstate(invalid="ignore", divide="ignore"):
            r = np.abs(p.OP[k] / p.CL[k - 1] - 1)
        jump |= (r > JUMP_THRESH)
    bad = (np.abs(relO) > DROP_THRESH) | (np.abs(relC) > DROP_THRESH) | jump
    miss = np.isnan(PX[0]) | np.isnan(PX[7]) | np.isnan(p.dO) | np.isnan(p.dC)
    p.relO, p.relC, p.jump, p.bad, p.miss = relO, relC, jump, bad, miss
    invalid = bad | miss
    p.invalid = invalid
    PXc = PX.copy()
    PXc[:, invalid] = np.nan
    p.PX = PXc
    for nm in ("OP", "HI", "LO", "CL"):
        a = getattr(p, nm).copy()
        a[:, invalid] = np.nan
        setattr(p, nm, a)
    return p


def to_df(p, arr):
    return pd.DataFrame(arr, index=p.cal, columns=p.syms)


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
    led_t = led[(led["exec_time"].fillna("") != "")]
    led_syms = sorted(set(led_t["ysym"]))
    need = []
    for s in ETFS + EXTRA_ETF + uni + led_syms:
        if s not in need:
            need.append(s)

    H = dl(need, C_H, args.refresh, "小時線", interval="1h", period="730d", prepost=False)
    DY_raw = dl(need, C_D, args.refresh, "日線", start=DAILY_START, end=DAILY_END)
    DY = {}
    for s in need:
        r = DY_raw.get(s)
        if r is not None and len(r):
            try:
                DY[s] = daily_frame(r)
            except Exception as e:
                P(f"[資料] {s} 日線處理失敗 {e}")
    syms = [s for s in need if s in H and len(H[s]) and s in DY]
    miss_syms = [s for s in need if s not in syms]
    uni = [s for s in uni if s in syms]
    etf = [s for s in ETFS if s in syms]
    P("=" * 100)
    P("intraday_timing_2026-12-27  一天之內的成交時點")
    P(f"宇宙：HOLD+CAND+EXTRA {len(base)} 檔、roster 各桶 {len(rost)} 檔，去重並剔除 ETF／現金等價後 {len(uni)} 檔有小時線與日線。")
    P("名單是今天看得到的，有倖存者偏差。")
    P("宇宙：" + ",".join(uni))
    P(f"ETF：{','.join(etf)}；另抓 VOO（只在資料健全性列出）；帳本有成交時間的代號另抓 {len(led_syms)} 個（只供 G 段）。")
    P(f"抓不到小時線或日線的代號：{miss_syms if miss_syms else '無'}")

    p = build(H, DY, syms)
    p = health(p, uni, etf)
    cal = p.cal
    P(f"小時線交易日：{cal[0].date()} → {cal[-1].date()}，共 {len(cal)} 日；半天交易日（最後一根早於 15:30）{int(p.half.sum())} 日："
      + ",".join(str(d.date()) for d in cal[p.half]) + f"；資料殘缺日（只有 1–2 根，所有檔該日皆剔除）{int(p.broken.sum())} 日：" + ",".join(str(d.date()) for d in cal[p.broken])
      + f"。半天日中有 12:30–13:00 那根（可取得 13:00 收盤）的檔日數：{int((~np.isnan(p.CL[3])[p.half]).sum())}；"
      "沒有那根的檔日取不到收盤價，與資料殘缺日一樣整日剔除（這些日子 T1600 缺值）。")

    # ---------------- 資料健全性
    P("\n" + "=" * 100)
    P("資料健全性：小時線 vs 日線（原始價，未做股利還原；日線 Open／Close 已含分割調整）")
    idx_of = {s: j for j, s in enumerate(syms)}
    grp = {"宇宙個股": [idx_of[s] for s in uni], "ETF(5)": [idx_of[s] for s in etf],
           "VOO": [idx_of["VOO"]] if "VOO" in idx_of else []}
    yrs = cal.year.values
    rows = []
    for gname, js in grp.items():
        if not js:
            continue
        for ylab, ym in (("全期", np.ones(len(cal), bool)), ("2024", yrs == 2024), ("2025", yrs == 2025), ("2026", yrs == 2026)):
            ro = p.relO[np.ix_(ym, js)].ravel()
            rc = p.relC[np.ix_(ym, js)].ravel()
            ok = ~np.isnan(ro) & ~np.isnan(rc)
            nt = int(ym.sum()) * len(js)
            ro, rc = ro[ok], rc[ok]
            ms = p.miss[np.ix_(ym, js)]
            bd = (p.bad & ~p.miss)[np.ix_(ym, js)]
            rows.append([gname, ylab, nt, int(ms.sum()), int(ok.sum()),
                         fnum(np.median(ro) * 1e4, 1), fnum(np.median(np.abs(ro)) * 1e4, 1), f"{np.mean(np.abs(ro) > HEALTH_THRESH) * 100:.1f}%",
                         fnum(np.median(rc) * 1e4, 1), fnum(np.median(np.abs(rc)) * 1e4, 1), f"{np.mean(np.abs(rc) > HEALTH_THRESH) * 100:.1f}%",
                         int(bd.sum()), f"{bd.sum() / max(int(ok.sum()), 1) * 100:.2f}%"])
    table(["組", "期間", "檔日(應有)", "缺資料", "兩端皆有", "Open差中位bp", "|Open差|中位bp", "|Open差|>0.3%", "Close差中位bp", "|Close差|中位bp",
           "|Close差|>0.3%", "檢查剔除", "剔除/兩端皆有"], rows)
    P("  Open差 = 小時線第一根 Open ÷ 日線 Open − 1；Close差 = 小時線最後一根 Close ÷ 日線 Close − 1（中位數與比例以兩端皆有的檔日算）。"
      "缺資料 = 該檔該日缺小時線第一根／最後一根或日線（上市前、資料殘缺日、半天日缺 12:30 那根）；"
      "檢查剔除 = 兩端皆有，但任一端 |差|>1% 或日內任一根對前一根 |跳空|>40%。")
    tot_bad = int(np.sum(p.bad & ~p.miss))
    tot_jump = int(np.sum(p.jump & ~p.miss))
    tot_miss = int(np.sum(p.miss))
    P(f"  剔除拆解（全部檔）：缺資料 {tot_miss}；檢查剔除 {tot_bad}（其中日內跳空>40% {tot_jump}）。")
    ujs_ = [idx_of[s] for s in uni]
    bd_u = (p.bad & ~p.miss)[:, ujs_]
    o_side = bd_u & (np.abs(p.relO[:, ujs_]) > DROP_THRESH)
    c_side = bd_u & (np.abs(p.relC[:, ujs_]) > DROP_THRESH)
    P(f"  宇宙個股檢查剔除 {int(bd_u.sum())} 檔日：開盤端（小時線首筆 Open 對日線正式開盤 |差|>1%）{int(o_side.sum())}、"
      f"收盤端（末根 Close 對日線正式收盤 |差|>1%）{int(c_side.sum())}、兩端皆是 {int((o_side & c_side).sum())}。")
    with np.errstate(invalid="ignore", divide="ignore"):
        on_ = np.log(p.dO / p.dC_prev)[:, ujs_]
        in_ = np.log(p.dC / p.dO)[:, ujs_]
    kp_ = ~p.miss[:, ujs_] & ~bd_u
    if bd_u.sum():
        P(f"  被剔除 vs 保留的檔日（日線、原始價）：|隔夜報酬| 中位 {np.nanmedian(np.abs(on_[bd_u])) * 1e4:.0f}bp vs {np.nanmedian(np.abs(on_[kp_])) * 1e4:.0f}bp；"
          f"|盤中報酬| 中位 {np.nanmedian(np.abs(in_[bd_u])) * 1e4:.0f}bp vs {np.nanmedian(np.abs(in_[kp_])) * 1e4:.0f}bp；"
          f"|隔夜|>5% 的比例 {np.nanmean(np.abs(on_[bd_u]) > 0.05) * 100:.1f}% vs {np.nanmean(np.abs(on_[kp_]) > 0.05) * 100:.1f}%。"
          "被剔除的多為個股大跳空日。")
    # 完整日比例
    nb = (~np.isnan(p.OP)).sum(0)
    full = (nb == 7) & ~p.half[:, None]
    uj = grp["宇宙個股"]
    P(f"  宇宙個股：非半天、通過檢查的檔日中，7 根齊全的比例 {full[:, uj][~p.invalid[:, uj] & ~p.half[:, None]].mean() * 100:.1f}%（其餘缺中間某根，該時點視為缺值）。")
    # 逐檔剔除
    rows = []
    for s_ in uni + etf + (["VOO"] if "VOO" in idx_of else []):
        j = idx_of[s_]
        nbad = int((p.bad & ~p.miss)[:, j].sum())
        nmiss = int(p.miss[:, j].sum())
        both = len(cal) - nmiss
        rows.append((s_, nbad, nmiss, nbad / max(both, 1)))
    rows.sort(key=lambda r: -r[1])
    top = [r for r in rows if r[1] > 0][:12]
    P("  檢查剔除最多的檔（代號:檢查剔除日數/缺資料日數，總日數 %d）：" % len(cal) + (", ".join(f"{s_}:{n}/{m}" for s_, n, m, _ in top) if top else "無"))
    short = [(s_, m) for s_, n, m, _ in rows if m > 0.1 * len(cal)]
    P("  缺資料日數 >10% 的檔（多為上市晚、窗口較短）：" + (", ".join(f"{s_}:{m}" for s_, m in short) if short else "無"))
    heavy = [s_ for s_, n, m, r in rows if r > 0.03]
    P("  檢查剔除比例 >3% 的檔：" + (str(heavy) if heavy else "無"))
    # 分割：每檔取 yfinance 分割紀錄，看窗內分割前後 ±10 個交易日有多少檔日被檢查剔除（小時線若未調整，整段會被剔除）
    import yfinance as yf
    spc = pickle.load(open(C_S, "rb")) if os.path.exists(C_S) else {}
    for s_ in uni + etf + (["VOO"] if "VOO" in idx_of else []):
        if s_ in spc and not args.refresh:
            continue
        for _ in range(3):
            try:
                sp = yf.Ticker(s_).splits
                ix_ = pd.DatetimeIndex(sp.index)
                if ix_.tz is not None:
                    ix_ = ix_.tz_localize(None)
                spc[s_] = pd.Series(np.asarray(sp.values, float), index=ix_.normalize())
                break
            except Exception:
                time.sleep(1)
    pickle.dump(spc, open(C_S, "wb"))
    lines = []
    for s_ in uni + etf + (["VOO"] if "VOO" in idx_of else []):
        sp = spc.get(s_)
        if sp is None or len(sp) == 0:
            continue
        sp = sp[(sp.index >= cal[0] - pd.Timedelta(days=5)) & (sp.index <= cal[-1])]
        for d_, v_ in sp.items():
            k = int(cal.searchsorted(d_))
            lo_, hi_ = max(0, k - 10), min(len(cal), k + 11)
            j = idx_of[s_]
            nbad_w = int((p.bad & ~p.miss)[lo_:hi_, j].sum())
            nmis_w = int(p.miss[lo_:hi_, j].sum())
            lines.append(f"{s_} {d_.date()} 比例 {v_:g}：前後各 10 個交易日（{hi_ - lo_} 日）內檢查剔除 {nbad_w}、缺資料 {nmis_w}")
    P("  窗內分割（yfinance 紀錄）與其前後的剔除情形（若小時線沒做分割調整，分割之前整段會因 |差|>1% 被剔除）：")
    if lines:
        for l_ in lines:
            P("    " + l_)
    else:
        P("    無")
    P("  → 這些分割附近沒有成片的剔除，代表 yfinance 小時線已是分割調整後的價格，不需另外修正。" if all("檢查剔除 0" in l_ or int(l_.split("檢查剔除 ")[1].split("、")[0]) <= 3 for l_ in lines) else "  → 注意：上列有分割附近剔除偏多的檔，該段期間已被剔除（未另行修正）。")
    # 極端日是否被不成比例地剔除
    spy_cc = np.abs(np.where(np.isnan(p.CCraw[:, idx_of["SPY"]]), 0, p.CCraw[:, idx_of["SPY"]]))
    ext = spy_cc >= 0.03
    bad_u = (p.bad & ~p.miss)[:, [idx_of[s_] for s_ in uni]]
    both_u = ~p.miss[:, [idx_of[s_] for s_ in uni]]
    P(f"  極端日檢查：SPY 日線 |收盤對收盤| ≥3% 的日子 {int(ext.sum())} 日；宇宙個股在這些日子的檢查剔除率 {bad_u[ext].sum() / max(both_u[ext].sum(), 1) * 100:.1f}%，"
      f"其餘日子 {bad_u[~ext].sum() / max(both_u[~ext].sum(), 1) * 100:.2f}%（任一端 |差|>1% 的檔日被剔除，實測幾乎都在開盤端；上面兩個比率可看大盤極端日是否被不成比例地剔除）。")
    ejs = [idx_of[s_] for s_ in etf]
    ebad = (p.bad & ~p.miss)[:, ejs]
    ed = [(str(cal[i].date()), etf[j]) for i, j in zip(*np.where(ebad))]
    P(f"  ETF 被檢查剔除的檔日：{ed if ed else '無'}。")
    P(f"  有效檔日（宇宙個股）：{int((~p.invalid[:, uj]).sum())}；（ETF）：{int((~p.invalid[:, [idx_of[s] for s in etf]]).sum())}。")

    # ---------------- 面板
    PXd = [to_df(p, p.PX[i]) for i in range(8)]
    LN = [np.log(PXd[i] / PXd[0]) for i in range(8)]
    Gp = to_df(p, p.Graw)  # 日線的跳空：不隨小時線剔除（跨日時由 LN 的缺值把關）
    CCp = to_df(p, p.CCraw)
    U = uni
    E = etf
    UE = U + E

    def ew(df, cols, minn):
        sub = df[cols]
        m = sub.mean(axis=1)
        m[sub.notna().sum(axis=1) < minn] = np.nan
        return m

    def ex(z):
        return np.exp(z) - 1

    zcache = {}

    def Zrel(s, i):
        if (s, i) not in zcache:
            zcache[(s, i)] = _Zrel(s, i)
        return zcache[(s, i)]

    ZERO = pd.DataFrame(0.0, index=cal, columns=syms)

    def _tail(i, s):
        # 目標時點是 09:30 時只用日線 adjO（尾項為 0），不要求目標日小時線有效
        return ZERO if i == 0 else LN[i].shift(-s)

    def _Zrel(s, i):
        """第 t+s 日時點 i 相對第 t 日 T0930 的對數報酬（跨日用日線還原的隔夜）。"""
        if s == 0:
            return LN[i]
        if s == 1:
            return LN[7] + Gp.shift(-1) + _tail(i, 1)
        if s == 2:
            return LN[7] + Gp.shift(-1) + LN[7].shift(-1) + Gp.shift(-2) + _tail(i, 2)
        raise ValueError

    def diffZ(alt, base):
        """ln(替代時點價 / 基準時點價)，兩者共同的前段（基準日以前）互相抵銷，不要求基準日以前的小時線有效。"""
        sb = base[0]
        if sb == 0:
            return Zrel(*alt) - Zrel(*base)
        za = Zrel(alt[0] - sb, alt[1]).shift(-sb)
        zb = Zrel(0, base[1]).shift(-sb)
        return za - zb

    # =============================================================== A
    P("\n" + "=" * 100)
    P(f"A  一天之內的平均路徑（統計單位 = 日；格內 = 平均 bp [95% 區間]；區間 = 10 日區塊重抽 {NBOOT:,} 次）")
    groups = {"宇宙等權": lambda df: ew(df, U, MIN_UNI), "ETF 等權(5)": lambda df: ew(df, E, MIN_ETF),
              "SPY": lambda df: df["SPY"], "SMH": lambda df: df["SMH"]}
    for gname, gf in groups.items():
        for ver in ("T0930", "PC"):
            ttl = "相對 T0930" if ver == "T0930" else "相對前日收盤 PC"
            P(f"\n  A-1  {gname}：各時點{ttl}的平均報酬 bp")
            rows = []
            for i in range(8):
                if ver == "T0930":
                    if i == 0:
                        continue
                    sr = gf(ex(LN[i]))
                else:
                    sr = gf(ex(Gp + LN[i]))
                st = period_stats(sr, rng)
                rows.append([TPL[i]] + [cell_str(st[nm]) for nm, _, _ in PERIODS])
            table(["時點"] + [f"{nm}" for nm, _, _ in PERIODS], rows)
        P(f"\n  A-2  {gname}：每小時段平均報酬 bp（t = Newey–West lag 5）")
        rows = []
        for k in range(7):
            sr = gf(ex(LN[k + 1] - LN[k]))
            st = period_stats(sr, rng, with_boot=False)
            rows.append([SEG[k]] + [f"{st[nm]['m']:+.2f} (t {fnum(st[nm]['t'], 1)})" if st[nm]["n"] else "-" for nm, _, _ in PERIODS])
        table(["時段"] + [nm for nm, _, _ in PERIODS], rows)
        d7 = gf(ex(LN[7])).dropna()
        P("    天數：" + ", ".join(f"{nm}={int(((d7.index.year >= y0) & (d7.index.year <= y1)).sum())}" for nm, y0, y1 in PERIODS))
    P("  註：A-2 的 15:30-16:00 在半天交易日缺值；09:30-10:30 以日內比值計（不含隔夜）。")

    # A-3 最高／最低落在哪一小時
    P("\n  A-3  當日最低價／最高價落在哪一根小時線（檔日合併；只用 7 根齊全、非半天、通過檢查的檔日）")
    P(f"    對照兩種（都沒有任何可預測的走勢）：①理論 = 無漂移、等波動的隨機漫步（反正弦定律；端點本來就較容易是極值）；"
      f"②模擬 = 各小時的變異數 ∝ 該組全期 A-4 中位振幅的平方（U 型波動），逐分鐘 {NSIM:,} 條路徑。"
      "②用的振幅出自同一份資料，只用來說明「極值落點能被波動分布解釋多少」。")
    allbars = ~np.isnan(p.LO).any(0) & ~np.isnan(p.HI).any(0) & ~p.invalid & ~p.half[:, None]
    theo = arcsine_shares(BAR_DUR)
    for gname, js in (("宇宙個股", [idx_of[s] for s in U]), ("ETF(5)", [idx_of[s] for s in E])):
        amp_full = []
        for k in range(7):
            v_ = ((p.HI[k][:, js] - p.LO[k][:, js]) / p.OP[k][:, js]).ravel()
            v_ = v_[~np.isnan(v_)]
            amp_full.append(np.median(v_))
        sim_lo, sim_hi = sim_extreme_shares(np.array(amp_full) ** 2, np.random.default_rng(SEED + 7))
        for what, arr, fn, simv in (("最低價", p.LO, np.argmin, sim_lo), ("最高價", p.HI, np.argmax, sim_hi)):
            rows = [["①理論(等波動)", "-"] + [f"{x * 100:.1f}%" for x in theo],
                    ["②模擬(依A-4振幅)", NSIM] + [f"{x * 100:.1f}%" for x in simv]]
            for ylab, ym in (("全期", np.ones(len(cal), bool)), ("2024", yrs == 2024), ("2025", yrs == 2025), ("2026", yrs == 2026)):
                sel = allbars[np.ix_(ym, js)]
                a = arr[:, ym][:, :, js]  # (7, d, n)
                a = a[:, sel]
                if a.shape[1] == 0:
                    continue
                am = fn(a, axis=0)
                cnt = np.bincount(am, minlength=7)
                rows.append([ylab, a.shape[1]] + [f"{c / cnt.sum() * 100:.1f}%" for c in cnt])
            P(f"    {gname}：當日{what}落在哪一根（欄 = 該小時線開始時間）")
            table(["期間", "檔日"] + TPL[:7], rows, indent="      ")
    # A-4 振幅
    P("\n  A-4  每根小時線的中位振幅 (High−Low)/Open（bp），檔日合併；最後一根只有 30 分鐘（振幅天然較小）")
    for gname, js in (("宇宙個股", [idx_of[s] for s in U]), ("ETF(5)", [idx_of[s] for s in E])):
        rows = []
        for ylab, ym in (("全期", np.ones(len(cal), bool)), ("2024", yrs == 2024), ("2025", yrs == 2025), ("2026", yrs == 2026)):
            r = []
            for k in range(7):
                hi = p.HI[k][np.ix_(ym, js)]
                lo = p.LO[k][np.ix_(ym, js)]
                op = p.OP[k][np.ix_(ym, js)]
                v = ((hi - lo) / op).ravel()
                v = v[~np.isnan(v)]
                r.append(f"{np.median(v) * 1e4:.1f}" if len(v) else "-")
            rows.append([ylab] + r)
        P(f"    {gname}")
        table(["期間"] + TPL[:7], rows, indent="      ")
    # A-4 拆解：5 分鐘線，第一小時去掉前 5／10 分鐘後的區間
    try:
        H5a = dl(U + E, C_5, args.refresh, "5 分鐘線", interval="5m", period="60d", prepost=False)
        P("    5 分鐘線拆解（約 60 個交易日；第一根 5 分鐘 Open 對日線 Open |差|>1% 的檔日剔除；區間 = (最高−最低)/09:30 開盤價，中位 bp）")
        rows = []
        for gname, cols in (("宇宙個股", U), ("ETF(5)", E)):
            acc = {"full": [], "ex5": [], "ex10": [], "h2": []}
            d5 = set()
            for s_ in cols:
                h = H5a.get(s_)
                if h is None or len(h) == 0 or s_ not in DY:
                    continue
                h = h.dropna(subset=["Open", "High", "Low"])
                ix = h.index.tz_localize(None) if getattr(h.index, "tz", None) is not None else h.index
                mins = np.asarray(ix.hour * 60 + ix.minute - 570)
                fr = pd.DataFrame({"d": ix.normalize(), "m": mins, "O": h["Open"].values, "H": h["High"].values, "L": h["Low"].values})
                fr = fr[(fr.m >= 0) & (fr.m < 120)]
                for d_, g in fr.groupby("d"):
                    f1 = g[g.m < 60]
                    if len(f1) < 12 or f1.m.min() != 0 or d_ not in DY[s_].index:
                        continue
                    o0 = f1.O.iloc[0]
                    dop = DY[s_].loc[d_, "Open"]
                    if not (dop > 0) or abs(o0 / dop - 1) > DROP_THRESH:
                        continue
                    d5.add(d_)
                    acc["full"].append((f1.H.max() - f1.L.min()) / o0)
                    g5 = f1[f1.m >= 5]
                    acc["ex5"].append((g5.H.max() - g5.L.min()) / o0)
                    g10 = f1[f1.m >= 10]
                    acc["ex10"].append((g10.H.max() - g10.L.min()) / o0)
                    g2 = g[(g.m >= 60) & (g.m < 120)]
                    if len(g2) == 12:
                        acc["h2"].append((g2.H.max() - g2.L.min()) / o0)
            if acc["full"]:
                rows.append([gname, len(acc["full"]), len(d5)] + [f"{np.median(acc[k]) * 1e4:.0f}" for k in ("full", "ex5", "ex10", "h2")])
        table(["組", "檔日", "日數", "09:30-10:30", "去掉前5分(09:35-10:30)", "去掉前10分(09:40-10:30)", "10:30-11:30"], rows, indent="      ")
    except Exception as e_:
        P(f"    5 分鐘線拆解失敗：{e_}")

    # =============================================================== B / C / D
    P("\n" + "=" * 100)
    P("B／C／D  替代時點的比較（格內 = 平均 bp [95% 區間]；正數 = 對系統現況成交時點「更好」）")
    ones = pd.DataFrame(True, index=cal, columns=syms)
    gap_s = ex(Gp)
    cc_prev = CCp.shift(1)
    smh_cc = CCp["SMH"]
    smh_p530 = ex(Gp["SMH"] + LN[6]["SMH"])
    cells = {}  # (sec, cond, alt) -> dict
    order = []

    def univ_ew_val(val):
        return ew(val, U, MIN_UNI)

    def ev_weighted(v, e):
        """按事件數加權的全期平均與區間（日區塊重抽比率）。"""
        Sd = v.where(e).sum(axis=1).values
        Cd = e.sum(axis=1).values.astype(float)
        keep = Cd > 0
        if keep.sum() < 5:
            return None
        r = ratio_boot(Sd[keep][:, None], Cd[keep][:, None], rng)
        return dict(m=r["m"][0] * 1e4, lo=r["lo"][0] * 1e4, hi=r["hi"][0] * 1e4)

    def run_cell(sec, cond, altlab, val, ev, net, family=True):
        v_u = val[U]
        v_e = val[E]
        res = {}
        if net:
            okU = val[U].notna()
            evU = ev[U] & okU
            ne = val[U].where(~ev[U] & okU)
            ref_ne = ne.mean(axis=1)
            ref_ne[ne.notna().sum(axis=1) < MIN_NONEV] = np.nan
            ref_old = univ_ew_val(val)
            v_old = val[U].sub(ref_old, axis=0)
            v_u = v_u.sub(ref_ne, axis=0)
            v_e = v_e.sub(ref_ne, axis=0)
            e_old = evU & v_old.notna()
            res["uni_old"] = period_stats(v_old.where(e_old).mean(axis=1), rng)
            with np.errstate(invalid="ignore", divide="ignore"):
                fr = (evU.sum(axis=1) / okU.sum(axis=1)).where(evU.sum(axis=1) > 0)
            res["f"] = float(fr.mean())
        for gname, v, cols, minn in (("uni", v_u, U, MIN_UNI), ("etf", v_e, E, MIN_ETF)):
            e = ev[cols] & v.notna()
            sr = v.where(e).mean(axis=1)
            cnt = e.sum(axis=1)
            if cond_uncond.get(cond, False):
                sr = sr.where(cnt >= minn)
                cnt = cnt.where(cnt >= minn, 0)
                e = e & (cnt >= minn).values[:, None]
            st = period_stats(sr, rng)
            res[gname] = st
            res[gname + "_sr"] = sr
            res[gname + "_nev"] = int(cnt.sum())
            res[gname + "_nd"] = int((cnt > 0).sum())
            if gname == "uni":
                res["uni_evw"] = ev_weighted(v, e)
        res["family"] = family
        cells[(sec, cond, altlab)] = res
        order.append((sec, cond, altlab))

    cond_uncond = {}
    NETLAB = " 扣非事件股"

    # ---- B（買單：固定金額口徑 1 − 替代價 ÷ 基準價）
    B_alts = [((0, i), TPL[i]) for i in range(1, 8)] + [((1, 0), "次日09:30")]
    B_conds = [("B 全部個股日", ones, True), ("B 跳空向上 ≥+1%", gap_s >= 0.01, False),
               ("B 跳空向下 ≤−1%", gap_s <= -0.01, False), ("B 前一日大漲 ≥+3%", cc_prev >= 0.03, False)]
    for cname, ev, unc in B_conds:
        cond_uncond[cname] = unc
        for alt, lab in B_alts:
            val = -ex(diffZ(alt, (0, 0)))
            run_cell("B", cname, lab, val, ev, False)
    # ---- C
    PD = CCp <= -0.03
    gap_next = ex(Gp.shift(-1))
    WASH_H = PD & pd.DataFrame(np.repeat((smh_cc <= -0.02).values[:, None], len(syms), 1), index=cal, columns=syms)
    C_conds = [("C 前日≤−3%", PD, True), ("C 且隔日跳空向下≥1%", PD & (gap_next <= -0.01), True),
               ("C 且隔日跳空向上≥1%", PD & (gap_next >= 0.01), True),
               ("C 洗盤日(舊定義：SMH 當日≤−2%，附表)", WASH_H, False)]
    C_alts = [((1, i), TPL[i].replace(":", "")) for i in range(1, 8)] + [((2, 0), "再隔日0930")]
    C_labs = [f"隔日{TPL[i]}" for i in range(1, 8)] + ["再隔日09:30"]
    for cname, ev, fam in C_conds:
        for net in (False, True):
            cn = cname + (NETLAB if net else "")
            for (alt, _), lab in zip(C_alts, C_labs):
                val = ex(diffZ(alt, (1, 0)))
                run_cell("C", cn, lab, val, ev, net, fam)
    # ---- D
    p530 = ex(Gp + LN[6])
    DE = p530 <= -0.03
    smh_flag = pd.DataFrame(np.repeat((smh_p530 <= -0.02).values[:, None], len(syms), 1), index=cal, columns=syms)
    D_conds = [("D 15:30 已跌≥3%", DE), ("D 同日 SMH 15:30 ≤−2%", DE & smh_flag)]
    D_alts = [((0, 7), "當日16:00"), ((1, 0), "次日09:30"), ((1, 1), "次日10:30"), ((1, 2), "次日11:30"), ((1, 7), "次日16:00")]
    for cname, ev in D_conds:
        for net in (False, True):
            cn = cname + (NETLAB if net else "")
            for alt, lab in D_alts:
                val = ex(diffZ(alt, (0, 6)))
                run_cell("D", cn, lab, val, ev, net)

    def evw_str(r):
        return "-" if r is None else f"{r['m']:+.1f} [{r['lo']:+.1f},{r['hi']:+.1f}]"

    def print_cell_tables(sec, fam_only=True):
        conds = []
        for k in order:
            if k[0] == sec and k[1] not in conds and (cells[k]["family"] == fam_only):
                conds.append(k[1])
        for cn in conds:
            labs = [k[2] for k in order if k[0] == sec and k[1] == cn]
            first = cells[(sec, cn, labs[0])]
            ftxt = f"；參照組中事件股占比 f 的事件日平均 {first['f'] * 100:.0f}%" if "f" in first else ""
            P(f"\n  {cn}（宇宙個股：事件 {first['uni_nev']}（全期 {first['uni_nd']} 個有事件的日子）；"
              f"ETF：事件 {first['etf_nev']}、{first['etf_nd']} 日{ftxt}）")
            for gname, key in (("宇宙等權（事件日等權）", "uni"), ("ETF 等權（同條件套在五檔 ETF）", "etf")):
                if key == "etf" and not (sec == "B" and cn == "B 全部個股日"):
                    continue
                hdr = ["替代時點"] + [nm for nm, _, _ in PERIODS]
                if key == "uni":
                    hdr += ["全期(按事件數加權)"]
                    if "uni_old" in first:
                        hdr += ["全期(原口徑:扣全宇宙)"]
                rows = []
                for lab in labs:
                    c = cells[(sec, cn, lab)]
                    r = [lab] + [cell_str(c[key][nm]) for nm, _, _ in PERIODS]
                    if key == "uni":
                        r += [evw_str(c["uni_evw"])]
                        if "uni_old" in c:
                            r += [cell_str(c["uni_old"]["全期"])]
                    rows.append(r)
                P(f"    {gname}")
                table(hdr, rows, indent="      ")

    P("\nB  買單：基準 = 當日 T0930 買；格內 = 改在該時點買，平均便宜多少 bp（固定金額口徑：1 − 該時點價 ÷ T0930 價，正 = 較便宜）。"
      "\n   不用倒數（T0930 ÷ 該時點價 − 1）：那是多買幾股的比率，會被窗口內的變異數推高（見檔頭說明）。"
      "\n   條件只用開盤當下已知的資訊（跳空 = 日線 adjO/前收−1，前一日大漲 = 前一日收盤對收盤）。含「次日09:30」= 隔夜持有一晚的價差（含日線還原的股利）。")
    print_cell_tables("B")
    P("\nC  賣單（決定在前一日收盤）：事件 = 個股前一日收盤對收盤 ≤ −3%；基準 = 隔日 T0930 賣（系統現況）；"
      "\n   格內 = 改在替代時點賣，平均多賣多少 bp（替代價 ÷ 隔日 T0930 − 1，正 = 賣得較高）。"
      f"\n   「扣非事件股」= 減去當日非事件宇宙個股（≥{MIN_NONEV} 檔）同一段報酬的等權平均；「原口徑」= 減去含事件股的全宇宙等權 ≈ (1−f)×（事件股−非事件股）。")
    print_cell_tables("C")
    P("\nD  賣單（盤中正在破位）：事件 = 個股當日 T1530/PC − 1 ≤ −3%；基準 = 當日 T1530 賣；"
      "\n   格內 = 改在替代時點賣，平均多賣多少 bp（替代價 ÷ T1530 − 1，正 = 賣得較高）。半天交易日 T1530 缺值，不入事件。")
    print_cell_tables("D")
    P("\n附表（不進多重比較）：C 洗盤日舊定義（一律用 SMH、基準為隔日 09:30 賣）。照系統規則的洗盤日重算見後面「洗盤日」段。")
    print_cell_tables("C", fam_only=False)

    # ---------------- 多重比較
    P("\n" + "=" * 100)
    P("多重比較：B、C、D 所有「條件 × 替代時點」全期格子（宇宙等權；不含洗盤日附表）")
    mc = []
    for k in order:
        if not cells[k]["family"]:
            continue
        r = cells[k]["uni"]["全期"]
        yr = [cells[k]["uni"][y] for y in ("2024", "2025", "2026")]
        e = cells[k]["etf"]["全期"]
        mc.append(dict(key=k, m=r["m"], lo=r["lo"], hi=r["hi"], p=r["p"], pn=r["pn"], se=r["se"], n=r["n"], yr=yr,
                       etf_m=e["m"], etf_n=e["n"], nev=cells[k]["uni_nev"]))

    def bh(ps_):
        M_ = len(ps_)
        o_ = np.argsort(ps_)
        q_ = np.empty(M_)
        prev_ = 1.0
        for rank_i in range(M_ - 1, -1, -1):
            j = o_[rank_i]
            prev_ = min(prev_, ps_[j] * M_ / (rank_i + 1))
            q_[j] = prev_
        return q_

    def crit_of(m, lo, hi, yr, etf_m, etf_n):
        crit = {}
        crit["mean>=10"] = (not np.isnan(m)) and m >= 10
        crit["CI不含0"] = (not np.isnan(lo)) and (lo > 0 or hi < 0)
        crit["三年同號"] = all((y["n"] > 0 and not np.isnan(y["m"]) and y["m"] * (1 if m > 0 else -1) > 0) for y in yr)
        crit["兩年CI不含0"] = sum(1 for y in yr if (not np.isnan(y["lo"])) and (y["lo"] > 0 or y["hi"] < 0)) >= 2
        crit["ETF同號"] = (etf_n >= 10) and (not np.isnan(etf_m)) and (etf_m * m > 0)
        return crit

    ps = np.array([c["p"] if not np.isnan(c["p"]) else 1.0 for c in mc])
    pns = np.array([c["pn"] if not np.isnan(c["pn"]) else 1.0 for c in mc])
    M = len(ps)
    q = bh(ps)
    qn = bh(pns)
    for c, qq, qqn in zip(mc, q, qn):
        c["q"] = qq
        c["qn"] = qqn
        c["crit"] = crit_of(c["m"], c["lo"], c["hi"], c["yr"], c["etf_m"], c["etf_n"])
        c["pass"] = all(c["crit"].values())
    P(f"  格數 {M}（B {sum(1 for c in mc if c['key'][0] == 'B')}、C {sum(1 for c in mc if c['key'][0] == 'C')}、D {sum(1 for c in mc if c['key'][0] == 'D')}）；"
      f"重抽 p<0.05 的格 {int(np.sum(ps < 0.05))}（全部為雜訊時預期約 {0.05 * M:.1f}）；常態近似 p<0.05 的格 {int(np.sum(pns < 0.05))}；"
      f"最小 q（重抽 p）{q.min():.3f}、（常態 p）{qn.min():.3f}；q<0.10 的格 {int(np.sum(q < 0.10))}；過全部事前門檻 {sum(c['pass'] for c in mc)}。")
    P("  各門檻單獨通過的格數：" + ", ".join(f"{k} {sum(c['crit'][k] for c in mc)}" for k in ("mean>=10", "CI不含0", "三年同號", "兩年CI不含0", "ETF同號")))
    P(f"  p 的算法：重抽 p = 全期重抽均值分布 2·min(P(≤0), P(≥0))（含 +1 平滑，{NBOOT:,} 次下限 {2 / (NBOOT + 1):.5f}）；"
      "常態近似 p = 全期平均 ÷ 重抽標準誤的雙尾常態 p；q = Benjamini–Hochberg（標記用重抽 p 的 q）。")
    rows = []
    for c in mc:
        sec, cn, lab = c["key"]
        rows.append([f"{cn} | {lab}", c["nev"], c["n"], fnum(c["m"]), f"[{fnum(c['lo'])},{fnum(c['hi'])}]", f"{c['p']:.4f}", f"{c['pn']:.4f}",
                     f"{c['q']:.3f}", f"{c['qn']:.3f}",
                     "/".join(fnum(y["m"], 0) for y in c["yr"]), fnum(c["etf_m"]), c["etf_n"],
                     "PASS" if c["pass"] else ("q<.10" if c["q"] < 0.10 else "")])
    table(["格（條件 | 替代時點）", "事件", "日", "全期bp", "區間", "重抽p", "常態p", "q(重抽)", "q(常態)", "分年bp(24/25/26)", "ETF全期bp", "ETF事件日", "標記"], rows)
    P("\n  q<0.10 或過全部事前門檻的格：")
    hit = [c for c in mc if c["pass"] or c["q"] < 0.10]
    if not hit:
        P("    沒有。")
    for c in hit:
        P(f"    {c['key'][1]} | {c['key'][2]}：全期 {fnum(c['m'])}bp {fnum(c['lo'])}~{fnum(c['hi'])}，p {c['p']:.4f}、q {c['q']:.3f}，"
          f"分年 {'/'.join(fnum(y['m'], 0) for y in c['yr'])}，ETF {fnum(c['etf_m'])}（{c['etf_n']} 日），"
          f"門檻 " + ",".join(f"{k}{'Y' if v else 'N'}" for k, v in c["crit"].items()))

    # ---------------- C 跳空向下子條件的穩健性（小時線部分）
    P("\n" + "=" * 100)
    P("C「前日≤−3% 且隔日跳空向下≥1%」子條件的穩健性（替代時點 = 再隔日09:30）")
    rows = []
    for cn in ("C 且隔日跳空向下≥1%", "C 且隔日跳空向下≥1%" + NETLAB):
        c = cells[("C", cn, "再隔日09:30")]
        sr = c["uni_sr"].dropna()
        sgn = 1 if sr.mean() >= 0 else -1
        r = [cn, cell_str(c["uni"]["全期"])] + [cell_str(c["uni"][y]) for y in ("2024", "2025", "2026")]
        for kdrop in (5, 10):
            top = (sgn * sr).sort_values(ascending=False).index[:kdrop]
            r.append(cell_str(one_stat(sr.drop(top).values, rng)))
        r.append(cell_str(c["etf"]["全期"]) + f" 日={c['etf']['全期']['n']}")
        rows.append(r)
    table(["條件", "全期", "2024", "2025", "2026", "去掉貢獻最大5個事件日", "去掉貢獻最大10個事件日", "ETF 版（全期）"], rows)
    P("  「貢獻最大」= 與全期平均同方向、日平均最大的事件日（事件日等權，所以一日 = 一個樣本）。ETF 版 = 同一條件套在五檔 ETF、扣同一個非事件宇宙參照。"
      "日線 2010→ 版見「檢定力與陽性對照」段。")

    # =============================================================== 檢定力與陽性對照
    P("\n" + "=" * 100)
    P("檢定力與陽性對照")
    P(f"  八成檢定力最小效果（全期）= {Z80:.2f} × 全期重抽標準誤（雙尾 5%）；「過整套門檻」= 真效果多大時有 50%／80% 機率通過事前門檻"
      "（全期 ≥10bp 且區間不含 0、三年同號、至少兩年區間不含 0；不含 ETF 條件；常態近似、各年獨立）。")
    pw_keys = [("B", "B 全部個股日", "10:30"), ("B", "B 全部個股日", "11:30"), ("B", "B 全部個股日", "16:00"), ("B", "B 全部個股日", "次日09:30"),
               ("C", "C 前日≤−3%", "隔日10:30"), ("C", "C 前日≤−3%", "隔日16:00"), ("C", "C 前日≤−3%", "再隔日09:30"),
               ("C", "C 前日≤−3%" + NETLAB, "隔日10:30"), ("C", "C 前日≤−3%" + NETLAB, "隔日16:00"), ("C", "C 前日≤−3%" + NETLAB, "再隔日09:30"),
               ("C", "C 且隔日跳空向下≥1%" + NETLAB, "再隔日09:30"),
               ("D", "D 15:30 已跌≥3%", "當日16:00"), ("D", "D 15:30 已跌≥3%", "次日09:30"),
               ("D", "D 15:30 已跌≥3%" + NETLAB, "當日16:00"), ("D", "D 15:30 已跌≥3%" + NETLAB, "次日09:30")]
    rows = []
    for k in pw_keys:
        c = cells[k]["uni"]
        sef = c["全期"]["se"]
        sey = [c[y]["se"] for y in ("2024", "2025", "2026")]
        rows.append([f"{k[1]} | {k[2]}", fnum(sef, 1, False), "/".join(fnum(x_, 1, False) for x_ in sey), fnum(Z80 * sef, 1, False),
                     fnum(delta_for(0.5, sef, sey), 1, False), fnum(delta_for(0.8, sef, sey), 1, False),
                     " / ".join(f"{gate_pass_prob(d_, sef, sey) * 100:.0f}%" for d_ in (10, 15, 20))])
    table(["格", "全期SE", "分年SE(24/25/26)", "80%最小效果(全期)", "過門檻50%所需", "過門檻80%所需", "真效果10/15/20bp時過門檻機率"], rows)

    # 陽性對照：隔夜 PC → T0930
    P("\n  陽性對照：隔夜報酬（前日收盤 → T0930 = 日線 adjO ÷ 前日 adjC − 1，只取小時線有效的檔日），走同一套流程")
    pc_val = ex(Gp + LN[0])
    sr_u = ew(pc_val, U, MIN_UNI)
    sr_e = ew(pc_val, E, MIN_ETF)
    st_u = period_stats(sr_u, rng)
    st_e = period_stats(sr_e, rng)
    table(["組"] + [nm for nm, _, _ in PERIODS],
          [["宇宙等權"] + [cell_str(st_u[nm]) for nm, _, _ in PERIODS], ["ETF 等權(5)"] + [cell_str(st_e[nm]) for nm, _, _ in PERIODS]])
    cr = crit_of(st_u["全期"]["m"], st_u["全期"]["lo"], st_u["全期"]["hi"], [st_u[y] for y in ("2024", "2025", "2026")], st_e["全期"]["m"], st_e["全期"]["n"])
    q_ins = bh(np.r_[ps, st_u["全期"]["p"]])[-1]
    qn_ins = bh(np.r_[pns, st_u["全期"]["pn"]])[-1]
    P(f"    宇宙等權：重抽 p {st_u['全期']['p']:.4f}、常態 p {st_u['全期']['pn']:.5f}；事前門檻 " + ",".join(f"{k}{'Y' if v else 'N'}" for k, v in cr.items())
      + f" → {'通過' if all(cr.values()) else '不通過'}；放進上面 {M} 格一起做 BH（共 {M + 1} 格）的 q：重抽 p {q_ins:.3f}、常態 p {qn_ins:.3f}。")

    # 日線 2010→ 的較長樣本
    P(f"\n  較長樣本：日線 {LONG_START[:4]}→（宇宙等權；Open ≤0 或 = 收盤視為壞 Open 設空；名單同上、倖存者偏差在早年更重）")
    LDR = load_daily_long(U + ETFS, args.refresh)
    LF = {s_: long_frame(LDR[s_]) for s_ in U + ETFS if s_ in LDR and len(LDR[s_])}
    lcal = LF["SPY"].loc[LONG_START:].index
    LAO = pd.DataFrame({s_: LF[s_]["aO"] for s_ in LF}).reindex(lcal)
    LAC = pd.DataFrame({s_: LF[s_]["aC"] for s_ in LF}).reindex(lcal)
    LU = [s_ for s_ in U if s_ in LAO.columns]
    lyrs = lcal.year.values
    LPER = [(f"{LONG_START[:4]}–2026", 2000, 2100), ("2010–2016", 2010, 2016), ("2017–2023", 2017, 2023), ("2024–2026", 2024, 2026)]
    lcc = LAC / LAC.shift(1) - 1

    def lstats(x):
        x = np.asarray(x, float)
        return [cell_str(one_stat(np.where((lyrs >= a) & (lyrs <= b), x, np.nan), rng)) for _, a, b in LPER]

    def lew(df, minn=5):
        sub = df[LU]
        m_ = sub.mean(axis=1)
        m_[sub.notna().sum(axis=1) < minn] = np.nan
        return m_.values

    def lnet(val, ev):
        okv = val[LU].notna()
        e_ = ev[LU] & okv
        ne = val[LU].where(~ev[LU] & okv)
        ref = ne.mean(axis=1)
        ref[ne.notna().sum(axis=1) < MIN_NONEV] = np.nan
        return val[LU].sub(ref, axis=0).where(e_).mean(axis=1).values

    lev3 = lcc <= -0.03
    lval_c = LAO.shift(-2) / LAO.shift(-1) - 1
    lgapn = LAO.shift(-1) / LAC - 1
    rows = [["隔夜（前收 → 開盤，陽性對照）"] + lstats(lew(LAO / LAC.shift(1) - 1)),
            ["B 收盤買 vs 開盤買（1 − 收盤 ÷ 開盤）"] + lstats(lew(1 - LAC / LAO)),
            ["C 前日≤−3% 扣非事件股：再隔日開盤 vs 隔日開盤"] + lstats(lnet(lval_c, lev3)),
            ["C 且隔日跳空向下≥1% 扣非事件股：同上"] + lstats(lnet(lval_c, lev3 & (lgapn <= -0.01))),
            ["C 且隔日跳空向下≥1% 未扣：同上"] + lstats(pd.DataFrame(lval_c[LU].where((lev3 & (lgapn <= -0.01))[LU])).mean(axis=1).values)]
    table(["項目"] + [nm for nm, _, _ in LPER], rows)
    P(f"    每日平均有資料的宇宙檔數：" + "、".join(f"{nm} {LAC[LU][(lyrs >= a) & (lyrs <= b)].notna().sum(axis=1).mean():.1f}" for nm, a, b in LPER))

    # =============================================================== 洗盤日（照系統規則）
    P("\n" + "=" * 100)
    semi = load_semi()
    P("洗盤日（照系統規則，日線）：事件 = 個股收盤對收盤 ≤ −3%（代理「收盤破線」）且自身基準當日 ≤ −2%；"
      "基準 = SEMI_AI 名單對 SMH、其餘對 SPY（名單讀自 tools/trade_ledger.py）。")
    P("  比較：①「觸發當日收盤賣」vs「第一個基準 > −2% 的收盤才賣」（系統的收盤前那一輪）；②「隔日開盤賣」vs 同一個收盤（收盤後那一輪掛隔日單的情形）。"
      "等待上限 10 個交易日，超過不計；沒有模擬「仍破線」這個條件（等於假設等到那天仍破線）。正 = 等待後賣得較高。")
    if semi is None:
        P("  讀不到 SEMI_AI，略過。")
    else:
        P(f"  宇宙中屬 SEMI_AI 的 {sum(1 for s_ in LU if s_ in semi)} 檔：{','.join(s_ for s_ in LU if s_ in semi)}；其餘 {sum(1 for s_ in LU if s_ not in semi)} 檔對 SPY。")
        recs = []
        AOv, ACv = LAO.values, LAC.values
        ccv = lcc.values
        colix = {s_: j for j, s_ in enumerate(LAO.columns)}
        Dl = len(lcal)
        for s_ in LU:
            b_ = "SMH" if s_ in semi else "SPY"
            js, jb = colix[s_], colix[b_]
            for t in range(1, Dl - 12):
                if not (ccv[t, js] <= -0.03 and ccv[t, jb] <= -0.02):
                    continue
                k = t + 1
                while k < t + 11 and not (ccv[k, jb] > -0.02):
                    k += 1
                if k >= t + 11 or np.isnan(ACv[k, js]) or np.isnan(ACv[t, js]):
                    continue
                r_ = dict(t=t, wait=k - t,
                          a=np.log(ACv[k, js] / ACv[t, js]), ab=np.log(ACv[k, jb] / ACv[t, jb]),
                          b=np.log(ACv[k, js] / AOv[t + 1, js]) if AOv[t + 1, js] > 0 else np.nan,
                          bb=np.log(ACv[k, jb] / AOv[t + 1, jb]) if AOv[t + 1, jb] > 0 else np.nan)
                recs.append(r_)
        WR = pd.DataFrame(recs)
        if len(WR) == 0:
            P("  沒有事件。")
        else:
            WR["a_x"] = WR["a"] - WR["ab"]
            WR["b_x"] = WR["b"] - WR["bb"]
            P(f"  事件 {len(WR)}、事件日 {WR.t.nunique()}；等待天數中位 {WR.wait.median():.0f}，隔一天就等到的比例 {(WR.wait == 1).mean() * 100:.1f}%。")

            def wser(col):
                g = WR.groupby("t")[col].mean()
                x_ = np.full(Dl, np.nan)
                x_[g.index.values] = np.expm1(g.values)
                return x_

            rows = []
            for col, lab in (("a", "① 收盤等到非洗盤收盤 vs 觸發當日收盤：未扣"), ("a_x", "① 同上：扣自身基準同一段"),
                             ("b", "② 非洗盤收盤 vs 隔日開盤：未扣"), ("b_x", "② 同上：扣自身基準同一段")):
                rows.append([lab] + lstats(wser(col)))
            table(["比較"] + [nm for nm, _, _ in LPER], rows)
            P("  分年（①，事件日等權；格內 = bp [95% 區間] 與事件日數）")
            rows = []
            xa, xax = wser("a"), wser("a_x")
            for y_ in sorted(set(lyrs)):
                m_ = lyrs == y_
                if np.isnan(np.where(m_, xa, np.nan)).all():
                    continue
                s1 = one_stat(np.where(m_, xa, np.nan), rng)
                s2 = one_stat(np.where(m_, xax, np.nan), rng)
                rows.append([str(y_), s1["n"], cell_str(s1), cell_str(s2)])
            table(["年", "事件日", "未扣", "扣自身基準"], rows)

    # =============================================================== E
    P("\n" + "=" * 100)
    P("E  第一個小時有沒有預告後面（五分位；格內 = 後段報酬平均 bp [95% 區間]；Q5 = 前段報酬最高組）")

    def day_masks(idx):
        y = idx.year
        return {nm: ((y >= y0) & (y <= y1)) for nm, y0, y1 in PERIODS}

    def quint_stock_byday(X, Y, title):
        Xs, Ys = X[U], Y[U]
        ok = Xs.notna() & Ys.notna()
        Xs, Ys = Xs.where(ok), Ys.where(ok)
        n = ok.sum(axis=1)
        rk = Xs.rank(axis=1, method="first")
        qd = np.floor((rk.sub(1)).mul(5).div(n.replace(0, np.nan), axis=0))
        dm = pd.DataFrame({k: Ys.where(qd == k).mean(axis=1) for k in range(5)})
        dm[n < 20] = np.nan
        dm = dm.dropna(how="all")
        S = dm.fillna(0).values
        C = dm.notna().values.astype(float)
        masks = day_masks(dm.index)
        P(f"\n  {title}  個股日、每日橫斷面內分五組（每日至少 20 檔）")
        rows = []
        res = {nm: ratio_boot(S[m], C[m], rng) for nm, m in masks.items()}
        for k in range(5):
            rows.append([f"Q{k + 1}" + ("(最低)" if k == 0 else "(最高)" if k == 4 else "")] +
                        [(f"{res[nm]['m'][k] * 1e4:+.1f} [{res[nm]['lo'][k] * 1e4:+.1f},{res[nm]['hi'][k] * 1e4:+.1f}]" if res[nm] else "-") for nm, _, _ in PERIODS])
        rows.append(["Q5−Q1"] + [(f"{res[nm]['d'] * 1e4:+.1f} [{res[nm]['dlo'] * 1e4:+.1f},{res[nm]['dhi'] * 1e4:+.1f}]" if res[nm] else "-") for nm, _, _ in PERIODS])
        rows.append(["日數"] + [str(res[nm]["nd"]) if res[nm] else "-" for nm, _, _ in PERIODS])
        table(["組"] + [nm for nm, _, _ in PERIODS], rows)

    def quint_pooled(X, Y, cols, title, per_col_cuts=False):
        Xs, Ys = X[cols], Y[cols]
        ok = (Xs.notna() & Ys.notna()).values
        Xv, Yv = Xs.values, Ys.values
        D_ = Xv.shape[0]
        lab = np.full(Xv.shape, -1)
        if per_col_cuts:
            for j in range(Xv.shape[1]):
                m = ok[:, j]
                if m.sum() < 50:
                    continue
                cuts = np.quantile(Xv[m, j], [0.2, 0.4, 0.6, 0.8])
                lab[m, j] = np.searchsorted(cuts, Xv[m, j], side="right")
        else:
            m = ok
            cuts = np.quantile(Xv[m], [0.2, 0.4, 0.6, 0.8])
            lab[m] = np.searchsorted(cuts, Xv[m], side="right")
        S = np.zeros((D_, 5))
        C = np.zeros((D_, 5))
        for k in range(5):
            mk = (lab == k) & ok
            S[:, k] = np.where(mk, Yv, 0).sum(1)
            C[:, k] = mk.sum(1)
        keep = C.sum(1) > 0
        idx = Xs.index[keep]
        S, C = S[keep], C[keep]
        masks = day_masks(idx)
        res = {nm: ratio_boot(S[m], C[m], rng) for nm, m in masks.items()}
        return res

    def fmt_q_table(res, title):
        P(f"\n  {title}")
        rows = []
        for k in range(5):
            rows.append([f"Q{k + 1}" + ("(最低)" if k == 0 else "(最高)" if k == 4 else "")] +
                        [(f"{res[nm]['m'][k] * 1e4:+.1f} [{res[nm]['lo'][k] * 1e4:+.1f},{res[nm]['hi'][k] * 1e4:+.1f}] n={int(res[nm]['n'][k])}" if res[nm] else "-") for nm, _, _ in PERIODS])
        rows.append(["Q5−Q1"] + [(f"{res[nm]['d'] * 1e4:+.1f} [{res[nm]['dlo'] * 1e4:+.1f},{res[nm]['dhi'] * 1e4:+.1f}]" if res[nm] else "-") for nm, _, _ in PERIODS])
        table(["組"] + [nm for nm, _, _ in PERIODS], rows)

    studies = [
        ("E-1  第一小時 r1=T1030/T0930−1 → 其餘時段 r2=T1600/T1030−1", ex(LN[1]), ex(LN[7] - LN[1])),
        ("E-2  前段 T1530/T0930−1 → 最後半小時 T1600/T1530−1", ex(LN[6]), ex(LN[7] - LN[6])),
        ("E-3  跳空 T0930/PC−1 → 日內報酬 T1600/T0930−1", gap_s, ex(LN[7])),
    ]
    e_summary = []
    for ttl, X, Y in studies:
        P("\n" + "-" * 90)
        P(ttl)
        quint_stock_byday(X, Y, "個股（每日橫斷面分組）")
        res = quint_pooled(X, Y, U, "", False)
        fmt_q_table(res, "個股（不分日合併：全樣本五分位切點；區間為日區塊重抽）")
        e_summary.append((ttl, "個股合併", res["全期"]))
        # ETF 各自時間序列
        rows = []
        for s in E:
            r1 = quint_pooled(X, Y, [s], "", True)
            rows.append([s] + [(f"{r1[nm]['d'] * 1e4:+.1f} [{r1[nm]['dlo'] * 1e4:+.1f},{r1[nm]['dhi'] * 1e4:+.1f}]" if r1[nm] else "-") for nm, _, _ in PERIODS])
        P("\n  ETF 時間序列版（每檔以自己全期 X 的五分位切分）Q5−Q1 的後段報酬差 bp")
        table(["ETF"] + [nm for nm, _, _ in PERIODS], rows)
        resE = quint_pooled(X, Y, E, "", True)
        fmt_q_table(resE, "ETF 合併五檔（各自切點，每日加總）")
        e_summary.append((ttl, "ETF 合併", resE["全期"]))
        # SMH 及 SPY 單檔 Q 表
    P("\n  E 摘要（全期 Q5−Q1，bp [95% 區間]）")
    rows = []
    for ttl, nm, r in e_summary:
        rows.append([ttl.split("  ")[0] + " " + nm, f"{r['d'] * 1e4:+.1f} [{r['dlo'] * 1e4:+.1f},{r['dhi'] * 1e4:+.1f}]" if r else "-"])
    table(["研究", "Q5−Q1"], rows)

    # =============================================================== F
    P("\n" + "=" * 100)
    P("F  開盤後一小時的細節（5 分鐘線，約 60 個交易日，只當描述）")
    try:
        H5 = dl(U + E, C_5, args.refresh, "5 分鐘線", interval="5m", period="60d", prepost=False)
        k_list = [5, 10, 15, 30, 45, 60]
        recs = {}
        amp = {}
        for s in U + E:
            h = H5.get(s)
            if h is None or len(h) == 0 or s not in DY:
                continue
            h = h.dropna(subset=["Open", "Close"])
            ix = h.index.tz_localize(None) if getattr(h.index, "tz", None) is not None else h.index
            mins = ix.hour * 60 + ix.minute - 570
            keep = (mins >= 0) & (mins < 390) & (mins % 5 == 0)
            hk = h[keep]
            dts = ix[keep].normalize()
            bi = (mins[keep] // 5).astype(int)
            frame = pd.DataFrame({"d": dts, "b": bi, "O": hk["Open"].values, "H": hk["High"].values,
                                  "L": hk["Low"].values, "C": hk["Close"].values})
            for d, g in frame.groupby("d"):
                g = g.set_index("b")
                if 0 not in g.index or d not in DY[s].index:
                    continue
                dopen = DY[s].loc[d, "Open"]
                if not (dopen > 0) or abs(g.loc[0, "O"] / dopen - 1) > DROP_THRESH:
                    continue
                P0 = g.loc[0, "O"]
                r = {}
                for k in k_list:
                    b = k // 5 - 1
                    r[k] = g.loc[b, "C"] / P0 - 1 if b in g.index else np.nan
                recs[(s, d)] = r
                amp[(s, d)] = [((g.loc[b, "H"] - g.loc[b, "L"]) / g.loc[b, "O"]) if b in g.index else np.nan for b in range(12)]
        if not recs:
            P("  5 分鐘線不可用，略過。")
        else:
            R = pd.DataFrame(recs).T
            R.index = pd.MultiIndex.from_tuples(R.index, names=["s", "d"])
            dates5 = sorted(set(R.index.get_level_values("d")))
            P(f"  5 分鐘線日期：{dates5[0].date()} → {dates5[-1].date()}，{len(dates5)} 個交易日；通過開盤價檢查的檔日 {len(R)}。樣本只有約 60 日，區間很寬。")
            for gname, cols, minn in (("宇宙等權", U, MIN_UNI), ("ETF 等權(5)", E, MIN_ETF)):
                rows = []
                for k in k_list:
                    pv = R[k].unstack("s").reindex(columns=cols)
                    sr = pv.mean(axis=1)
                    sr[pv.notna().sum(axis=1) < minn] = np.nan
                    x = sr.dropna().values
                    st = one_stat(x, rng)
                    rows.append([f"開盤後 {k} 分", f"{cell_str(st)}", f"{fnum(st['t'], 1)}", st["n"]])
                P(f"\n  {gname}：相對 T0930 的平均報酬 bp")
                table(["時點", "平均bp [區間]", "NW t", "日數"], rows, indent="    ")
                A = pd.DataFrame(amp).T
                A.index = pd.MultiIndex.from_tuples(A.index, names=["s", "d"])
                Asel = A[A.index.get_level_values("s").isin(cols)]
                med = Asel.median(axis=0).values * 1e4
                P(f"    每 5 分鐘中位振幅 (High−Low)/Open bp（檔日合併 {len(Asel)}）：" +
                  ", ".join(f"{9 + (30 + 5 * b) // 60:02d}:{(30 + 5 * b) % 60:02d}={med[b]:.1f}" for b in range(12)))
    except Exception as e:
        P(f"  F 段失敗：{e}")

    # =============================================================== G
    P("\n" + "=" * 100)
    P("G  帳本裡有成交時間的單：若等到後面某時點才成交會差多少 bp（只印 bp／筆數）")
    P("   表頭註明：未做多重比較控制（約 80 列）、各組筆數小，只當描述，不能當因果；origin=unknown 多為 2026-07 以前、標籤不可靠。成交時間視為美東時間。")
    P("   口徑：買單 = 1 − 替代價 ÷ 成交價（固定金額，正 = 等到該時點買較便宜）；賣單 = 替代價 ÷ 成交價 − 1（正 = 等到該時點賣較高）。")
    try:
        L = led_t.copy()
        L["et"] = pd.to_datetime(L["exec_time"])
        L["d"] = L["et"].dt.normalize()
        L["m"] = L["et"].dt.hour * 60 + L["et"].dt.minute + L["et"].dt.second / 60
        L["px"] = L["split_adj_price"].where(L["split_adj_price"].notna(), L["price"]).astype(float)
        L["notional"] = L["notional"].astype(float)
        L["origin"] = L["origin"].fillna("unknown")
        n0 = len(L)
        P(f"  帳本非選擇權且有 exec_time 的列 {n0} 筆（年別：" + ", ".join(f"{y}:{n}" for y, n in L.groupby(L['d'].dt.year).size().items()) + "）")
        dpos = {d: i for i, d in enumerate(cal)}
        recs = []
        reasons = {"成交時間在常規盤外": 0, "成交日不在小時線日曆": 0, "該檔該日小時線無效": 0, "成交價不在當日小時線範圍(×0.98~×1.02)": 0}
        PX0 = PXd[0]
        for fid, (_, r) in enumerate(L.iterrows()):
            if r["m"] < 570 or r["m"] >= 960:
                reasons["成交時間在常規盤外"] += 1
                continue
            if r["d"] not in dpos or r["ysym"] not in idx_of:
                reasons["成交日不在小時線日曆"] += 1
                continue
            di, j = dpos[r["d"]], idx_of[r["ysym"]]
            if p.invalid[di, j] or np.isnan(PX0.iat[di, j]):
                reasons["該檔該日小時線無效"] += 1
                continue
            lo = np.nanmin(p.LO[:, di, j])
            hi = np.nanmax(p.HI[:, di, j])
            if not (lo * 0.98 <= r["px"] <= hi * 1.02):
                reasons["成交價不在當日小時線範圍(×0.98~×1.02)"] += 1
                continue
            alts = [(0, i) for i in range(1, 7) if 570 + 60 * i > r["m"]] + [(0, 7), (1, 0), (1, 1), (1, 7)]
            for (s_, i_) in alts:
                z = Zrel(s_, i_).iat[di, j]
                if np.isnan(z):
                    continue
                alt_px = PX0.iat[di, j] * math.exp(z)
                lab = (f"當日{TPL[i_]}" if s_ == 0 else f"次日{TPL[i_]}")
                buy = r["side"] == "BOUGHT"
                v = (1 - alt_px / r["px"]) if buy else (alt_px / r["px"] - 1)
                recs.append(dict(side="買" if buy else "賣", origin=r["origin"], d=r["d"], alt=lab, v=v * 1e4, w=r["notional"],
                                 hr=int(r["m"] // 60), tick=r["ysym"], fid=fid))
        n_used = len({x["fid"] for x in recs})
        P("  剔除：" + "；".join(f"{k} {v} 筆" for k, v in reasons.items()))
        R = pd.DataFrame(recs)
        # 唯一成交筆數（至少有一個替代時點可算）
        P(f"  至少有一個替代時點可算的成交筆數 {n_used}（扣掉上列剔除後）")
        alt_order = [f"當日{TPL[i]}" for i in range(1, 8)] + ["次日09:30", "次日10:30", "次日16:00"]
        # 成交時段分布
        if len(R):
            first = R.drop_duplicates(["fid"])
            P("  成交時段分布（筆數，依成交整點；買／賣）：")
            hr_tab = first.groupby(["side", "hr"]).size().unstack(fill_value=0)
            table(["方向"] + [f"{h}時" for h in hr_tab.columns], [[sd] + [int(x) for x in hr_tab.loc[sd]] for sd in hr_tab.index], indent="    ")

        def cl_boot(vals, w, days, rng_):
            vals = np.asarray(vals, float)
            w = np.asarray(w, float)
            um, inv = np.unique(np.asarray(days), return_inverse=True)
            M_ = len(um)
            if M_ < 3:
                return (np.nan, np.nan), (np.nan, np.nan)
            sw = np.bincount(inv, weights=w * vals)
            sww = np.bincount(inv, weights=w)
            sx = np.bincount(inv, weights=vals)
            sn = np.bincount(inv).astype(float)
            ix_ = rng_.integers(0, M_, size=(NBOOT, M_))
            with np.errstate(invalid="ignore", divide="ignore"):
                wm = sw[ix_].sum(1) / sww[ix_].sum(1)
                em = sx[ix_].sum(1) / sn[ix_].sum(1)
            return tuple(np.nanpercentile(wm, [2.5, 97.5])), tuple(np.nanpercentile(em, [2.5, 97.5]))

        for side in ("買", "賣"):
            for org in ("system", "user", "unknown", "全部"):
                g = R[(R.side == side) & ((R.origin == org) if org != "全部" else True)]
                if len(g) == 0:
                    continue
                rows = []
                for a in alt_order:
                    x = g[g.alt == a]
                    if len(x) == 0:
                        continue
                    wci, eci = cl_boot(x.v.values, x.w.values, x.d.values, rng)
                    wm = np.average(x.v.values, weights=x.w.values)
                    def _ci(c):
                        return "[n/a]" if np.isnan(c[0]) else f"[{c[0]:+.1f},{c[1]:+.1f}]"
                    contrib = x.v * x.w
                    if len(x) > 3:
                        keep_ = x.drop(contrib.abs().nlargest(3).index)
                        drop3 = f"{np.average(keep_.v.values, weights=keep_.w.values):+.1f}/{keep_.v.mean():+.1f}"
                    else:
                        drop3 = "-"
                    byd = contrib.groupby(x.d).sum().abs().sort_values(ascending=False)
                    top3 = f"{byd.iloc[:3].sum() / byd.sum() * 100:.0f}%" if byd.sum() > 0 else "-"
                    rows.append([a, len(x), x.d.nunique(), f"{wm:+.1f} {_ci(wci)}", f"{x.v.mean():+.1f} {_ci(eci)}",
                                 f"{x.v.median():+.1f}", f"{(x.v > 0).mean() * 100:.0f}%", drop3, top3])
                if side == "買":
                    expl = "（正 = 若等到該時點才買，會買得比實際便宜）"
                else:
                    expl = "（正 = 若等到該時點才賣，會賣得比實際高）"
                P(f"\n  {side}單 × origin={org}  {expl}")
                table(["替代時點", "筆數", "成交日數", "金額加權bp [區間]", "等權bp [區間]", "中位bp", ">0比例", "去掉最大3筆(加權/等權)", "前3成交日占比"], rows, indent="    ")
        P(f"\n  註：區間以「成交日」為叢重抽 {NBOOT:,} 次；各替代時點只含成交時間在其之前的單，筆數隨之減少；"
          "同一筆單的各替代時點彼此高度相關，列間不是獨立樣本。「去掉最大3筆」= 去掉 |bp × 成交金額| 最大的 3 筆後的金額加權／等權平均；"
          "「前3成交日占比」= 依成交日加總 bp × 金額後，絕對值最大的 3 天占全部絕對值的比例。")
    except Exception as e:
        import traceback
        P(f"  G 段失敗：{e}")
        P(traceback.format_exc())

    P("\n" + "=" * 100)
    P(f"全部完成，耗時 {time.time() - t0:.0f} 秒。")
    _fh.close()


if __name__ == "__main__":
    main()
