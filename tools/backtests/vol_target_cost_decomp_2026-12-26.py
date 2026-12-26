"""vol_target_cost_decomp_2026-12-26.py — 波動目標「少賺」拆成：少參與上漲／少承受下跌／交易成本
（2026-12-26；對照 Lai，SSRN 7600220：標普 500 2012–2024 年波動目標每年少賺約 4.05 個百分點，來源是少參與上漲，交易成本只有 0.43）

只描述、不下結論、不改任何規則。A 段把 vol_target_robustness_2026-11-20.py 的回測做同一個拆解；B 段把配置政策影子帳
（research/policy-shadow.jsonl，tools/policy_shadow.py 只讀、不執行 update／--rebuild）做同一個拆解的原型。

A 段 定義（e_t = 當日實際曝險（已 shift）、r_t = 標的日報酬、rf_t = 無風險日報酬、c_t = |Δe_t|×0.001；
策略日報酬 x_t = e_t r_t + (1−e_t) rf_t − c_t；全部年化成百分點 = 日均 ×252×100）：
  G  = mean(r_t − x_t)                              算術差距
  U  = mean((1−e_t)·max(r_t − rf_t, 0))             少參與上漲
  D  = mean((1−e_t)·max(rf_t − r_t, 0))             少承受下跌
  C  = mean(c_t)                                    交易成本     → 恆等式 G = U − D + C
  S  = (1−ē)·mean(r_t − rf_t)                       少抱（固定部分）
  Tm = −cov(e_t, r_t − rf_t)（母體共變異）         什麼時候少抱  → 恆等式 U − D = S + Tm
  ΔCAGR = CAGR_BH − CAGR_VT；V = ½(σ²_BH − σ²_VT)（年化變異數，母體）；殘差 = ΔCAGR − (G − V)
  日上漲捕捉 = Σ e r⁺ / Σ r⁺、日下跌捕捉 = Σ e r⁻ / Σ r⁻；月頻版 = 上（下）漲月策略報酬合計 ÷ 買進持有合計（含時段首尾不完整月）
  U、D 落點：(a) 依「前一日收盤在 200 日線上／下」（用 t−1 的狀態，避免偷看當日）；(b) 依「前 20 日實現波動（t−1 為止）」
  的標的全期五分位；(c) 依年份。(a)(b) 的 U、D 是對全時段 U、D 的貢獻（各格加總 = U、D）。
窗：標的全期、2009 前、2010 後；SPY 另加 2012-01-01～2024-12-31（對照 Lai；這一窗再加目標 10%、12%——SPY 這段全期實現波動 16.4%、20 日波動中位數 11.8%、
我們的曝險上限 1.0、不開槓桿，Lai 的設計未知，只是粗略對照）。

B 段 見該段註解與輸出內的定義。

用法：python3 tools/backtests/vol_target_cost_decomp_2026-12-26.py   （價格快取 tools/backtests/data/vol_target_cost_decomp_2026-12-26.prices.csv，刪掉會重抓）
輸出：stdout，並寫 tools/backtests/data/vol_target_cost_decomp_2026-12-26.out.txt

首跑結論（2026-12-26；Opus 獨立重算 A、B 段抽查格全部一致）：
- 少賺的就是「抱得少」：主表 42 格有 35 格的上漲日與下跌日捕捉率相差 <1pp。U 是 G 的 4.6–50 倍（半導體全期目標 15%：U 111.65、D 102.63、G 9.20），
  單列「少參與上漲」會讓人以為只少賺漲的日子。Lai 的說法在這份資料裡與「平均曝險較低」分不出來。
- 交易成本 0.01–0.23pp／年（成本加倍最大 0.89pp），佔 G 的 1–17%。SPY 2012–2024 目標 10%：U−D 4.36、C 0.23（Lai 4.05／0.43；設計不同不可直接比：
  我們不開槓桿、週調、有 10pp 不調整區）。
- 時機項 Tm 在 36 格（三標的 × 三時段 × 四目標）有 28 格為正（＝時機讓波動目標小幅吃虧），8 個負值全在 QQQ 全期與 2009 前、靠 2000／2002／2008 三年。
  好處不在報酬，在波動拖累（V）與回撤。
- 「變動 <10pp 不調整」會讓曝險卡在九成多回不到滿倉：SPY 目標 30% 在 94.0% 卡了 2,062 個交易日；SPY 目標 25／30% 的少抱有 62–84% 來自這個。
  這條在政策影子帳的登記條件裡（STEP），不能改，裁決時要記得。
- 影子帳登記後 22 日：vt25 相對 actual 少 5.6pp ＝ U 9.10 − D 5.83 + C 0.01 + 閒置去處 2.32；U−D 的重抽 95% 區間 −4.0～+10.4pp，含 0。
  vt25_r15 的差距主要是信念桶／認列桶組成（−3.47pp），不在 U、D 裡。
- 裁決：影子摘要不加「少參與」「交易成本」兩欄（成本恆近 0、U 單列誤導、既有的「同曝險固定配置」對照行已回答時機有無貢獻）。
- 順帶查到 policy_shadow.py 對停泊格一律套 VOO 報酬，11/23 起持有的 QQQ 被當成 VOO，actual 登記後到 12/23 少算 0.21pp。
  同日已修（用戶「修好他」）；上面 B 段的數字是修正前的紀錄算的，重跑後 actual 相對各線的差距會多約 0.2pp（全落在「閒置去處」那一項）。
"""
import json, sys, warnings
from pathlib import Path
import numpy as np, pandas as pd
warnings.filterwarnings('ignore')

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DATA = HERE / 'data'; DATA.mkdir(exist_ok=True)
CACHE = DATA / 'vol_target_cost_decomp_2026-12-26.prices.csv'
OUT = DATA / 'vol_target_cost_decomp_2026-12-26.out.txt'
K = 252 * 100.0
_buf = []
def P(s=''):
    print(s); _buf.append(str(s))

# ───────────────────────── A 段：資料與曝險（照抄 robustness 腳本） ─────────────────────────
if CACHE.exists():
    raw = pd.read_csv(CACHE, index_col=0, parse_dates=True)
else:
    import yfinance as yf
    raw = yf.download(['^SOX', 'SMH', 'QQQ', 'SPY', '^IRX'], period='max', progress=False, auto_adjust=True)['Close']
    raw.to_csv(CACHE)
rfa = (raw['^IRX']/100/252).ffill()

def expo(ret, price, target, lb, trend, thr=0.10):
    vol = ret.rolling(lb).std()*np.sqrt(252); rw = (target/vol).clip(upper=1.0).fillna(1.0)
    wk = rw.where(rw.index.weekday==4).ffill().fillna(1.0); held=[1.0]
    for v in wk.iloc[1:]: held.append(v if abs(v-held[-1])>=thr else held[-1])
    e = pd.Series(held, index=ret.index)
    if trend: e = e*(price > price.rolling(200).mean()).astype(float).replace(0.0,0.5)
    return e.shift(1).fillna(1.0)

sox = raw['^SOX'].dropna(); rs = raw['SMH'].pct_change().reindex(sox.index); rs = rs.where(rs.notna(), sox.pct_change()).fillna(0)
ASSETS = {'半導體（1998-04→）': (rs['1998-04-09':], sox, rs),
          'QQQ（2000-11→）': (raw['QQQ'].pct_change().dropna()['2000-11-01':], raw['QQQ'].dropna(), raw['QQQ'].pct_change().fillna(0)),
          'SPY（1994→）': (raw['SPY'].pct_change().dropna()['1994-01-03':], raw['SPY'].dropna(), raw['SPY'].pct_change().fillna(0))}
BASE_T = (0.15, 0.20, 0.25, 0.30)
LAI_WIN = '2012–2024'

def cagr(r): return np.prod(1+r)**(252/len(r)) - 1

def analyze(r, rf, e, c, dates, ma_up, vq):
    """r,rf,e,c 為已套窗的 numpy；dates 為窗內 DatetimeIndex；ma_up 為 t−1 在 200 日線上（1/0/nan）；vq 為波動五分位 1..5/nan。"""
    n = len(r); x = e*r + (1-e)*rf - c; y = r - rf
    G = (r-x).mean()*K; Uv = (1-e)*np.maximum(y, 0); Dv = (1-e)*np.maximum(-y, 0)
    U = Uv.mean()*K; D = Dv.mean()*K; C = c.mean()*K
    ebar = e.mean(); S = (1-ebar)*y.mean()*K; Tm = -np.mean((e-ebar)*(y-y.mean()))*K
    cbh, cvt = cagr(r), cagr(x)
    V = 0.5*(r.var()*252 - x.var()*252)*100      # 年化變異數（母體，ddof=0）的一半，轉成百分點
    rp = np.maximum(r, 0); rn = np.minimum(r, 0)
    upc = (e*rp).sum()/rp.sum(); dnc = (e*rn).sum()/rn.sum()
    mon = dates.to_period('M')
    bhm = pd.Series(1+r, index=mon).groupby(level=0).prod()-1; vtm = pd.Series(1+x, index=mon).groupby(level=0).prod()-1
    up = bhm > 0; dn = bhm < 0
    upm = vtm[up].sum()/bhm[up].sum(); dnm = vtm[dn].sum()/bhm[dn].sum()
    yrs = n/252
    dabs = c/0.001      # |Δe|（時段第一天的調整以全序列的前一日計；c = |Δe|×0.001）
    res = dict(n=n, ebar=ebar*100, G=G, U=U, D=D, C=C, ident1=G-(U-D+C), S=S, Tm=Tm, ident2=(U-D)-(S+Tm),
               cbh=cbh*100, cvt=cvt*100, dcagr=(cbh-cvt)*100, V=V, GmV=G-V, ident3=(cbh-cvt)*100-(G-V),
               upc=upc*100, dnc=dnc*100, upm=upm*100, dnm=dnm*100, adj=(dabs > 1e-9).sum()/yrs, turn=dabs.sum()/yrs*100,
               cost={bp: dabs.mean()*bp/1e4*K for bp in (2, 5, 10, 20)})
    # (a) 200 日線上／下
    a = {}
    ok = ~np.isnan(ma_up)
    for nm, sel in (('線上', ok & (ma_up == 1)), ('線下', ok & (ma_up == 0)), ('無資料', ~ok)):
        a[nm] = dict(share=sel.mean()*100, U=Uv[sel].sum()/n*K, D=Dv[sel].sum()/n*K, ebar=(e[sel].mean()*100 if sel.any() else np.nan))
    res['a'] = a
    # (b) 波動五分位
    b = {}
    for q in (1, 2, 3, 4, 5):
        sel = (vq == q)
        b[q] = dict(share=sel.mean()*100, U=Uv[sel].sum()/n*K, D=Dv[sel].sum()/n*K, ebar=(e[sel].mean()*100 if sel.any() else np.nan))
    sel = np.isnan(vq); b['無資料'] = dict(share=sel.mean()*100, U=Uv[sel].sum()/n*K, D=Dv[sel].sum()/n*K, ebar=(e[sel].mean()*100 if sel.any() else np.nan))
    res['b'] = b
    # (c) 年份：該年內的年化 U−D
    ud = pd.Series(Uv-Dv, index=dates); yr = ud.groupby(ud.index.year)
    res['c'] = pd.DataFrame({'UD': yr.mean()*K, 'days': yr.size(),
                             'U': pd.Series(Uv, index=dates).groupby(ud.index.year).mean()*K, 'D': pd.Series(Dv, index=dates).groupby(ud.index.year).mean()*K})
    return res

results = []   # (asset, win, tg, lb, tr, res)
for nm, (r, price, rfull) in ASSETS.items():
    rf = rfa.reindex(r.index).ffill().fillna(0.03/252); idx = r.index
    rv = r.to_numpy(copy=True); rfv = rf.to_numpy(copy=True)
    ma_up_full = (price > price.rolling(200).mean()).where(price.rolling(200).mean().notna()).astype(float).shift(1).reindex(idx).to_numpy()
    vol_prev = (rfull.rolling(20).std()*np.sqrt(252)).shift(1).reindex(idx)
    vq_full = (pd.qcut(vol_prev, 5, labels=False)+1).to_numpy(dtype=float)
    wins = {'全期': np.asarray(idx >= idx[0]), '2009 前': np.asarray(idx < '2010-01-01'), '2010 後': np.asarray(idx >= '2010-01-01')}
    if nm.startswith('SPY'): wins[LAI_WIN] = np.asarray((idx >= '2012-01-01') & (idx <= '2024-12-31'))
    for wn, m in wins.items():
        tgs = list(BASE_T) + ([0.10, 0.12] if wn == LAI_WIN else [])
        for tg in tgs:
            for lb in (20, 60):
                for tr in (False, True):
                    e = expo(rfull, price, tg, lb, tr).reindex(idx).fillna(1.0).to_numpy(copy=True)
                    c = np.zeros(len(e)); c[1:] = np.abs(np.diff(e))*0.001
                    res = analyze(rv[m], rfv[m], e[m], c[m], idx[m], ma_up_full[m], vq_full[m])
                    results.append((nm, wn, tg, lb, tr, res))

def sel(main=True):
    out = []
    for t in results:
        is_main = (t[3] == 20 and not t[4] and t[2] in BASE_T)
        if main == is_main: out.append(t)
    return out
def tag(t): return f'{t[0].split("（")[0]:<4}{t[1]:<14}T{t[2]*100:>3.0f} L{t[3]:<2}{"趨勢" if t[4] else "    "}'

def table_a1(rows):
    P('標的 時段            目標 回看  ｜  ē%  ｜   G    U    D    C ｜ G−(U−D+C) ｜   S   Tm ｜ (U−D)−(S+Tm)')
    for t in rows:
        s = t[5]; P(f'{tag(t)}｜{s["ebar"]:5.1f}｜{s["G"]:6.2f} {s["U"]:5.2f} {s["D"]:5.2f} {s["C"]:5.2f}｜{s["ident1"]:11.2e}｜{s["S"]:6.2f} {s["Tm"]:6.2f}｜{s["ident2"]:12.2e}')
def table_a2(rows):
    P('標的 時段            目標 回看  ｜CAGR_BH CAGR_VT ΔCAGR｜    V   G−V  ΔCAGR−(G−V)｜日上捕捉 日下捕捉 月上捕捉 月下捕捉｜調整次/年 年換手%')
    for t in rows:
        s = t[5]; P(f'{tag(t)}｜{s["cbh"]:7.2f} {s["cvt"]:7.2f} {s["dcagr"]:6.2f}｜{s["V"]:5.2f} {s["GmV"]:6.2f} {s["ident3"]:9.2f}｜{s["upc"]:7.1f} {s["dnc"]:7.1f} {s["upm"]:7.1f} {s["dnm"]:7.1f}｜{s["adj"]:8.1f} {s["turn"]:7.0f}')
def table_a3(rows):
    P('標的 時段            目標 回看  ｜ C@2bp  C@5bp  C@10bp C@20bp（pp／年）')
    for t in rows:
        s = t[5]; P(f'{tag(t)}｜{s["cost"][2]:6.2f} {s["cost"][5]:6.2f} {s["cost"][10]:6.2f} {s["cost"][20]:6.2f}')

P('=' * 110)
P('A 段　波動目標少賺的拆解（單位：百分點／年，除另有標示）')
P('=' * 110)
P('定義見腳本 docstring。G = 買進持有日報酬 − 策略日報酬 的年化算術均值；U 少參與上漲、D 少承受下跌、C 交易成本，G = U − D + C。')
P('主表 = 無趨勢濾網、回看 20 日、目標 15／20／25／30%（影子帳用的是回看 20 日）；SPY 2012–2024 窗另加目標 10／12%。')
main_rows = sel(True)
# 主表：SPY 2012–2024 窗的 10／12 目標也放進主表
main_rows += [t for t in results if t[1] == LAI_WIN and t[3] == 20 and not t[4] and t[2] in (0.10, 0.12)]
main_rows.sort(key=lambda t: (list(ASSETS).index(t[0]), ['全期', '2009 前', '2010 後', LAI_WIN].index(t[1]), t[2]))
P(); P('【A1 主表】分解與恆等式'); table_a1(main_rows)
P(); P('【A2 主表】幾何、參與率、調整頻率'); table_a2(main_rows)
P(); P('【A3 主表】成本敏感度（C 在不同單邊成本下）'); table_a3(main_rows)

P(); P('-' * 110)
P(f'【對照 Lai】{LAI_WIN}（2012-01-01～2024-12-31），無趨勢、回看 20 日。Lai：波動目標每年少賺約 4.05pp（歸因少參與上漲）、交易成本 0.43pp。')
P('註：不知道 Lai 的目標值、曝險上限與成本假設；我們的曝險上限 1.0（不開槓桿）、成本 10bp（單邊，乘 |Δe|）。')
for t in sorted([t for t in results if t[1] == LAI_WIN and t[3] == 20 and not t[4]], key=lambda t: t[2]):
    s = t[5]
    P(f'  目標 {t[2]*100:>3.0f}%：ē {s["ebar"]:5.1f}%｜U {s["U"]:5.2f}｜D {s["D"]:5.2f}｜U−D {s["U"]-s["D"]:5.2f}｜C {s["C"]:5.2f}｜G {s["G"]:5.2f}｜（Lai：4.05／0.43）')

# ───── U、D 落點 ─────
P(); P('=' * 110); P('A 段　U、D 落在哪裡（主格：無趨勢、回看 20 日；數字為對該時段年化 U、D 的貢獻，各格加總 = U、D）'); P('=' * 110)
for t in main_rows:
    s = t[5]
    P(f'\n{tag(t)}  U {s["U"]:.2f}  D {s["D"]:.2f}  U−D {s["U"]-s["D"]:.2f}')
    P('  (a) 200 日線（前一日收盤）：')
    for k, v in s['a'].items():
        P(f'      {k:<4} 占日數 {v["share"]:5.1f}%｜平均曝險 {v["ebar"]:5.1f}%｜U {v["U"]:5.2f}｜D {v["D"]:5.2f}｜U−D {v["U"]-v["D"]:5.2f}')
    P('  (b) 前 20 日實現波動五分位（Q1 最低…Q5 最高；分位為該標的全期）：')
    for k, v in s['b'].items():
        P(f'      Q{k}  占日數 {v["share"]:5.1f}%｜平均曝險 {v["ebar"]:5.1f}%｜U {v["U"]:5.2f}｜D {v["D"]:5.2f}｜U−D {v["U"]-v["D"]:5.2f}' if k != '無資料' else
          f'      無資料 占日數 {v["share"]:5.1f}%｜U {v["U"]:5.2f}｜D {v["D"]:5.2f}')
P(); P('  (c) 依年份 U−D（該年內年化，pp；括號為該年天數）——只對「全期」與「SPY 2012–2024」兩個時段列：最大五年與最小五年')
for t in main_rows:
    if t[1] not in ('全期', LAI_WIN): continue
    cdf = t[5]['c']; hi = cdf.sort_values('UD', ascending=False).head(5); lo = cdf.sort_values('UD').head(5)
    P(f'\n{tag(t)}')
    P('      最大五年：' + '；'.join(f'{y} {v.UD:+.1f}（U {v.U:.1f}／D {v.D:.1f}，{int(v.days)}天）' for y, v in hi.iterrows()))
    P('      最小五年：' + '；'.join(f'{y} {v.UD:+.1f}（U {v.U:.1f}／D {v.D:.1f}，{int(v.days)}天）' for y, v in lo.iterrows()))

# ───── 附表 ─────
P(); P('=' * 110); P('A 段附表　其餘格子（回看 60 日；有 200 日線半倉的趨勢版；全部目標與時段）'); P('=' * 110)
app = sorted([t for t in results if not (t[3] == 20 and not t[4] and t[2] in BASE_T) and not (t[1] == LAI_WIN and t[3] == 20 and not t[4] and t[2] in (0.10, 0.12))],
             key=lambda t: (list(ASSETS).index(t[0]), ['全期', '2009 前', '2010 後', LAI_WIN].index(t[1]), t[4], t[3], t[2]))
P(); P('【附 A1】'); table_a1(app)
P(); P('【附 A2】'); table_a2(app)
P(); P('【附 A3】'); table_a3(app)
mx1 = max(abs(t[5]['ident1']) for t in results); mx2 = max(abs(t[5]['ident2']) for t in results)
P(); P(f'恆等式殘差（全部 {len(results)} 格）：max|G−(U−D+C)| = {mx1:.2e}；max|(U−D)−(S+Tm)| = {mx2:.2e}；'
      f'max|ΔCAGR−(G−V)| = {max(abs(t[5]["ident3"]) for t in results):.2f}pp（幾何近似殘差，非恆等式）')

# ───────────────────────── B 段：政策影子帳 ─────────────────────────
P(); P('=' * 110); P('B 段　配置政策影子帳的同一拆解（原型；只讀 research/policy-shadow.jsonl，不執行 policy_shadow.py update／--rebuild）'); P('=' * 110)
COST = 0.001
rows = [json.loads(l) for l in (ROOT/'research'/'policy-shadow.jsonl').read_text().splitlines() if l.strip()]
df = pd.DataFrame({'date': [r['date'] for r in rows], 'pre': [r['pre'] for r in rows]})
for k in ('r_s', 'r_conv', 'r_harv', 'r_voo', 'r_sgov', 'w_s', 'w_voo', 'conv_share', 'cf'):
    df[k] = [r[k] for r in rows]
df['breaker'] = [r['breaker'] for r in rows]
LINES = ['actual', 'park_sgov', 'vt20', 'vt25', 'vt30', 'vt25_voo', 'vt25_r15']
for l in LINES:
    df['nav_'+l] = [r['nav'][l] for r in rows]; df['exp_'+l] = [r['exp'][l] for r in rows]
for l in ('vt20', 'vt25', 'vt30', 'vt25_voo'):
    df['held_'+l] = [r['held'][l] for r in rows]
df = df.reset_index(drop=True); N = len(df)
P(f'讀入 {N} 列：{df.date.iloc[0]} ～ {df.date.iloc[-1]}；pre=true {int(df.pre.sum())} 列（含登記日 2026-11-20）、pre=false {int((~df.pre).sum())} 列。')
P('工具實際算法（從 policy_shadow.py step_day 讀出）：')
P('  ‧ 第 d 列的 exp[vt*]＝前一列 held（上一個週五收盤決定、變動 ≥10 個百分點才換），當日 d 生效；日報酬 = e·r_s + (1−e)·r_閒置 − 0.001·|e_d − e_{d−1}|，')
P('    閒置去處 = SGOV（vt20/25/30）或 VOO（vt25_voo）。成本在調整生效的當天扣。')
P('  ‧ vt25_r15：e = 前一列 held[vt25]；cs = 列內 conv_share（前一日收盤的信念占比）；熔斷（列內 breaker，前一日）時 cf = max(前一列 cf, e)，否則 cf = e；')
P('    hf = clip((e − cs·cf)/(1−cs), 0, 1)（cs≥0.999 時 0）；real = cs·cf + (1−cs)·hf；日報酬 = cs·cf·r_conv + (1−cs)·hf·r_harv + (1−real)·r_sgov − 0.001·|real − 前一列 real|。')
P('  ‧ actual：日報酬 = w_s·r_s + w_voo·r_voo + w_cl·r_sgov + w_other·r_other，w 為前一日收盤的比重（列內 w_s、w_voo 即此），不扣成本、現金（不在 w 內的餘額）報酬 0。')
P('    jsonl 沒存 w_cl、w_other、r_other，所以 actual 只能部分重建（見下）。park_sgov = 同 actual 但 VOO 與現金類比重放 SGOV。')
P('  ‧ 第 1 列（2026-06-01）的前一日曝險（暖機期）沒存，所以重建與拆解從第 2 列起；各期的基準淨值＝前一期最後一列（pre 期基準＝第 1 列；post 期基準＝2026-11-20 那一列，與 status 同）。')

r_s, r_voo, r_sg = df.r_s.values, df.r_voo.values, df.r_sgov.values
rc, rh = df.r_conv.values, df.r_harv.values
# ---- 1. 重建 ----
recon = {}   # 每線：重建的日報酬（第 2 列起，index 1..N-1）、stock leg、有效曝險、成本、idle 去處
e_ = {}; stk = {}; cst = {}; idl = {}
for l in ('vt20', 'vt25', 'vt30', 'vt25_voo'):
    e = df['exp_'+l].values; e_[l] = e
    stk[l] = e*r_s; cst[l] = np.r_[np.nan, COST*np.abs(np.diff(e))]; idl[l] = r_sg if l != 'vt25_voo' else r_voo
# vt25_r15
real = df['exp_vt25_r15'].values; e_['vt25_r15'] = real
cf_rec = np.full(N, np.nan); real_rec = np.full(N, np.nan); stk15 = np.full(N, np.nan)
for i in range(1, N):
    e = df['held_vt25'].values[i-1]; cs = df.conv_share.values[i]
    cf = max(df.cf.values[i-1], e) if df.breaker.values[i] else e
    hf = 0.0 if cs >= 0.999 else float(np.clip((e - cs*cf)/(1-cs), 0.0, 1.0))
    cf_rec[i] = cf; real_rec[i] = cs*cf + (1-cs)*hf; stk15[i] = cs*cf*rc[i] + (1-cs)*hf*rh[i]
stk['vt25_r15'] = stk15; cst['vt25_r15'] = np.r_[np.nan, COST*np.abs(np.diff(real))]; idl['vt25_r15'] = r_sg
P(); P('【B1 對帳】用 jsonl 欄位重建各線 nav，對比 jsonl 內的 nav（第 2 列起，共 %d 日）' % (N-1))
P('  單步 = 用「jsonl 前一列的 nav」乘當日重建報酬，與當日 nav 比；鏈式 = 從第 1 列 nav 起連乘重建報酬，與各日 nav 比（含四捨五入的累積）。')
P('線                    ｜單步最大相對誤差｜單步發生日   ｜鏈式最大相對誤差｜鏈式發生日   ｜期末重建 nav／jsonl nav')
nav_obs = {l: df['nav_'+l].values for l in LINES}
ret_obs = {l: nav_obs[l][1:]/nav_obs[l][:-1]-1 for l in LINES}   # 第 2 列起（長度 N−1）
ret_rec = {}
for l in ('vt20', 'vt25', 'vt30', 'vt25_voo'):
    ret_rec[l] = (stk[l] + (1-e_[l])*idl[l] - cst[l])[1:]
ret_rec['vt25_r15'] = (stk15 + (1-real)*r_sg - cst['vt25_r15'])[1:]
for l in ('vt20', 'vt25', 'vt30', 'vt25_voo', 'vt25_r15'):
    one = nav_obs[l][:-1]*(1+ret_rec[l]); err1 = np.abs(one/nav_obs[l][1:]-1)
    ch = nav_obs[l][0]*np.cumprod(1+ret_rec[l]); errc = np.abs(ch/nav_obs[l][1:]-1)
    P(f'{l:<22}｜{err1.max():17.2e}｜{df.date.values[1+err1.argmax()]:<13}｜{errc.max():17.2e}｜{df.date.values[1+errc.argmax()]:<13}｜{ch[-1]/nav_obs[l][-1]:.6f}')
# vt25_r15 的 exp／cf 重建
P(f'  vt25_r15 的 exp 重建 vs jsonl exp：最大絕對誤差 {np.nanmax(np.abs(real_rec[1:]-real[1:])):.2e}；cf 重建 vs jsonl cf：最大絕對誤差 {np.nanmax(np.abs(cf_rec[1:]-df.cf.values[1:])):.2e}')
# vt 線 exp 與 held 的一致性：exp[d] 應等於 held[d−1]
for l in ('vt20', 'vt25', 'vt30', 'vt25_voo'):
    d = np.abs(df['exp_'+l].values[1:] - df['held_'+l].values[:-1]).max()
    P(f'  {l}：max|exp[d] − held[d−1]| = {d:.2e}（確認 exp 是當日生效、held 是收盤後決定的下一日曝險）')
# actual
w_s, w_voo = df.w_s.values, df.w_voo.values
rem_a = ret_obs['actual'] - (w_s[1:]*r_s[1:] + w_voo[1:]*r_voo[1:])
rem_hat = (1-w_s[1:]-w_voo[1:])*r_sg[1:]
P(f'  actual：jsonl 沒有 w_cl／w_other／r_other。用 w_s、w_voo 重建 w_s·r_s + w_voo·r_voo，與觀察日報酬的差 = w_cl·r_sgov + w_other·r_other：')
P(f'    日差 平均 {rem_a.mean():.2e}、最大絕對 {np.abs(rem_a).max():.2e}（發生 {df.date.values[1+np.abs(rem_a).argmax()]}）；若餘額全放 SGOV 的上限 (1−w_s−w_voo)·r_sgov 平均 {rem_hat.mean():.2e}、最大 {rem_hat.max():.2e}')
top = np.argsort(-np.abs(rem_a))[:5]
P('    餘額絕對值最大的五天（日期｜餘額｜w_s｜w_voo｜r_s｜r_voo｜r_sgov）：' + '；'.join(f'{df.date.values[1+i]}｜{rem_a[i]:+.2e}｜{w_s[1+i]:.4f}｜{w_voo[1+i]:.4f}｜{r_s[1+i]:+.4f}｜{r_voo[1+i]:+.4f}｜{r_sg[1+i]:.5f}' for i in top))
P(f'    餘額 > 5e-5 的天數 {(np.abs(rem_a) > 5e-5).sum()} / {len(rem_a)}；餘額為負的天數 {(rem_a < -2e-6).sum()}（若餘額只是 SGOV 類 w_cl·r_sgov 不會為負）')
ch_a = nav_obs['actual'][0]*np.cumprod(1+(w_s[1:]*r_s[1:] + w_voo[1:]*r_voo[1:]))
P(f'    只用 w_s、w_voo 的鏈式重建 nav 對 jsonl nav：最大相對誤差 {np.abs(ch_a/nav_obs["actual"][1:]-1).max():.2e}，期末 {ch_a[-1]:.4f} vs {nav_obs["actual"][-1]:.4f}')
# park_sgov − actual
dpa = (nav_obs['park_sgov'][1:]/nav_obs['park_sgov'][:-1]) - (nav_obs['actual'][1:]/nav_obs['actual'][:-1])
pred = -w_voo[1:]*(r_voo[1:]-r_sg[1:])
P(f'  park_sgov 日報酬 − actual 日報酬 應 = −w_voo·(r_voo − r_sgov)（其餘項相消）：最大絕對誤差 {np.abs(dpa-pred).max():.2e}（日報酬層級，nav 四捨五入 4 位的量級約 1e-6）')
ret_rec['park_sgov'] = ret_obs['actual'] + pred   # 以 actual 觀察值加 VOO 差重建
one = nav_obs['park_sgov'][:-1]*(1+ret_obs['park_sgov']);
ch_p = nav_obs['park_sgov'][0]*np.cumprod(1+ret_rec['park_sgov'])
P(f'  park_sgov 以 (actual 觀察日報酬 − w_voo·(r_voo−r_sgov)) 鏈式重建：最大相對誤差 {np.abs(ch_p/nav_obs["park_sgov"][1:]-1).max():.2e}')

# ---- 2. 拆解 ----
def decompose(l, mask, ref):
    """回傳 dict：各項日報酬差的加總（百分點）。gap = ret_actual − ret_line（第 2 列起 mask 內的日子）。
    ref = 閒置去處參考報酬序列（長度 N）。"""
    i0 = 1
    ra = ret_obs['actual']; rl = ret_obs[l]            # 觀察
    sl = slice(i0, None)
    ws = w_s[sl]; rs_ = r_s[sl]; rr = ref[sl]
    if l == 'park_sgov':
        e = ws; stock_k = ws*rs_; cost = np.zeros(N-1)
        Ok = rl - stock_k - (1-e)*rr      # park_sgov 的閒置差異（相對參考）由觀察值求得
    else:
        e = e_[l][sl]; stock_k = stk[l][sl]; cost = cst[l][sl]
        idle = idl[l][sl]
        Ok = (stock_k - e*rs_) + (1-e)*(idle - rr)
        if l == 'vt25_r15': Ok = (stock_k - e*rs_) + (1-e)*(r_sg[sl] - rr)
    Oa = ra - ws*rs_ - (1-ws)*rr
    x = rs_ - rr
    up = (ws-e)*np.maximum(x, 0); dn = (ws-e)*np.maximum(-x, 0)
    other = Oa - Ok
    voo_part = w_voo[sl]*(r_voo[sl]-rr)
    comp = dict(U=up, D=dn, C=cost, O=other, O_voo=voo_part, O_act_rest=Oa-voo_part, O_line=-Ok)
    gap_obs = ra - rl
    return comp, gap_obs, mask[sl]
pre_m = df.pre.values; post_m = ~df.pre.values
def period_idx(which):
    m = pre_m if which == 'pre' else post_m
    m = m.copy(); m[0] = False
    base = 0 if which == 'pre' else int(np.where(pre_m)[0].max())
    return m, base
def mdd(nav): return float((nav/np.maximum.accumulate(nav)-1).min())

SUMM = {}
LIN = ['park_sgov', 'vt20', 'vt25', 'vt30', 'vt25_voo', 'vt25_r15']
for which, lab in (('post', '登記後（pre=false，2026-11-23 起；基準＝2026-11-20 那列）'), ('pre', '登記前（pre=true，2026-06-02～2026-11-20；基準＝2026-06-01 那列；回填、樣本內）')):
    m, b = period_idx(which)
    P(); P('-' * 110); P(f'【B2 拆解】{lab}：actual 相對各線（單位：百分點，各項為日報酬差的加總，非年化）')
    nd = int(m.sum()); P(f'  天數 {nd}')
    for refname in ('SGOV 為參考', 'VOO 為參考（僅 vt25_voo）'):
        if refname.startswith('VOO'): LL = ['vt25_voo']; ref = r_voo
        else: LL = LIN; ref = r_sg
        P(f'  參考閒置去處：{refname}。x_t = r_s − r_參考；少參與上漲 U = Σ(w_s − e_線)·max(x,0)（actual 抱的個股比該線多的部分 × 正超額）、'
          '少承受下跌 D = Σ(w_s − e_線)·max(−x,0)；交易成本 C = Σ 該線的 10bp×|Δe|（actual 不扣）；')
        P('    其他 O = Σ[(actual 的閒置去處報酬 − 參考) − (該線的閒置去處／股票格組成報酬 − 參考)]；gap = U − D + C + O。「其他」細目：')
        P('    O_VOO＝actual 的 w_voo·(r_voo − r_參考)；O_act餘＝actual 閒置的其餘部分（其他 ETF、報酬 0 的現金、相對參考的差）；O_線＝−(該線的閒置／組成差，對該線自己的去處相對參考)。')
        P('線          ｜期間報酬差(simple)｜對數報酬差｜Σ逐日差(觀察)｜  U      D      C      O ｜U−D+C+O｜與Σ逐日差殘差｜與對數差殘差｜ O_VOO  O_act餘  O_線')
        for l in LL:
            comp, gap, mk = decompose(l, m, ref)
            S_ = {k: v[mk].sum()*100 for k, v in comp.items()}; G_ = gap[mk].sum()*100
            na, nk = nav_obs['actual'], nav_obs[l]; en = N-1 if which == 'post' else int(np.where(pre_m)[0].max())
            sret = (na[en]/na[b]-1) - (nk[en]/nk[b]-1)
            lret = np.log(na[en]/na[b]) - np.log(nk[en]/nk[b])
            tot = S_['U']-S_['D']+S_['C']+S_['O']
            P(f'{l:<12}｜{sret*100:14.2f}    ｜{lret*100:9.2f}   ｜{G_:12.2f}    ｜{S_["U"]:6.2f} {S_["D"]:6.2f} {S_["C"]:6.2f} {S_["O"]:6.2f}｜{tot:8.2f}｜{tot-G_:12.2f}    ｜{tot-lret*100:12.2f}    ｜{S_["O_voo"]:6.2f} {S_["O_act_rest"]:7.2f} {S_["O_line"]:6.2f}')
            if refname.startswith('SGOV'): SUMM[(which, l)] = dict(U=S_['U'], D=S_['D'], C=S_['C'], O=S_['O'], sret=sret*100)
P(); P('  註：「與 Σ逐日差殘差」= 各項加總 − Σ(actual 觀察日報酬 − 該線觀察日報酬)，衡量重建誤差（vt25_r15 含組成重建、park_sgov 為觀察值求得故為 0）；'
      '「與對數差殘差」再多含複利造成的二階差。')

# ---- 捕捉率（對個股格） ----
P(); P('-' * 110)
P('【B2 捕捉率】對個股格 r_s：上漲日 = r_s > 0 的日子，捕捉 = Σ 該線個股部分報酬 ÷ Σ r_s；下跌日同理（r_s < 0）。該線個股部分 = e·r_s（vt25_r15 用 cs·cf·r_conv + (1−cs)·hf·r_h）；actual／park_sgov 用 w_s·r_s。')
P('線          ｜時段 ｜天數｜平均個股曝險｜上漲日數 上漲捕捉%｜下跌日數 下跌捕捉%')
for which in ('post', 'pre'):
    m, b = period_idx(which); idxs = np.where(m)[0]
    for l in ['actual'] + LIN:
        if l in ('actual', 'park_sgov'): s_k = w_s*r_s; ee = w_s
        else: s_k = stk[l]; ee = e_[l]
        up = m & (r_s > 0); dn = m & (r_s < 0)
        P(f'{l:<12}｜{which:<4}｜{int(m.sum()):3d} ｜{ee[m].mean()*100:9.1f}%   ｜{int(up.sum()):4d}   {s_k[up].sum()/r_s[up].sum()*100:8.1f}   ｜{int(dn.sum()):4d}   {s_k[dn].sum()/r_s[dn].sum()*100:8.1f}')

# ---- 3. 影子摘要多兩欄 ----
P(); P('-' * 110)
P('【B3 如果在影子摘要多列兩欄】（相對 actual 的差；少參與上漲／少承受下跌／交易成本為 actual − 該線的日報酬差加總，百分點；以 SGOV 為參考；另附「其他」使加總閉合）')
for which, lab in (('post', '登記後'), ('pre', '登記前（回填）')):
    m, b = period_idx(which)
    last = int(np.where(pre_m)[0].max()) if which == 'pre' else N-1
    P(f'\n{lab}：')
    P('線                            ｜  報酬   ｜最大回撤｜少參與上漲(U)｜少承受下跌(D)｜交易成本(C)｜其他(O)')
    for l in LINES:
        nv = nav_obs[l][b:last+1]; ret = nv[-1]/nv[0]-1; dd = mdd(nv)
        if l == 'actual': cols = '      —            —            —         —'
        else:
            sm = SUMM[(which, l)]; cols = f'{sm["U"]:9.2f}     {sm["D"]:9.2f}     {sm["C"]:8.2f}   {sm["O"]:7.2f}'
        P(f'{l:<12}{ {"actual":"實際配置","park_sgov":"停泊改SGOV","vt20":"波動目標20%","vt25":"波動目標25%","vt30":"波動目標30%","vt25_voo":"vt25 其餘放VOO","vt25_r15":"vt25 熔斷期信念不減"}[l]:<14}｜{ret*100:+8.2f}% ｜{dd*100:7.2f}% ｜{cols}')
P('  註：報酬與最大回撤的算法同 policy_shadow.py status（登記後以 2026-11-20 那列為基準；登記前以 2026-06-01 那列為基準）。登記後只有 %d 個交易日。' % int((~df.pre).sum()))

OUT.write_text('\n'.join(_buf) + '\n')
