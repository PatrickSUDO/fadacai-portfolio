#!/usr/bin/env python3
"""auto_exec.py — T6.5 機械單執行器（v1 = dry-run only，2026-09-14）

目的：把「今日待辦裡的機械單」的判定從模型手上拿走。模型只負責寫為什麼；哪些單該下、
下多少、依據哪條規則，由本工具從資料層算出，寫成 briefing-out/cache/auto-exec-plan.json。
briefing T6.5 只准執行本檔列出的 plan，不再自行判定機械觸發（判定散文 → code）。

v1 覆蓋（A–E 降風險/零風險，無金額上限；F 為唯一新增曝險類，單次 ≤$3k）：
  A. R23 自峰回撤線：position-state r23_armed + 前一收盤 ≤ 峰 × (1−20%/30%) → 減 1/3
     v2（2026-09-29）：觸發收盤當日基準（SMH/SPY）≤ −2% = washout 日 → 不開火，等下一個非 washout 收盤仍破線才賣
     v3 兩段式（2026-10-27 用戶「減少無謂的操作」）：−20% 線觸發不再隔日貼盤賣 → ①掛反彈限價 GTC（max(5 日收盤均, 收×1.005)，
     registry rule_ref `R23-bounce`，每晚與新 5 日均差 >2% 才撤換；2026-10-29 用戶裁決由 10 日改 5 日——10/20 砍單批 SMA10/20 錨
     距價 +6~16%、0/6 成交，失守錨距價 −1~3%、4/5 三日內觸發 = 保證失守先到）②掛失守線警報 `SYM-R23-exit-close`（close_confirm，
     10 日收盤低 −3%）→ 收盤跌破才由 B 段先撤反彈單再貼盤賣（rule `R23-failsafe`）；反彈單成交/消失 → 自動撤警報。
     −30% 線仍即時貼盤賣（未成交反彈單撤掉、股數併入）。案例：10/23 AMD 8@516 / ANET 26@172 賣在線上三日內反彈 +3–4%
  B. 用戶裁決收盤線：price-alerts 內 note 含「收盤」且 id 含 trim/derating 的 price_below → 收盤 < level → 依 note 股數
     washout 確認（2026-11-11 用戶「補上」，同 A 段 v2）：觸發收盤當日基準（SMH/SPY）≤ −2% → 不賣，等下一個非 washout 收盤仍破線才賣；
     用戶收盤線 / R28b 殘倉線 / R23 失守線共用，選擇權管理線（C）不適用。案例：11/5 SMH −11.2%，AMD 收盤線賣在 413、四個交易日後 558
  C. 選擇權管理線：id 含 bcs-exit / option 的 price_below → 收盤 < level → 平倉指令（day，ET 7–16）
  D. R24 現金停泊：閒置 = 現金 − 在掛買單 − max(3% 總值, $8k) 緩衝 > $10k → 買基準 ETF VOO 至閒置 ≤ $5k（R33，2026-10-20；SGOV 只當緩衝）（$8k 是留給手動掛單的錢，2026-09-16）
  E. R8 梯級 GTC 缺口：position-state gaps 中 kind 含 R8 → 掛下一級賣單（限價=級距價）
  F. R30 加碼候選（2026-09-14 買強）：guard add_candidates → 回檔 SMA20 限價 GTC 10 日，單次 ≤$3k；條件消失 → 撤單
     2026-10-27 用戶：回檔分支只在前收仍 > SMA20 時掛；已跌破 SMA20 = 下跌不是回檔，不接刀（影子 cf-r30-below-sma20）
  G. R25 修訂 sleeve：guard sleeve.actions（ETF 自峰 −10% / 合計 >8% / 帳戶自 sleeve 建立後峰 −10% 賣半）→ 賣單，所得進 SGOV
不覆蓋（仍由模型/用戶）：新倉、加碼、選擇權開倉、任何需要 thesis 判斷的動作。

五條件在此實作：①類別（上列五類）②量化觸發＝**前一收盤**（R17，盤中價不算）③金額上限只管新增曝險（A–C、E 為減碼/平倉、D 為現金等價，皆免）
④硬線：財報 ±48h（A/B/E 不執行；C 選擇權平倉仍執行）、R14 鎖住 R23（C3 裁決）、R8+R23 合計不賣穿 30% runner（C2，guard `sellable_before_floor`）、單一持倉 >10% 不由本工具處理（guard 已報）
⑦R28a 買方硬線：輸出 `buy_locked`（R23 觸線區 / 減碼後 30 天內的認列桶名字）；T6.5 對這些名字不得下任何買單
⑥現金閘（C6）：輸出 `cash_gate`（可用現金 / SGOV 停泊）；可用 < $3k 且有停泊 → 加一張 SGOV 賣單（T+1），T6.5 新曝險買單延一日
  ⑦無槓桿硬線（C7，2026-10-13 用戶）：在掛買單合計 + 當日新買單 ≤ 已到手現金（停泊賣單成交才算，2026-12-17）；超出 → 砍新買單、撤系統在掛買單（大者先），用戶單列 🎯；輸出 `leverage_gate`
⑤跨日反轉：讀 briefing-out/cache/crossday-flags.json（crossday_check 若有輸出）→ 命中 ticker 的 A/B 延一日

R23 影子模式（2026-10-30 用戶裁決，R23_MODE="shadow"）：A/B 段 R23 項目照算但 action=SHADOW，--execute 只登 cf-r23-shadow 不下單；
  guard 同步移除 R23 警報。復活條件見 RULES-LEDGER R23 列。
--execute（v2，2026-09-15 起）：需 AUTO_EXEC_LIVE=1；evening_pass.sh 收盤後跑，現股 BUY/SELL 限價以 gt90 掛（次一交易日生效）、CANCEL 直撤；
複式單仍 Telegram 手掛。結果寫回 plan JSON `executed` + research/auto-exec-log.jsonl；briefing T6.5 讀到 executed 就只回報不重下。
Usage:
  uv run --directory tools python3 tools/auto_exec.py            # dry-run，寫 plan JSON + 印表
  AUTO_EXEC_LIVE=1 … auto_exec.py --execute [--preclose]         # 真的下單；持倉與委託簿必須是 20 分鐘內抓的
  python3 tools/auto_exec.py --reconcile                         # 防守賣單對帳：成交才記減碼、才撤收盤線（不下單；evening_pass 在 guard 之前跑）
--execute 結束碼：0 正常｜4 有單失敗｜5 資料不是這一輪的，沒下任何單（可重試）｜6 用戶按了暫停
"""
import json, math, os, re, sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import exec_gates as eg  # noqa: E402

STATE = ROOT / "research" / "position-state.json"
ALERTS = ROOT / "research" / "price-alerts.json"
FLAGS = ROOT / "research" / "position-flags.json"
REGISTRY = ROOT / "research" / "order-registry.json"
EARN = ROOT / "briefing-out" / "cache" / "earnings-dates.json"
EARN_HIST = ROOT / "briefing-out" / "cache" / "earnings-history.json"
LEDGER = ROOT / "research" / "trade-ledger.jsonl"
XDAY = ROOT / "briefing-out" / "cache" / "crossday-flags.json"
OUT = ROOT / "briefing-out" / "cache" / "auto-exec-plan.json"
EXECUTE_UNLOCK = date(2026, 9, 15)   # 2026-09-15 用戶提前解鎖（MYRG 手動案：收盤破線到隔日 11:00 ET 才執行太慢）
IDLE_TRIGGER, IDLE_TARGET, BUFFER_PCT = 10_000, 5_000, 0.03
RESERVE_USD = 8_000   # 2026-09-16 用戶：SGOV 會排擠手動掛單的錢 → 緩衝 = max(3% 總值, $8k)，帳上永遠留這筆不停泊


def _load(p, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def dated_close(symbols: list[str], day: date) -> dict:
    """指定交易日的收盤（只給 --execute 用）。那一天沒有資料的標的不回傳，絕不拿前一天的頂替
    （2026-12-17：yfinance 偶爾缺當天那一列，原本會拿昨天的收盤判定今天破線）。"""
    try:
        import yfinance as yf
        px = yf.download(symbols, period="7d", auto_adjust=True, progress=False)["Close"]
        row = px[[d.date() == day for d in px.index]]
        if row.empty:
            return {"error": f"還沒有 {day} 的收盤價"}
        row = row.iloc[-1]
        return {"asof": day.isoformat(), **{s: float(row[s]) for s in symbols if s in row and not math.isnan(float(row[s]))}}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:160]}


def prev_close(symbols: list[str]) -> dict:
    """前一交易日收盤（R17 只認收盤），乾跑用。yfinance 失敗 → 回 {}（呼叫端退回 position-state last 並標 ⚠️）。"""
    try:
        import yfinance as yf
        px = yf.download(symbols, period="7d", auto_adjust=True, progress=False)["Close"]
        if hasattr(px, "columns"):
            px = px.dropna(how="all")
            # 盤中跑（早上 dry-run）時 yfinance 最後一列是今天的未完成 K 棒——那是盤中價不是收盤，丟掉
            # （2026-10-22：GLD/AVGO 盤中價被標成「前收」，dry-run 誤列失守線觸發）
            now_et = eg.now_et()
            if len(px) > 1 and px.index[-1].date() == now_et.date() and eg.last_closed_session(now_et) != now_et.date():
                # 同日還見過 yfinance 日線整列缺前一交易日（10/21 缺）→ 丟掉今天會退到前前收。改用 fast_info 的 previousClose
                out = {"asof": eg.prev_session(now_et.date()).isoformat(), "asof_intraday_fallback": True}
                for s in symbols:
                    try:
                        v = yf.Ticker(s).fast_info["previous_close"]
                        if v and not math.isnan(float(v)):
                            out[s] = float(v)
                    except Exception:  # noqa: BLE001
                        pass
                if len(out) > 2:
                    return out
                px = px.iloc[:-1]
            last = px.iloc[-1]
            asof = px.index[-1].date().isoformat()
            return {"asof": asof, **{s: float(last[s]) for s in symbols if s in last and not math.isnan(float(last[s]))}}
        return {}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


INTRADAY_MAX_AGE_MIN = 20


def intraday_last(symbols: list[str], strict: bool = False) -> dict:
    """盤中最新價（--preclose 用；1 分 K）。strict（下單）：每一檔都要是今天、20 分鐘內的價，不合格的不回傳、也不退回昨收。"""
    try:
        import yfinance as yf
        px = yf.download(symbols, period="1d", interval="1m", auto_adjust=True, progress=False)["Close"].dropna(how="all")
        idx = px.index.tz_localize("UTC") if px.index.tz is None else px.index
        now, out, newest = datetime.now(ZoneInfo("UTC")), {}, None
        for s in symbols:
            c = px[s].dropna() if s in px else []
            if not len(c):
                continue
            ts = idx[px.index.get_loc(c.index[-1])].to_pydatetime()
            if strict and not (-2 <= (now - ts).total_seconds() / 60 <= INTRADAY_MAX_AGE_MIN):
                continue
            out[s] = float(c.iloc[-1]); newest = max(newest or ts, ts)
        if out:
            return {"asof": f"intraday {newest.isoformat(timespec='minutes')}", **out}
        if strict:
            return {"error": "沒有 20 分鐘內的盤中價"}
    except Exception as e:  # noqa: BLE001
        if strict:
            return {"error": str(e)[:160]}
    return prev_close(symbols)


WASHOUT_BENCH_DROP = -0.02   # R23 v2（2026-09-29 /trade-review）：基準當日 ≤ −2% 的收盤不開火，等下一個非 washout 收盤再確認
R23_FAILSAFE_BUF = 0.03      # R23 v3：失守線 = min(10 日收盤低, 觸發收盤) × (1 − 3%)。觸發日多半就是 10 日低，不加緩衝等於單段
R23_BOUNCE_REFRESH = 0.02    # R23 v3：反彈單限價與新 5 日均差 >2% 才撤換（SMA5 向下收斂到價位時自然成交）
R23_BOUNCE_SMA = 5           # 反彈錨天數（2026-10-29 用戶裁決 10 → 5；失守錨仍用 10 日收盤低）
R23_MODE = "shadow"          # 2026-10-30 用戶裁決（核心／衛星提案 P2）：R23 全部項目改影子——plan 照算、不下單、不掛警報，
                             # 每次觸發登 shadow `cf-r23-shadow`（correct_if under：賣掉後跑輸基準 = 線對）。證據：前瞻 0 命中 4 失效、
                             # 回測 −10/−15/−20/−30 四門檻無一改善 MDD（research/core-satellite-proposal-2026-10-30.md 3.2）。
                             # 復活條件寫在 RULES-LEDGER R23 列；改回 "live" 即恢復下單，其餘程式不動。


def ten_day_levels(symbols: list[str]) -> dict:
    """R23 v3 兩段式用：5 日收盤均（反彈目標，R23_BOUNCE_SMA）與 10 日收盤低（失守線基準）。盤中跑時丟掉今天未完成 K 棒。失敗 → {}。"""
    out = {}
    if not symbols:
        return out
    try:
        import yfinance as yf
        px = yf.download(sorted(set(symbols)), period="30d", auto_adjust=True, progress=False)["Close"]
        if not hasattr(px, "columns"):
            return out
        px = px.dropna(how="all")
        now_et = datetime.now(ZoneInfo("America/New_York"))
        if len(px) > 1 and px.index[-1].date() == now_et.date() and eg.last_closed_session(now_et) != now_et.date():
            px = px.iloc[:-1]
        for s in symbols:
            if s in px:
                c = px[s].dropna().tail(10)
                if len(c) >= 5:
                    out[s] = {"sma10": float(c.mean()), "sma5": float(c.tail(R23_BOUNCE_SMA).mean()),
                              "low10": float(c.min()), "n": int(len(c))}
    except Exception:  # noqa: BLE001
        pass
    return out


def _shadow_record(today, sym, kind, price, size, note):
    """登一筆影子（同日同標的同 kind 去重）；失敗不擋執行。"""
    try:
        import shadow_signals as ss
        rows = ss.load_signals()
        if (today.isoformat(), sym, kind) in {(r.get("date"), r.get("ticker"), r.get("signal")) for r in rows}:
            return
        rows.append({"date": today.isoformat(), "ticker": sym, "signal": kind, "ref_price": price, "size_usd": size,
                     "note": note, "correct_if": "under", "mode": "shadow", "status": "open"})
        ss.save_signals(rows)
    except Exception:  # noqa: BLE001
        pass


def bench_for(sym: str) -> str:
    """R23 washout 判定用的基準：半導體對 SMH、其餘對 SPY（與 trade_ledger 計分同一張表）。"""
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        from trade_ledger import SEMI_AI
        return "SMH" if sym.upper() in SEMI_AI else "SPY"
    except Exception:  # noqa: BLE001
        return "SPY"


def bench_day_moves(closes: dict, benches: set[str], preclose: bool) -> dict:
    """基準「觸發收盤」對前一收盤的漲跌幅。closes 已含觸發收盤（evening = 今日收盤、preclose = 盤中、早上 dry-run = 昨收）。

    R23 v2 的依據（tools/backtest_r23.py，2026-01→08 凍結樣本）：v1 15 段有 7 段開在指數殺盤日、4 段 whipsaw −$1,913；
    加 washout 確認後淨 +$765 → +$1,400。注意它不治九月型——AMD/DDOG/CRDO 9/1–9/4 那四段觸發日基準沒跌（板塊殺盤、
    財報跳空），v2 一段都不攔；那是 trailing stop 在 V 型反彈裡的固有成本。"""
    out = {}
    try:
        import yfinance as yf
        asof = closes.get("asof", "")
        ref = date.fromisoformat(asof) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", asof or "") else eg.now_et().date()
        px = yf.download(sorted(benches), period="10d", auto_adjust=True, progress=False)["Close"]
        if not hasattr(px, "columns"):
            return out
        px = px.dropna(how="all")
        prior = px[[d.date() < ref for d in px.index]]
        if prior.empty or prior.index[-1].date() != eg.prev_session(ref):     # 缺前一交易日 → 算出來會是兩天的漲跌，寧可不判
            return out
        for b in benches:
            c, p = closes.get(b), float(prior[b].iloc[-1]) if b in prior else None
            if c and p:
                out[b] = c / p - 1
    except Exception:  # noqa: BLE001
        pass
    return out


def in_earnings_window(sym: str, earn: dict, today: date, hist: dict | None = None) -> bool:
    """財報前後 48 小時（上次、下次都看；2026-12-17 前只看下次，公布後隔天快取換季就失效）。"""
    return eg.earnings_near(eg.earnings_dates_of(sym, earn, hist), today) is not None


def close_line_orders(reg: dict, alert: dict) -> list[tuple[str, dict]]:
    """這條收盤線這一輪（警報建立之後、還沒結案）送過的賣單。"""
    return [(oid, o) for oid, o in (reg.get("orders") or {}).items()
            if o.get("alert_id") == alert.get("id") and not o.get("alert_done")
            and (o.get("rule_registered_at") or "") >= (alert.get("created") or "")]


GONE = "GONE-FILLED-OR-CANCELLED"


def reconcile(reg: dict, alerts: list[dict], today: date, ledger_fills: list[dict] | None = None,
              held: dict | None = None) -> tuple[list[str], list[str]]:
    """防守賣單以「成交」結案，不是以「送出」結案（2026-12-17）。改 reg（不寫檔），回 (給用戶看的話, 要撤的警報 id)。
    原本送單當下就撤掉收盤線、記成已減碼；收盤前的 day 單沒成交時，線不見了，帳上卻寫賣掉了。"""
    msgs, remove = [], []
    for oid, o in (reg.get("orders") or {}).items():
        if not o.get("defensive") or o.get("settled"):
            continue
        got = eg.filled_shares(o)
        if str(o.get("state")) == GONE:     # 中間幾天沒抓到委託簿 → 用成交帳、和「送單前持股 − 現在持股」兩邊一起推，取大的
            if held is None or o.get("held_before") is None:
                o["unsure"] = True          # 沒有持股可對照 → 不結案；B 段看到會停賣並通知，不猜
                continue
            o.pop("unsure", None)
            since = o.get("rule_registered_at") or "9"
            led = sum(float(f.get("qty") or 0) for f in ledger_fills or [] if f.get("symbol") == o.get("symbol")
                      and f.get("side") == "SOLD" and not f.get("is_option") and (f.get("date") or "") >= since)
            others = {k: eg.filled_shares(x) for k, x in reg["orders"].items() if k != oid and x.get("symbol") == o.get("symbol")
                      and x.get("transaction") == "S" and x.get("sec_type") == 1 and eg.filled_shares(x) and eg.fill_date(x) >= since}
            # 成交帳以「日」計，同一天的別張都扣；持股差額從送單那一刻起算，只扣那之後才成交的（同日稍早成交的已經不在 held_before 裡）
            before = o.get("sells_before") or {}
            sold = max(led - sum(others.values()),
                       float(o["held_before"]) - float(held.get(o.get("symbol")) or 0) - sum(max(0.0, v - before.get(k, 0)) for k, v in others.items()))
            got = max(got, min(max(sold, 0.0), float(o.get("shares") or 0)))
            o["filled"] = got
        if got > float(o.get("trim_noted") or 0):
            _note_defensive_trim(o["symbol"], oid, o.get("rule_ref"), date.fromisoformat(eg.fill_date(o) or today.isoformat()))
            o["trim_noted"] = got
            msgs.append(f"已成交：{o['symbol']} 賣 {got:g} 股（防守賣單 {oid}）。")
        if not eg.is_open(o):
            o["settled"] = True
            if got < float(o.get("shares") or 0):
                msgs.append(f"沒賣完：{o['symbol']} 防守賣單 {oid} 還差 {float(o.get('shares') or 0) - got:g} 股，收盤線還在，仍破線會再掛。")
    for a in alerts:
        mine = close_line_orders(reg, a)
        if mine and sum(eg.filled_shares(o) for _, o in mine) >= float(mine[-1][1].get("alert_target") or 0) > 0:
            remove.append(a["id"])
            for _, o in mine:
                o["alert_done"] = True
    return msgs, remove


def cmd_reconcile() -> int:
    import subprocess
    reg = _load(REGISTRY, {})
    fills = []
    try:
        fills = [json.loads(x) for x in LEDGER.read_text().splitlines() if x.strip()]
    except Exception:  # noqa: BLE001
        pass
    held = None
    if any(o.get("defensive") and not o.get("settled") and o.get("state") == GONE for o in (reg.get("orders") or {}).values()):
        try:
            import trade_ledger as tl
            held = {s: float(x.get("qty") or 0) for s, x in tl.fetch_positions()["equities"].items()}
        except Exception as e:  # noqa: BLE001
            print(f"[warn] 持倉抓不到，去向不明的賣單先不結案：{e}", file=sys.stderr)
    msgs, remove = reconcile(reg, (_load(ALERTS, {}) or {}).get("alerts", []), eg.now_et().date(), fills, held)
    for aid in remove:
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "price_alerts.py"), "remove", "--id", aid], capture_output=True, text=True, timeout=60)
        if r.returncode:            # 撤不掉就不結案，下一輪再試
            for o in (reg.get("orders") or {}).values():
                if o.get("alert_id") == aid:
                    o.pop("alert_done", None)
            print(f"[warn] 撤警報失敗 {aid}: {(r.stderr or r.stdout)[-120:]}", file=sys.stderr)
    if reg.get("orders"):
        _save_registry(reg)
    print("\n".join(msgs))
    return 0


def _save_registry(reg):
    tmp = REGISTRY.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=1))
    tmp.replace(REGISTRY)


def main(argv):
    execute = "--execute" in argv
    today = datetime.now(ZoneInfo("America/New_York")).date()   # 美東交易日；Mac 在台北時 date.today() 會早一天（2026-09-30）
    st = _load(STATE, {})
    # 安全閘：live 券商持倉抓不到時 guard 退回 FIFO 重建（可能缺舊清倉紀錄、股數失真、冒出殭屍部位如 TMF）。
    # 絕不在 FIFO fallback 狀態上執行真單，dry-run 也標不可靠。
    stale_state = st.get("source") != "firstrade-live"
    reg = _load(REGISTRY, {})

    def abort(reason: str) -> int:
        print(f"⛔ {reason} → 拒絕執行")
        OUT.write_text(json.dumps({"asof": today.isoformat(), "mode": "aborted", "reason": reason, "plan": [], "skipped": []}, ensure_ascii=False))
        return 5

    if execute:
        if eg.user_skipped(today.isoformat()):
            print("⏸ 用戶已按「今天不要跑」→ 不下任何單")
            OUT.write_text(json.dumps({"asof": today.isoformat(), "mode": "user-skip", "plan": [], "skipped": [], "executed": []}, ensure_ascii=False))
            return 6
        if stale_state:
            return abort(f"持倉不是券商即時資料（{st.get('source')}）")
        # 2026-12-17：guard 當掉或逾時會留下上一輪的檔案，source 仍寫 live（2026-10-15 發生過）→ 一定要看抓取時間
        if not eg.fresh(st.get("live_at"), eg.STATE_MAX_AGE_MIN):
            return abort(f"持倉資料不是這一輪抓的（{st.get('live_at') or '沒有時間'}）")
        if not eg.fresh(reg.get("snapshot_at"), eg.STATE_MAX_AGE_MIN):
            return abort(f"委託簿不是這一輪抓的（{reg.get('snapshot_at') or '沒有時間'}）")
    alerts = (_load(ALERTS, {}) or {}).get("alerts", [])
    earn, earn_hist = _load(EARN, {}), _load(EARN_HIST, {})
    roster = _load(ROOT / "research" / "roster.json", {})
    xday = _load(XDAY, {})
    # 只認今天的結果，而且分方向：「昨天說買、今天說賣」延後賣單，「昨天說賣、今天說買」延後買單
    xday = xday if isinstance(xday, dict) and xday.get("date") == today.isoformat() else {}
    rev_sell, rev_buy = set(xday.get("to_sell") or []), set(xday.get("to_buy") or [])
    positions = {p["symbol"]: p for p in st.get("positions", [])}
    syms = sorted(set(positions) | {a.get("symbol") for a in alerts if a.get("symbol")} | {"SGOV"} | set(roster.get("benchmark_parking") or ["VOO"]) | set(roster.get("benchmark_slots") or []))
    syms = [s for s in syms if s and not s.startswith("^")]
    r23_benches = {bench_for(s) for s, p in positions.items() if p.get("r23_armed")}
    # B 段收盤線也做 washout 確認（2026-11-11）→ 有在倉收盤線的標的，其基準一併抓
    closeline_benches = {bench_for(a["symbol"]) for a in alerts
                         if a.get("type") == "price_below" and not eg.alert_dead(a, today.isoformat()) and a.get("symbol") in positions}
    wash_benches = r23_benches | closeline_benches
    syms = sorted(set(syms) | wash_benches)
    # --preclose（2026-09-15 用戶採用）：15:45 ET 用即時價當「準收盤」，線要多破 BUF=0.5% 才算，賣單 day 貼盤當天成交；
    # 沒有 --preclose（22:20 evening 補網）：用真正收盤，gt90 隔日生效。
    preclose = "--preclose" in argv
    BUF = 0.005 if preclose else 0.0
    DUR_SELL = "day" if preclose else "gt90"
    if not execute:
        closes = intraday_last(syms) if preclose else prev_close(syms)
    else:
        closes = intraday_last(syms, strict=True) if preclose else dated_close(syms, eg.last_closed_session())
        # 有收盤線的持倉和它們的基準都要有價；缺 → 這一輪先不做、幾分鐘後重試，到最後一輪才把缺的略過
        need = closeline_benches | {a["symbol"] for a in alerts if a.get("type") == "price_below" and a.get("mode") == "close_confirm"
                                    and not eg.alert_dead(a, today.isoformat()) and a.get("symbol") in positions}
        miss = sorted(need - set(closes))
        if "error" in closes or (miss and os.environ.get("AUTO_EXEC_LAST_CALL") != "1"):
            return abort(f"行情還沒到齊（{closes.get('error') or '缺 ' + '、'.join(miss)}）")
    # 盤中 dry-run：持倉的前收以券商收盤欄位為準（yfinance 日線會整列缺前一交易日、fast_info 偏差可達 2%，2026-10-22）
    if not preclose and closes.get("asof_intraday_fallback"):
        for q in st.get("positions", []):
            if q.get("prev_close") and q["symbol"] in syms:
                closes[q["symbol"]] = float(q["prev_close"])
    bench_moves = bench_day_moves(closes, wash_benches, preclose) if wash_benches else {}
    px_note = "" if closes and "error" not in closes else f"⚠️ yfinance 失敗（{closes.get('error','空')}），退回 position-state last（非收盤，僅 dry-run 參考）"

    def close_of(s):
        if s in closes:
            return closes[s]
        if execute:
            return None          # 下單只用日期對得上的價，不拿持倉檔裡的舊價頂替
        return positions.get(s, {}).get("last")

    plan, skipped = [], []

    def skip(sym, rule, why, **extra):
        skipped.append({"symbol": sym, "rule": rule, "why": why, **extra})

    # ── A. R23 ─────────────────────────────────────────────────────────────
    # v3 兩段式（2026-10-27 用戶「減少無謂的操作」，見檔頭）
    r23_syms = [s for s, p in positions.items() if p.get("bucket") == "認列" and p.get("r23_armed")]
    open_bounce = {}   # sym → (oid, order)：在掛的反彈單
    for oid, o in (reg.get("orders") or {}).items():
        if o.get("rule_ref") == "R23-bounce" and o.get("transaction") == "S" \
                and eg.is_open(o):
            open_bounce[o.get("symbol")] = (oid, o)
    lv = ten_day_levels(sorted(set(r23_syms) | set(open_bounce)))
    bounce_planned = set()
    for sym, p in positions.items():
        if p.get("bucket") != "認列" or not p.get("r23_armed"):
            continue
        peak, c = p.get("peak_close"), close_of(sym)
        if not (peak and c):
            continue
        dd = c / peak - 1
        stage = 30 if dd <= -(0.30 + BUF) else (20 if dd <= -(0.20 + BUF) else None)
        if stage is None:
            continue
        if p.get("r14_locked"):
            skip(sym, "R23", "R14 30 天鎖（C3 裁決：鎖住 R23）"); continue
        if in_earnings_window(sym, earn, today, earn_hist):
            skip(sym, "R23", "財報 ±48h（R9）"); continue
        if sym in rev_sell:
            skip(sym, "R23", "T5.5 跨日反轉，延一日"); continue
        # R23 v2 washout 確認（2026-09-29）：觸發收盤當日基準（SMH/SPY）≤ −2% → 這是指數殺盤不是個股弱勢，
        # 不開火；下一個基準 > −2% 的收盤仍破線才賣。抓不到基準價 → 照舊開火（fail-open，線的保護優先）。
        b = bench_for(sym)
        bm = bench_moves.get(b)
        if bm is not None and bm <= WASHOUT_BENCH_DROP:
            skip(sym, "R23", f"washout 日（{b} {bm:+.1%} ≤ −2%）→ R23 v2 等下一個非 washout 收盤確認（{dd:+.1%} 仍破線才賣）"); continue
        qty = math.floor(p["qty"] / 3)
        # C2：R8+R23 合計不得賣穿 30% runner（guard 已算 sellable_before_floor）
        left = p.get("sellable_before_floor")
        if left is not None and qty > left:
            if left < 1:
                skip(sym, "R23", f"已賣 {p.get('cum_sold_pct', 0):.0f}%，觸 30% runner 保底（C2）"); continue
            qty = int(left)
        if qty < 1:
            skip(sym, "R23", "1/3 不足 1 股"); continue
        wash_note = (f"；{b} 當日 {bm:+.1%}（非 washout）" if bm is not None else "；基準價缺，未做 washout 判定")
        bounce = open_bounce.get(sym)
        l10 = lv.get(sym) or {}
        if stage == 30:
            # 第二段 = 真的破了：不等反彈，貼盤賣；未成交的反彈單一起撤、股數併入（仍受 C2 保底）
            extra = 0
            if bounce:
                plan.append({"rule": "R23-bounce-cancel", "symbol": sym, "action": "CANCEL", "qty": bounce[1].get("shares"), "order": {"id": bounce[0]},
                             "basis": f"−30% 線成立 → 撤未成交反彈單 {bounce[0]}（{bounce[1].get('shares')}@{bounce[1].get('limit_price')}），股數併入本段貼盤賣", "after": []})
                extra = int(float(bounce[1].get("shares") or 0))
            qty = qty + extra if left is None else min(qty + extra, int(left))
            plan.append({"rule": "R23-30", "symbol": sym, "action": "SELL", "qty": qty,
                         "order": {"type": "limit", "limit": round(c * 0.997, 2), "duration": DUR_SELL},
                         "basis": f"前收 {c:.2f} ≤ 峰 {peak:.2f} × (1−30%)（{dd:+.1%}）；armed；第二段貼盤賣 1/3" + (f"＋反彈單 {extra} 股" if extra else "") + wash_note,
                         "after": ["snapshot-orders", "register-order --rule R23", "trade_ledger flag/resolve-flag trimmed", "thesis 留痕（+30d 驗）"]})
            continue
        if bounce:
            skip(sym, "R23", f"兩段式進行中：反彈單 {bounce[0]}（{bounce[1].get('shares')}@{bounce[1].get('limit_price')}）在掛、失守線警報 {sym}-R23-exit-close 看守 → 不重複賣"); continue
        sma5, low10 = l10.get("sma5"), l10.get("low10")
        if not (sma5 and low10):
            # 抓不到 10 日資料 → 退回 v2 單段貼盤（fail-open：線的保護優先），basis 註明
            plan.append({"rule": f"R23-{stage}", "symbol": sym, "action": "SELL", "qty": qty,
                         "order": {"type": "limit", "limit": round(c * 0.997, 2), "duration": DUR_SELL},
                         "basis": f"前收 {c:.2f} ≤ 峰 {peak:.2f} × (1−{stage}%)（{dd:+.1%}）；armed；減 1/3（⚠️ 10 日資料缺，退回單段貼盤）" + wash_note,
                         "after": ["snapshot-orders", "register-order --rule R23", "trade_ledger flag/resolve-flag trimmed", "thesis 留痕（+30d 驗）"]})
            continue
        bounce_limit = round(max(sma5, c * 1.005), 2)
        failsafe = round(min(low10, c) * (1 - R23_FAILSAFE_BUF), 2)
        bounce_planned.add(sym)
        plan.append({"rule": f"R23-{stage}", "symbol": sym, "action": "SELL", "qty": qty,
                     "order": {"type": "limit", "limit": bounce_limit, "duration": "gt90", "stage": "bounce"},
                     "failsafe": {"level": failsafe, "alert_id": f"{sym}-R23-exit-close", "qty": qty},
                     "basis": f"前收 {c:.2f} ≤ 峰 {peak:.2f} × (1−{stage}%)（{dd:+.1%}）；armed；減 1/3 走兩段式：反彈限價 {bounce_limit}"
                              f"（5 日均 {sma5:.2f}）GTC；失守線 {failsafe}（10 日收盤低 {low10:.2f} −{R23_FAILSAFE_BUF:.0%}）收盤跌破才貼盤賣" + wash_note,
                     "after": ["snapshot-orders", "register-order --rule R23-bounce", "price_alerts add *-R23-exit-close close_confirm",
                               "trade_ledger flag bounce_pending（成交才算 trimmed）", "thesis 留痕（+30d 驗）"]})
    # 反彈單每晚校正：與新 5 日均差 >2% → 撤換（SMA5 收斂到價位附近就自然成交，不會卡住）；不重登影子/警報
    for sym, (oid, o) in open_bounce.items():
        sma5, c = (lv.get(sym) or {}).get("sma5"), close_of(sym)
        if not (sma5 and c) or sym not in positions:
            continue
        new_limit = round(max(sma5, c * 1.005), 2)
        old_limit = float(o.get("limit_price") or 0)
        if old_limit and abs(old_limit - new_limit) / new_limit > R23_BOUNCE_REFRESH:
            held = int(float(positions[sym].get("qty", 0) or 0))
            q = min(int(float(o.get("shares") or 0)), held)
            if q < 1:
                continue
            plan.append({"rule": "R23-bounce-cancel", "symbol": sym, "action": "CANCEL", "qty": o.get("shares"), "order": {"id": oid},
                         "basis": f"反彈單 {oid} 限價 {old_limit} 與新 5 日均 {sma5:.2f} 差 >{R23_BOUNCE_REFRESH:.0%} → 撤換為 {new_limit}", "after": []})
            plan.append({"rule": "R23-20", "symbol": sym, "action": "SELL", "qty": q, "refresh": True,
                         "order": {"type": "limit", "limit": new_limit, "duration": "gt90", "stage": "bounce"},
                         "basis": f"反彈單校正：新限價 {new_limit}（5 日均 {sma5:.2f}；原 {old_limit}）；失守線警報 {sym}-R23-exit-close 不動",
                         "after": ["register-order --rule R23-bounce"]})
    # 反彈單已成交 / 被撤 / 到期 → 失守線警報跟著撤（成交 = 減碼完成；消失且仍破線 = 明晚重掛整套）
    for a in alerts:
        aid, sym = a.get("id") or "", a.get("symbol")
        if not aid.endswith("-R23-exit-close") or a.get("status") == "removed":
            continue
        if sym in open_bounce or sym in bounce_planned:
            continue
        filled = [oid for oid, o in (reg.get("orders") or {}).items()
                  if o.get("symbol") == sym and o.get("rule_ref") == "R23-bounce" and "FILLED" in str(o.get("state", ""))]
        plan.append({"rule": "R23-alert-cleanup", "symbol": sym, "action": "REMOVE_ALERT", "qty": None, "alert_id": aid,
                     "basis": (f"反彈單已成交 {filled[-1]} → 減碼完成，撤失守線警報 {aid}" if filled else f"無在掛反彈單（已撤/到期/清倉）→ 撤失守線警報 {aid}；仍破線則今晚重掛整套"),
                     "after": []})

    # ── B. 用戶裁決收盤線 / C. 選擇權管理線 ─────────────────────────────────
    for a in alerts:
        if a.get("type") != "price_below":
            continue
        sym, lvl, note, aid = a.get("symbol"), a.get("level"), a.get("note") or "", a.get("id") or ""
        c = close_of(sym)
        is_line = a.get("mode") == "close_confirm" or ("收盤" in note and ("trim" in aid or "derating" in aid or "減" in note))
        dead = eg.alert_dead(a, today.isoformat())
        if dead:                 # 2026-12-17：過期／停用的線不再觸發；還有持倉又真的破線 → 說一聲，不要安靜消失
            if "過期" in dead and is_line and sym in positions and lvl and c and c < lvl * (1 - BUF):
                skip(sym, "close-line", f"收盤 {c:.2f} 低於 {lvl}，但這條線 {dead} → 不賣；還要這條線請重設", expired=True, close=c, level=lvl, alert_id=aid)
            continue
        if is_line and not c and sym in positions:
            skip(sym, "close-line", f"沒有這個交易日的價格，收盤線 {lvl} 這一輪沒判定", no_price=True, level=lvl, alert_id=aid); continue
        if not (sym and lvl and c) or c >= lvl * (1 - BUF):
            continue
        if "bcs-exit" in aid or "option" in aid.lower():
            plan.append({"rule": "options-mgmt", "symbol": sym, "action": "CLOSE_SPREAD", "qty": None,
                         "order": {"type": "spread", "duration": "day", "window": "ET 07:00–16:00"},
                         "basis": f"前收 {c:.2f} < 結構線 {lvl}（{aid}）", "note": note[:160],
                         "after": ["register-order --rule options-mgmt", "remove alert"]})
            continue
        # 2026-10-20：失守線警報（mode=close_confirm，id *-exit-close）一律視為用戶收盤線；舊式靠 note 關鍵字的也保留
        if is_line:
            # R23 v3 失守線（`SYM-R23-exit-close`）走同一條路，但規則歸因 R23、只撤自己的反彈單（R8 梯級留著）
            is_r23 = aid.endswith("-R23-exit-close")
            rule_name = "R23-failsafe" if is_r23 else "user-close-line"
            if in_earnings_window(sym, earn, today, earn_hist):
                skip(sym, "close-line", "財報 ±48h"); continue
            if sym in rev_sell:
                skip(sym, "close-line", "T5.5 跨日反轉，延一日"); continue
            # washout 確認（2026-11-11 用戶「補上」，同 A 段 R23 v2）：觸發收盤當日基準（SMH/SPY）≤ −2% → 指數殺盤不是個股弱勢，
            # 不賣、在掛單不動；下一個基準 > −2% 的收盤仍破線才賣。抓不到基準價 → 照舊開火（fail-open，線的保護優先）。
            b = bench_for(sym)
            bm = bench_moves.get(b)
            if bm is not None and bm <= WASHOUT_BENCH_DROP:
                skip(sym, "close-line", f"washout 日（{b} {bm:+.1%} ≤ −2%）→ 等下一個非 washout 收盤確認（前收 {c:.2f} < 線 {lvl}，仍破線才賣）",
                     washout=True, bench=b, bench_move=round(bm, 4), close=c, level=lvl, alert_id=aid)
                continue
            wash_note = (f"；{b} 當日 {bm:+.1%}（非 washout）" if bm is not None else "；基準價缺，未做 washout 判定")
            m = re.search(r"賣\s*[A-Z]*\s*(\d+)\s*股", note)
            p = positions.get(sym, {})
            qty = int(m.group(1)) if m else (math.floor(p.get("qty", 0) / 3) if "1/3" in note else None)
            if not qty:
                skip(sym, "close-line", "note 內無股數，需人工"); continue
            # 這條線先前送過單：目標股數照第一次算的，扣掉已成交的，只補剩下的
            sent = close_line_orders(reg, a)
            unsure = [oid for oid, o in sent if o.get("state") == GONE and not o.get("settled")]
            if unsure:
                skip(sym, "close-line", f"先前的賣單 {unsure[0]} 查不到有沒有成交 → 不重賣", unsure=True, close=c, level=lvl, alert_id=aid); continue
            done = sum(eg.filled_shares(o) for _, o in sent)
            qty = int((float(sent[-1][1].get("alert_target") or 0) if sent else 0) or qty) - int(done)
            if qty < 1:
                skip(sym, "close-line", "這條線要賣的股數已全部成交"); continue
            # 兩段式出場（2026-10-20）：失守線成立時，先撤同標的所有在掛賣單（反彈限價那張），再掛貼盤賣，避免兩張賣單同時成交變成放空
            for oid, o in (reg.get("orders") or {}).items():
                if o.get("symbol") == sym and o.get("transaction") == "S" and eg.is_open(o):
                    if (o.get("rule_ref") or "").startswith("user-close-line"):
                        continue   # 已經是失守線賣單（例：手動補單 10/23 GLD/AVGO）→ 不撤；下面的 SELL 會被「已在券商同規則同向」去重
                    if is_r23 and o.get("rule_ref") != "R23-bounce":
                        continue   # R23 失守只撤自己的反彈單；R8 梯級 / 用戶單留著
                    plan.append({"rule": f"{rule_name}-cancel", "symbol": sym, "action": "CANCEL", "qty": o.get("shares"), "order": {"id": oid},
                                 "basis": f"失守線 {aid} 成立 → 先撤同標的在掛賣單 {oid}（{o.get('shares')}@{o.get('limit_price')}），避免與貼盤賣單重複成交", "after": []})
            held = int(float(p.get("qty", 0) or 0))
            keep = re.search(r"保留\s*(\d+)\s*股", note)
            floor_keep = int(keep.group(1)) if keep else 0      # 部分減碼：note 寫「保留 N 股」→ 不賣穿（DIOD 留 100 股給 covered call）
            qty = max(0, min(qty, held - floor_keep))
            if qty <= 0:
                skip(sym, "close-line", f"持有 {held} 股 ≤ 保留 {floor_keep} 股（反彈單已成交或已減完）→ 不賣，警報可撤"); continue
            plan.append({"rule": rule_name, "symbol": sym, "action": "SELL", "qty": qty, "alert_id": aid, "alert_target": done + qty, "keep": floor_keep,
                         "order": {"type": "limit", "limit": round(c * 0.997, 2), "duration": DUR_SELL},
                         "basis": f"前收 {c:.2f} < {'R23 失守線' if is_r23 else '裁決線'} {lvl}（{aid}）" + wash_note, "note": note[:160],
                         "after": ["snapshot-orders", f"register-order --rule {rule_name}", "resolve-flag trimmed", "remove/keep alert per note"]})

    # ── D. R24 現金停泊 ───────────────────────────────────────────────────
    cash = float(st.get("cash") or 0)
    # 2026-12-17：已送出但券商還沒回「已受理」的、部分成交剩下的也要算；市價單沒有限價，用現價估
    def order_usd(o):
        return eg.remaining(o) * float(o.get("limit_price") or close_of(o.get("symbol")) or positions.get(o.get("symbol"), {}).get("last") or 0)

    pending_buys = sum(order_usd(o) for o in (reg.get("orders") or {}).values()
                       if eg.is_open(o) and o.get("transaction") == "B" and o.get("sec_type") == 1)
    total = float(st.get("total_account_value") or 0)
    buffer = max(BUFFER_PCT * total, RESERVE_USD)
    idle = cash - pending_buys - buffer
    sgov_px = close_of("SGOV") or 100.5
    # R33（2026-10-20 用戶：以打敗 QQQ/SMH 為目標）：$8k 緩衝與 30 日需求之外的閒置改停泊基準 ETF（VOO，用戶 10/20 指定 SPY/VOO），不再買 SGOV——
    # 2026 證據：賣出款若留在基準會多 +$150k；SGOV 只當現金緩衝。VOO 在 roster.benchmark_parking，不佔名額、不進 α、不套 R23。
    park_sym = (roster.get("benchmark_parking") or ["VOO"])[0]
    park_px = close_of(park_sym) or 0
    if idle > IDLE_TRIGGER and park_px:
        qty = math.floor((idle - IDLE_TARGET) / park_px)
        plan.append({"rule": "R24", "symbol": park_sym, "action": "BUY", "qty": qty,
                     "order": {"type": "limit", "limit": round(park_px * 1.002, 2), "duration": "gtc"},
                     "basis": f"閒置 = 現金 {cash:,.0f} − 在掛買單 {pending_buys:,.0f} − 緩衝 {buffer:,.0f}（max 3%, $8k）= {idle:,.0f} > 10k",
                     "after": ["register-order --rule R24"]})
    else:
        skipped.append({"symbol": "SGOV", "rule": "R24", "why": f"閒置 {idle:,.0f} ≤ 10k（現金 {cash:,.0f}、在掛買 {pending_buys:,.0f}）"})

    # ── E. R8 缺口 ──────────────────────────────────────────────────────────
    #   gaps 是字串（guard 的 f-string）。只認「SYM: R8 未實現 …級距但無在掛賣單」這一種，
    #   不要誤抓「TMF: … R8/R23 無法判定」這類含 R8 字樣但非缺單的行。
    for g in st.get("gaps", []) or []:
        if not isinstance(g, str) or "R8 未實現" not in g:
            continue
        sym = g.split(":", 1)[0].strip()
        plan.append({"rule": "R8-gap", "symbol": sym, "action": "SELL_GTC_TIER",
                     "qty": None, "order": {"type": "limit", "duration": "gtc"}, "basis": g[:200],
                     "after": ["register-order --rule R8（限價=級距價，需人工確認股數）"]})

    parked = float(st.get("parked_cash_equiv") or 0)
    # R33：基準停泊（VOO）與 R36 替代格也可解泊（T+1）；解泊順序 VOO/替代格 → SGOV（SGOV 是 $8k 緩衝，最後動）
    park_syms = list(roster.get("benchmark_parking") or []) + list(roster.get("benchmark_slots") or [])
    parked_bench = sum(float(positions[x].get("qty") or 0) * float(close_of(x) or positions[x].get("last") or 0) for x in park_syms if x in positions)
    sellable = {}          # 停泊標的 → 還能賣的整股（扣掉已在掛的賣單）
    for x in [*park_syms, "SGOV"]:
        held_x = float(positions[x].get("qty") or 0) if x in positions else (parked / sgov_px if x == "SGOV" and sgov_px else 0)
        resting = sum(eg.remaining(o) for o in (reg.get("orders") or {}).values() if o.get("symbol") == x and o.get("transaction") == "S" and eg.is_open(o))
        sellable[x] = max(0, math.floor(held_x - resting + 1e-9))

    def unpark_orders(need_usd: float, why: str) -> list[dict]:
        """依序（VOO → 替代格 → SGOV）湊到 need_usd；每一檔最多賣手上的整股（2026-12-17：原本拿全部停泊市值去除一檔的價格）。"""
        out_ = []
        for x, cap in sellable.items():
            px = close_of(x) or (100.5 if x == "SGOV" and not execute else 0)
            n = min(cap, math.ceil(need_usd / px)) if px and need_usd > 0 else 0
            if n < 1 or any(p.get("rule") == "R24-unpark" and p["symbol"] == x for p in plan):
                continue
            out_.append({"rule": "R24-unpark", "symbol": x, "action": "SELL", "qty": n,
                         "order": {"type": "limit", "limit": round(px * 0.998, 2), "duration": "day"},
                         "basis": why, "after": ["register-order --rule R24"]})
            need_usd -= n * px
        return out_

    # 在掛的停泊賣單：已經在湊錢，不重複出解泊單；但要「成交」才算錢，不能先拿去買（2026-12-17）
    pending_ce_sells = sum(order_usd(o) for o in (reg.get("orders") or {}).values()
                           if eg.is_open(o) and o.get("transaction") == "S" and o.get("symbol") in set(["SGOV", "BIL"] + park_syms))
    cash_available = cash - pending_buys
    # ── F. R30 加碼候選（買強，2026-09-14）：回檔 SMA20 限價 GTC 10 日；候選消失 → 撤掛 R30 單 ─────
    r30_syms = set()
    for b in st.get("add_blocked") or []:
        r30_syms.add(b["symbol"])          # 只是資料不夠新：不加碼，也不撤已在掛的
        skip(b["symbol"], "R30", f"{b['why']} → 不加碼")
    fills_14d = set()
    try:
        cut14 = (today - timedelta(days=14)).isoformat()
        for line in LEDGER.read_text().splitlines():
            f = json.loads(line) if line.strip() else {}
            if f.get("side") == "BOUGHT" and not f.get("is_option") and (f.get("date") or "") >= cut14:
                fills_14d.add((f["symbol"], f["date"]))
    except Exception as e:  # noqa: BLE001
        print(f"[warn] 成交帳讀不到，R30 冷卻只看委託簿：{e}", file=sys.stderr)
    for c in st.get("add_candidates", []) or []:
        sym = c["symbol"]
        r30_syms.add(sym)
        if sym in rev_buy:
            skip(sym, "R30", "T5.5 跨日反轉，延一日"); continue
        # 10/12 LITE 案：SGOV 只剩 $8 零股也算「有停泊」→ 放行 $2,968 買單、實際靠融資；改看停泊能否補足缺口
        if execute and not close_of(sym):
            skip(sym, "R30", "沒有這個交易日的價格"); continue
        if cash_available + parked + parked_bench < min(c["room_usd"], 3_000):
            skip(sym, "R30", f"可用現金 {cash_available:,.0f} + SGOV 停泊 {parked:,.0f} < 額度 {min(c['room_usd'], 3_000):,.0f}"); continue
        # 兩分支（R20 對稱）：走強分支 = 前收 ≥ 20 日高（突破確認）→ 當日 day 單貼盤接一半額度；否則回檔分支 = SMA20 限價 GTC
        prev = close_of(sym) or c["last"]
        breakout = prev >= c["high20"] * 0.999
        # R31 買方板塊閘門（2026-10-19 用戶）：板塊 ETF 高於 SMA50 ≥5% → 走強分支關，改回檔 GTC；被擋的那張登影子 cf-r31-blocked（30d 跑輸 = 擋對）
        etf = c.get("sector_etf") or bench_for(sym)
        gate = (st.get("sector_gate") or {}).get(etf) or {}
        if breakout and gate.get("extended"):
            _shadow_record(today, sym, "cf-r31-blocked", float(prev), min(c["room_usd"], 3_000) * 0.5,
                           f"R31：{etf} 高於 SMA50 {gate.get('ext_sma50_pct'):+.1f}% ≥5%，R30 走強分支不開火、改回檔 SMA20 GTC；未買的走強單 30d 跑輸基準 = 擋對")
            skip(sym, "R31", f"板塊 {etf} 高於 SMA50 {gate.get('ext_sma50_pct'):+.1f}% ≥5% → 走強分支關，只掛回檔 GTC（影子 cf-r31-blocked）")
            breakout = False
        if breakout:
            limit = round(prev * 1.002, 2)
            qty = math.floor(min(c["room_usd"], 3_000) * 0.5 / limit)
        else:
            # 2026-10-27 用戶：回檔分支只在前收仍在 SMA20 之上時掛單等回檔；已跌破 SMA20 = 下跌不是回檔，不接刀。
            # 十月五筆回檔買（AMD/ANET/CLS/DDOG/TWLO）全在跌破 SMA20 後貼市價買、位置在 20 日高 −8%～−15%，AMD/ANET 十天後被 R23 賣在更低。
            below20 = prev <= c["sma20"]          # 判定放在在掛/冷卻檢查之後（只有真的會掛的那張才登影子）
            limit = min(c["sma20"], prev * 0.995)
            qty = math.floor(min(c["room_usd"], 3_000) / limit)
        if qty < 1:
            skip(sym, "R30", "額度不足 1 股"); continue
        existing = [oid for oid, o in (reg.get("orders") or {}).items()
                    if o.get("symbol") == sym and o.get("rule_ref") == "R30" and o.get("transaction") == "B"
                    and eg.is_open(o)]
        if existing:
            skip(sym, "R30", f"已有 R30 在掛買單 {existing}"); continue
        # 冷卻：同標的 14 日曆日內有任何買進成交（R30 或用戶手動皆算）→ 不再加（TWLO 9/15 R30 成交、AMD 9/15 用戶手買 6 股，當晚都不能再疊）
        # 2026-12-17：看「成交日」（成交帳＋委託簿的成交股數），不看掛單日；撤掉的單不算買過
        recent_fill = sorted({d for s_, d in fills_14d if s_ == sym}
                             | {eg.fill_date(o) for o in (reg.get("orders") or {}).values()
                                if o.get("symbol") == sym and o.get("transaction") == "B" and eg.filled_shares(o) > 0
                                and eg.fill_date(o) >= (today - timedelta(days=14)).isoformat()})
        if recent_fill:
            skip(sym, "R30", f"14 日內已有買進成交 {recent_fill}，冷卻中（一次一梯，不疊）"); continue
        if not breakout and below20:
            _shadow_record(today, sym, "cf-r30-below-sma20", float(prev), min(c["room_usd"], 3_000),
                           f"R30 回檔分支：前收 {prev:.2f} ≤ SMA20 {c['sma20']}，不接刀（30d 價更低 = 不買對）")
            skip(sym, "R30", f"回檔分支：前收 {prev:.2f} 已在 SMA20 {c['sma20']} 之下 → 不接刀，站回 SMA20 上再掛（影子 cf-r30-below-sma20）"); continue
        plan.append({"rule": "R30-add", "symbol": sym, "action": "BUY", "qty": qty,
                     "order": ({"type": "limit", "limit": limit, "duration": "day", "branch": "breakout"} if breakout
                               else {"type": "limit", "limit": round(limit, 2), "duration": "gtc", "expires_days": 10, "branch": "pullback"}),
                     "basis": (f"買強：+{c['unrealized_pct']:.0f}%、rev {c['rev_up_30d']:g}↑:{c['rev_down_30d']:g}↓、價 {c['last']} > SMA50 {c['sma50']}、權重 {c['weight_pct']}% → "
                               + (f"走強分支：前收 {prev:.2f} ≥ 20 日高 {c['high20']}，當日接半額度" if breakout else f"回檔分支：SMA20 {c['sma20']} 限價 GTC 10 日")
                               + f"，額度 ${c['room_usd']:,.0f}"),
                     "after": ["register-order --rule R30", "shadow record --kind cf-r30-add --correct-if over", "thesis 留痕（+30d 驗）"]})
    for oid, o in (reg.get("orders") or {}).items():
        if o.get("rule_ref") == "R30" and o.get("transaction") == "B" and o.get("symbol") not in r30_syms \
                and eg.is_open(o):
            plan.append({"rule": "R30-cancel", "symbol": o["symbol"], "action": "CANCEL", "qty": o.get("shares"),
                         "order": {"id": oid}, "basis": "R30 條件已不成立（revision 轉弱 / 跌破 SMA50 / 進 R28a 鎖 / 財報窗）→ 撤回檔買單", "after": []})

    # ── G. R25 修訂 sleeve 動作（guard 已算）───────────────────────────────
    for a in (st.get("sleeve") or {}).get("actions", []) or []:
        sleeve_pos = [p for p in positions.values() if p.get("bucket") == "sleeve(ETF)"]
        for p in sleeve_pos:
            if a["symbol"] not in ("SLEEVE", p["symbol"]):
                continue
            c = close_of(p["symbol"]) or p.get("last") or 0
            if a["action"] == "BUY_TO":
                # R25 規則 1 + 規則 4：目標權重平均分給 sleeve ETF，每檔分兩批——一半貼盤 day、一半 −4.5% GTC
                n_etf = max(len(sleeve_pos), 1)
                per = a.get("target_weight_pct", 8.0) / n_etf
                need_usd = max(0.0, (per - (p.get("weight_pct") or 0)) / 100 * total)
                if need_usd < 300 or not c:
                    continue
                if any(o.get("symbol") == p["symbol"] and o.get("rule_ref") == "R25" and o.get("transaction") == "B"
                       and eg.is_open(o) for o in (reg.get("orders") or {}).values()):
                    skip(p["symbol"], "R25", "已有 R25 在掛買單"); continue
                q1 = math.floor(need_usd * 0.5 / c); q2 = math.floor(need_usd * 0.5 / (c * 0.955))
                if q1 >= 1:
                    plan.append({"rule": "R25-sleeve", "symbol": p["symbol"], "action": "BUY", "qty": q1,
                                 "order": {"type": "limit", "limit": round(c * 1.002, 2), "duration": "day"},
                                 "basis": f"{a['why']} → sleeve 補到 {a.get('target_weight_pct')}%（第一批貼盤）", "after": ["register-order --rule R25"]})
                if q2 >= 1:
                    plan.append({"rule": "R25-sleeve-ladder", "symbol": p["symbol"], "action": "BUY", "qty": q2,
                                 "order": {"type": "limit", "limit": round(c * 0.955, 2), "duration": "gt90"},
                                 "basis": f"{a['why']} → 第二批 −4.5% GTC（R25 規則 4）", "after": ["register-order --rule R25"]})
                continue
            if a["action"] == "SELL_HALF":
                qty = math.floor(p["qty"] / 2)
            elif a["action"] in ("TRIM", "TRIM_TO"):
                tgt = a.get("target_weight_pct", 6.0)
                if a["symbol"] == "SLEEVE":
                    share = (p.get("weight_pct") or 0) / max((st.get("sleeve") or {}).get("weight_pct") or 1, 0.01)
                    tgt = tgt * share
                qty = math.floor(max(0.0, (p.get("weight_pct") or 0) - tgt) / 100 * total / c) if c else 0
            else:
                continue
            if qty >= 1:
                plan.append({"rule": "R25-sleeve", "symbol": p["symbol"], "action": "SELL", "qty": qty,
                             "order": {"type": "limit", "limit": round(c * 0.997, 2), "duration": DUR_SELL},
                             "basis": f"{a['why']} → {a['action']}；賣出所得停泊 SGOV（R24），redeploy 走飛輪", "after": ["register-order --rule R25", "R24 SGOV 買單同日"]})

    # ── H. 陳舊自動賣單：R23 / user-close-line / R25 的在掛賣單若非今日掛且仍未成交 → 撤（隔晚依新收盤重算重掛）──
    for oid, o in (reg.get("orders") or {}).items():
        rr = o.get("rule_ref") or ""
        if ((o.get("transaction") == "S" and (rr.split("-")[0] in ("R23", "R25") or rr.startswith("user-close-line")) and rr != "R23-bounce") or (o.get("transaction") == "B" and rr == "R24")) \
                and eg.is_open(o) \
                and (o.get("rule_registered_at") or o.get("first_seen") or "") < (today - timedelta(days=1)).isoformat():
            plan.append({"rule": f"{rr}-cancel", "symbol": o["symbol"], "action": "CANCEL", "qty": o.get("shares"),
                         "order": {"id": oid}, "basis": f"自動賣單 {oid}（{rr}）掛超過一個交易日未成交 → 撤，今晚依新收盤重算", "after": []})

    # ── 去重 / 優先序（衝突 C2 型）：同一標的同向只出一張單。用戶裁決收盤線 > R23（9/2 裁決：MYRG 以 $274 線取代 R23），
    #    R23-30 > R23-20；合併時在 basis 註明被吸收的規則，避免兩條規則各賣一次把認列桶賣穿 30% runner。
    merged, seen = [], {}
    prio = {"user-close-line": 3, "R23-failsafe": 3, "R23-30": 2, "R23-20": 1}
    for p in plan:
        # 分批梯（*-ladder）是刻意的第二張單，不與第一批合併
        # 撤單以單號去重（2026-12-17：原本同一檔兩張撤單被併成一張，漏撤的那張會跟新賣單一起成交）
        key = (("CANCEL", (p.get("order") or {}).get("id")) if p["action"] == "CANCEL"
               else (p["symbol"], p["action"], "ladder" if str(p.get("rule", "")).endswith("-ladder") else ""))
        if key not in seen:
            seen[key] = len(merged); merged.append(dict(p)); continue
        i = seen[key]; cur = merged[i]
        keep, drop = (p, cur) if prio.get(p["rule"], 0) > prio.get(cur["rule"], 0) else (cur, p)
        keep = dict(keep); keep["basis"] += f"｜同日 {drop['rule']} 亦觸發，已合併（不重複賣）"
        keep["merged_rules"] = sorted({cur.get("rule"), p.get("rule")} | set(cur.get("merged_rules", [])))
        merged[i] = keep
    plan = merged

    # ── 已在券商的同規則同向單 → 移到 skipped（晚間 pass 掛過的單，早上 briefing 讀 plan 不得重下）──
    open_by_key = {}
    cancel_ids = {(p.get("order") or {}).get("id") for p in plan if p.get("action") == "CANCEL"}   # 本輪要撤的單不算「已在掛」（反彈單撤換 / 失守線先撤反彈單）
    for oid, o in (reg.get("orders") or {}).items():
        if oid not in cancel_ids and eg.is_open(o):
            open_by_key.setdefault((o.get("symbol"), o.get("transaction"), (o.get("rule_ref") or "").split("-")[0]), []).append(oid)
    kept = []
    for p in plan:
        side = {"SELL": "S", "BUY": "B"}.get(p.get("action"))
        base = (p.get("rule") or "").split("-")[0] if p.get("rule") not in ("user-close-line",) else "user"
        dup = open_by_key.get((p.get("symbol"), side, base)) if side else None
        if dup:
            skip(p["symbol"], p["rule"], f"已在券商在掛 {dup}（昨晚 evening pass 掛的）— 不重下")
        else:
            kept.append(p)
    plan = kept

    # R28a：買方硬線清單（T6.5 條件 4 讀此；guard 已算）
    buy_locked = {s: p["buy_locked"] for s, p in positions.items() if p.get("buy_locked")}

    # C6：T6.5 新增曝險買單的現金可用性（現金停在 SGOV 時要先賣，T+1 才能用）
    r30_notional = sum(p["qty"] * p["order"]["limit"] for p in plan if p.get("rule") == "R30-add")
    if r30_notional and cash_available < r30_notional and (any(sellable.values()) or pending_ce_sells):
        short = r30_notional - cash_available
        plan += unpark_orders(short - pending_ce_sells, f"R30 買單合計 {r30_notional:,.0f} > 可用現金 {cash_available:,.0f}"
                              + (f"（已在掛停泊賣單 {pending_ce_sells:,.0f}）" if pending_ce_sells else "") + " → 先解泊（C6，T+1）")
        # C6「買單延一日」原本只寫在說明裡、execute 照掛 → 這裡真的把 R30 買單移出 plan，解泊成交後隔日再排
        for p in [p for p in plan if p.get("rule") == "R30-add"]:
            plan.remove(p)
            skip(p["symbol"], "R30", f"C6 現金未到位（可用 {cash_available:,.0f}），先解泊、買單延一日")
    cash_gate = {"cash_available": round(cash_available, 2), "parked_sgov": round(parked, 2), "parked_bench": round(parked_bench, 2), "pending_ce_sells": round(pending_ce_sells, 2),
                 "rule": "新倉/加碼買單金額 ≤ cash_available 才可當日執行；不足且 parked_sgov > 0 → 今日先掛 SGOV 賣（T+1），買單延一日；兩者皆無 → 列 🎯 待辦不下單"}
    if cash_available + pending_ce_sells < 3_000 and not any(p.get("rule") == "R24-unpark" for p in plan):
        plan += unpark_orders(3_000 - cash_available - pending_ce_sells,
                              f"可用現金 {cash_available:,.0f} < $3k 新曝險上限，停泊 {parked + parked_bench:,.0f} → 先解泊（C6，T+1）")

    # ── C7 無槓桿硬線（2026-10-13 用戶：「為啥要融資我又不想開槓桿」）──────────────────────────────
    # Firstrade 是融資帳戶：買單成交時現金不足，券商自動借、不會問。所以要守的不是「單張買單 ≤ 現金」，
    # 是「在掛買單合計 + 今日新買單 ≤ 現金 + T+1 到位的 SGOV 賣」——回檔梯正是在殺盤日一起成交，全部同時成交也不能借。
    # 超出 → ① 先砍今日新買單（SGOV 停泊買單除外）② 仍超 → 撤系統掛的在掛買單（金額大者先）；用戶自掛的不撤，列 🎯 給用戶。
    LEV_SYSTEM_RULES = ("R30", "R25", "plan", "R29a", "R20", "T6.5", "R24")

    def _notional(x):
        return (x.get("qty") or 0) * ((x.get("order") or {}).get("limit") or 0)

    # 新買單只看已到手的現金；停泊賣單成交前不算（成交後 cash 自然變多）。要不要撤既有買單才把在途賣單算進來，避免來回撤掛
    headroom = cash - pending_buys
    emb = st.get("embedded_leverage") or {}
    if emb.get("breach"):              # 2026-12-17：guard 說「不新增曝險」，執行層原本沒讀
        for x in [x for x in plan if x.get("action") == "BUY" and x.get("symbol") not in ("SGOV", "BIL")]:
            plan.remove(x)
            skip(x["symbol"], x["rule"], f"C7 內嵌槓桿 {emb.get('ratio')} > {emb.get('cap')} → 不新增曝險")
    lev = {"cash": round(cash, 2), "pending_ce_sells": round(pending_ce_sells, 2), "resting_buys": round(pending_buys, 2),
           "headroom_before": round(headroom, 2), "dropped_new": [], "cancel_resting": [], "user_resting_over": []}
    new_buys = sorted([x for x in plan if x.get("action") == "BUY" and x.get("symbol") not in ("SGOV", "BIL")], key=_notional, reverse=True)
    while new_buys and sum(_notional(x) for x in new_buys) > max(headroom, 0):
        x = new_buys.pop(0)
        plan.remove(x)
        lev["dropped_new"].append({"symbol": x["symbol"], "rule": x["rule"], "usd": round(_notional(x))})
        skip(x["symbol"], x["rule"], f"C7 無槓桿：新買單合計 > 可用現金 {max(headroom, 0):,.0f}（在掛買單已佔 {pending_buys:,.0f}）")
    if headroom + pending_ce_sells < 0:
        resting = [(oid, o) for oid, o in (reg.get("orders") or {}).items()
                   if eg.is_open(o) and o.get("transaction") == "B" and o.get("sec_type") == 1
                   and o.get("symbol") not in ("SGOV", "BIL")]
        is_sys = lambda o: (o.get("rule_ref") or "").split("-")[0] in LEV_SYSTEM_RULES  # noqa: E731
        sys_rest = sorted([t for t in resting if is_sys(t[1])],
                          key=lambda t: order_usd(t[1]), reverse=True)
        already = {x["order"]["id"] for x in plan if x.get("action") == "CANCEL"}
        deficit = -(headroom + pending_ce_sells)
        for oid, o in sys_rest:
            if deficit <= 0:
                break
            usd = order_usd(o)
            if oid not in already:
                plan.append({"rule": "C7-cancel", "symbol": o["symbol"], "action": "CANCEL", "qty": o.get("shares"), "order": {"id": oid},
                             "basis": f"無槓桿硬線：在掛買單 {pending_buys:,.0f} > 現金 {cash + pending_ce_sells:,.0f}（缺 {deficit:,.0f}）→ 撤 {o.get('rule_ref')} 買單 ${usd:,.0f}", "after": []})
                lev["cancel_resting"].append({"id": oid, "symbol": o["symbol"], "rule": o.get("rule_ref"), "usd": round(usd)})
            deficit -= usd
        if deficit > 0:
            lev["user_resting_over"] = [{"id": oid, "symbol": o["symbol"], "usd": round(order_usd(o))}
                                        for oid, o in resting if not is_sys(o)]
            lev["todo"] = f"🎯 系統買單撤完仍超過現金 {deficit:,.0f}：用戶自掛買單若全部成交會動用融資，請自行撤或縮"
    lev["headroom_after"] = round(headroom + sum(c["usd"] for c in lev["cancel_resting"]), 2)
    lev["rule"] = "在掛買單合計 + 當日新買單 ≤ 已到手現金（停泊賣單成交才算）；永不借券商的錢"

    # R23 影子模式：所有 R23-* 項目（含兩段式撤單/警報清理/失守線）轉 SHADOW——execute 只登影子不碰券商
    if R23_MODE == "shadow":
        for p_ in plan:
            if str(p_.get("rule", "")).startswith("R23"):
                p_["shadow_of"] = p_.get("action"); p_["action"] = "SHADOW"
                p_["basis"] = "🟣 R23 影子（2026-10-30 起不下單，只登 cf-r23-shadow）｜" + str(p_.get("basis", ""))
                p_["after"] = ["shadow record --kind cf-r23-shadow"]
    out = {"asof": today.isoformat(), "close_asof": closes.get("asof"), "pass": "preclose" if preclose else "close",
           "buffer": BUF, "mode": "dry-run" if not execute else "execute",
           "execute_unlock": EXECUTE_UNLOCK.isoformat(), "px_note": px_note,
           "plan": plan, "skipped": skipped, "cash_gate": cash_gate, "leverage_gate": lev, "buy_locked": buy_locked,
           "discipline": "T6.5 只執行本清單；新倉/加碼/選擇權開倉不在此；所有觸發以前一收盤判定（R17）"}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2))

    if stale_state:
        print(f"⚠️ position-state source={st.get('source')}（非 firstrade-live）→ 以下 plan 不可靠，僅供參考，execute 已被拒")
    print(f"🤖 auto_exec {out['mode']}（收盤 {out['close_asof']}）{px_note}")
    if plan:
        for p in plan:
            print(f"  ▶ {p['rule']:<15} {p['action']:<14} {p['symbol']:<6} {p.get('qty') or '':>4}  {p['basis']}")
    else:
        print("  （無機械單觸發）")
    for s in skipped:
        print(f"  · skip {s['rule']:<12} {s['symbol']:<6} {s['why']}")
    if execute:
        if today < EXECUTE_UNLOCK:
            print(f"⛔ --execute 鎖定中至 {EXECUTE_UNLOCK}")
            return 3
        if os.environ.get("AUTO_EXEC_LIVE") != "1":
            print("⛔ --execute 需要環境變數 AUTO_EXEC_LIVE=1（evening_pass.sh 會設；手動跑要明示）")
            return 3
        executed = execute_plan(plan, reg, today, preclose=preclose)
        out["executed"] = executed
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2))
        with open(ROOT / "research" / "auto-exec-log.jsonl", "a") as fh:
            for e in executed:
                fh.write(json.dumps({"date": today.isoformat(), **e}, ensure_ascii=False) + "\n")
        if any(e.get("status") == "user_skip" for e in executed):
            return 6
        return 0 if all(e.get("status") in ("placed", "cancelled", "cancel_moot", "skipped", "alert_removed", "shadow_recorded", "shadow_noop") for e in executed) else 4
    return 0


# ── v2 執行層（2026-09-15 用戶解鎖：MYRG 手動案——收盤破線到隔日 11:00 ET 才執行太慢）──────
# 走 trade_ledger._ft_call（firstrade-server venv 內全新 session），下 gt90 限價單：收盤後掛、次一交易日生效。
# 只做現股 BUY/SELL 限價與 CANCEL；CLOSE_SPREAD 仍推 Telegram 手掛（複式單只收 ET 7–16）。
def _ft_stock_order(sym, side, qty, price, duration="gt90"):
    import trade_ledger as tl
    snippet = (f"print(m._stock_order({sym!r}, {side!r}, {int(qty)}, 'limit', {duration!r}, {float(price)}, None, False))")
    return tl._ft_call(snippet)


def _ft_cancel(order_id):
    import trade_ledger as tl
    return tl._ft_call(f"print(m.cancel_order({order_id!r}))")


def _live_book(sym: str) -> tuple[float, dict]:
    """下賣單前向券商現查：(持有股數, {單號: 這一檔的賣單，含已成交已撤的})。抓不到就丟例外 → 這張不下。"""
    import trade_ledger as tl
    payload = tl.fetch_orders()
    if not isinstance(payload.get("items"), list):
        raise RuntimeError(f"委託簿抓取失敗：{str(payload)[:120]}")
    today = eg.now_et().date().isoformat()
    sells = {oid: o for oid, o in tl.parse_orders(payload, today).items()
             if o["symbol"] == sym and o["transaction"] == "S" and o.get("sec_type") in (1, None)}
    return float((tl.fetch_positions()["equities"].get(sym) or {}).get("qty") or 0), sells


def _order_now(oid: str) -> dict:
    """單一委託的最新狀態；查不到回 {}。"""
    import trade_ledger as tl
    try:
        return tl.parse_orders(tl.fetch_orders(), eg.now_et().date().isoformat()).get(oid) or {}
    except Exception:  # noqa: BLE001
        return {}


def _note_defensive_trim(sym, order_id, rule, today, action="trimmed"):
    """在該標的的 open 旗標 history 追加 action=trimmed（無旗標則建一個 r23-auto，deadline +21d）。
    R23 v3 反彈單只記 action=bounce_pending：guard 的峰值重置 / R28a 買方鎖只認 trimmed 與實際成交，掛單不算減碼。"""
    import subprocess
    try:
        d = _load(FLAGS, {"flags": []})
        f = next((x for x in d["flags"] if x.get("ticker") == sym and x.get("status") in ("open", "forced")), None)
        if f is None:
            subprocess.run([sys.executable, str(ROOT / "tools" / "trade_ledger.py"), "flag", "--ticker", sym, "--slug", "r23-auto",
                            "--reason", f"auto_exec {rule} 減碼 {today}（{order_id}）；殘倉交 R28b/R29 判定", "--deadline", (today + timedelta(days=21)).isoformat()],
                           capture_output=True, text=True, timeout=60)
            d = _load(FLAGS, {"flags": []})
            f = next((x for x in d["flags"] if x.get("ticker") == sym and x.get("status") in ("open", "forced")), None)
        if f is not None:
            f.setdefault("history", []).append({"date": today.isoformat(), "event": "auto_exec_trim" if action == "trimmed" else "auto_exec_bounce", "action": action,
                                                "note": f"{rule} {order_id}" + ("（券商已確認成交）" if action == "trimmed" else "（已掛單，未成交）")})
            FLAGS.write_text(json.dumps(d, ensure_ascii=False, indent=2))
    except Exception:  # noqa: BLE001
        pass


def execute_plan(plan, reg, today, preclose=False):
    import subprocess
    results = []
    open_same = {}
    for oid, o in (reg.get("orders") or {}).items():
        if eg.is_open(o):
            open_same.setdefault((o.get("symbol"), o.get("transaction")), []).append((oid, o.get("rule_ref")))
    planned = {oid: eg.filled_shares(o) for oid, o in (reg.get("orders") or {}).items()}     # 排計畫時各單已成交幾股
    cancelled_now = set()  # 10/20 SNPS：本輪剛撤的反彈單仍在 registry 標 SUBMITTED，被去重當成「已有同向單」而跳過失守賣單
    not_cancelled = set()      # 撤單沒確認成功的標的 → 同一檔的新賣單這一輪不送（2026-12-17：原本照送，兩張一起成交會超賣）
    first = {"CANCEL": 0, "SELL": 1}
    for p in sorted(plan, key=lambda p: first.get(p.get("action"), 2)):
        rule, sym, act = p.get("rule"), p.get("symbol"), p.get("action")
        rec = {"rule": rule, "symbol": sym, "action": act, "qty": p.get("qty"), "limit": (p.get("order") or {}).get("limit")}
        try:
            if act == "SHADOW":
                # R23 影子：不下單、不撤單、不動警報；只登一筆（同日同標的去重），讓 /trade-review 機械計分
                if p.get("shadow_of") in ("SELL", "BUY") and p.get("qty"):
                    px_ = (p.get("order") or {}).get("limit") or 0
                    _shadow_record(today, sym, "cf-r23-shadow", float(px_), round(float(p["qty"]) * float(px_), 2),
                                   f"auto_exec {rule} would {p['shadow_of']} {p['qty']}: {str(p.get('basis', ''))[:140]}")
                    rec.update(status="shadow_recorded", shadow_of=p.get("shadow_of"))
                else:
                    rec.update(status="shadow_noop", shadow_of=p.get("shadow_of"))
                results.append(rec); continue
            # 每次要動券商之前都再看一次暫停檔（2026-12-17：原本只在開頭看，guard 跑的幾分鐘內按「今天不要跑」擋不住）
            if act in ("CANCEL", "BUY", "SELL") and eg.user_skipped(today.isoformat()):
                rec.update(status="user_skip", why="用戶按了「今天不要跑」"); results.append(rec); continue
            if preclose and act in ("CANCEL", "BUY", "SELL"):      # 前面跑太久、已經收盤 → day 單會變成明天的單，留給收盤後那輪
                end = eg.session_close(today)
                if end is None or eg.now_et() >= end:
                    rec.update(status="skipped", why="已收盤，留給收盤後那一輪"); results.append(rec); continue
            if act == "CANCEL":
                r = _ft_cancel(p["order"]["id"])
                # 9/28 LITE：單已成交，券商回 400，log 仍記 cancelled → 對照時看起來像撤了一張成交單
                ok = not isinstance(r, dict) or r.get("statusCode", 200) == 200
                ok = ok and not (isinstance(r, dict) and r.get("error"))
                status = "cancelled"
                if not ok:             # 撤不掉多半是剛成交或早就不在了；查一次實際狀態再決定
                    now_o = _order_now(p["order"]["id"])
                    status = "cancel_moot" if now_o and not eg.is_open(now_o) else "cancel_failed"
                rec.update(status=status, broker=r)
                if status == "cancel_failed":
                    not_cancelled.add(sym)
                else:
                    cancelled_now.add(p["order"]["id"])
            elif act == "REMOVE_ALERT" and p.get("alert_id"):
                r = subprocess.run([sys.executable, str(ROOT / "tools" / "price_alerts.py"), "remove", "--id", p["alert_id"]],
                                   capture_output=True, text=True, timeout=30)
                rec.update(status="alert_removed" if r.returncode == 0 else "error", alert_id=p["alert_id"], out=((r.stdout or "") + (r.stderr or ""))[-120:].strip())
            elif act in ("BUY", "SELL") and (p.get("order") or {}).get("type") == "limit" and p.get("qty"):
                side = "S" if act == "SELL" else "B"
                # 去重兩層：①同規則同向在掛；②今天已掛過任何同標的同向單（不看 rule_ref——9/16 三個 pass 疊了三套 GLD/XLE，
                #   因為第一套下單後的後處理炸掉、沒登記 rule_ref，第二、三次都當沒掛過）
                dup = [oid for oid, rr in open_same.get((sym, side), []) if (rr or "").split("-")[0] == (rule or "").split("-")[0]]
                dup_today = [oid for oid, o in (reg.get("orders") or {}).items()
                             if o.get("symbol") == sym and o.get("transaction") == side
                             and (o.get("first_seen") or o.get("updated") or "")[:10] == today.isoformat()
                             and ("FILLED" in str(o.get("state", "")) or eg.is_open(o))]
                dup = [o for o in dup if o not in cancelled_now]
                dup_today = [o for o in dup_today if o not in cancelled_now]
                if dup or dup_today:
                    rec.update(status="skipped", why=f"今天已有同向單 {dup or dup_today}，不重掛"); results.append(rec); continue
                if act == "SELL":
                    if sym in not_cancelled:
                        rec.update(status="error", error="舊賣單沒撤成功，怕兩張一起成交，這張先不送；下一輪會再試"); results.append(rec); continue
                    # 股數以券商此刻的持股與在掛賣單為準：計畫是幾分鐘前算的，中間可能成交、或你在手機上賣過
                    import time
                    for attempt in range(3):
                        held, book = _live_book(sym)
                        resting = {k: o for k, o in book.items() if eg.is_open(o)}
                        if not (set(resting) & cancelled_now):
                            break
                        time.sleep(3)
                    else:
                        rec.update(status="error", error="券商還顯示舊賣單在掛，這張先不送；下一輪會再試"); results.append(rec); continue
                    lost = [k for k in cancelled_now if (reg["orders"].get(k) or {}).get("symbol") == sym
                            and (reg["orders"].get(k) or {}).get("transaction") == "S" and k not in book]
                    if lost:
                        rec.update(status="error", error=f"剛撤的舊單 {lost[0]} 查不到最後成交幾股，這張先不送；下一輪會再試"); results.append(rec); continue
                    # 排計畫到現在之間新成交的股數 → 從這張扣掉（撤單當下舊單剛好成交，照原股數再賣就賣過頭）
                    new = {k: eg.filled_shares(o) - planned.get(k, 0) for k, o in book.items() if eg.filled_shares(o) > planned.get(k, 0)}
                    if new:
                        same_line = sum(v for k, v in new.items() if p.get("alert_id") and (reg["orders"].get(k) or {}).get("alert_id") == p["alert_id"])
                        q2 = int(p["qty"] - sum(new.values()))
                        if q2 < 1:
                            rec.update(status="skipped", why=f"舊單剛成交 {sum(new.values()):g} 股，不用再賣"); results.append(rec); continue
                        p = {**p, "qty": q2, **({"alert_target": float(p["alert_target"]) - (sum(new.values()) - same_line)} if p.get("alert_target") else {})}
                        rec.update(qty=q2, capped=True)
                    room = math.floor(held - float(p.get("keep") or 0) - sum(eg.remaining(o) for o in resting.values()) + 1e-9)
                    if room < p["qty"]:
                        if room < 1:
                            rec.update(status="skipped", why=f"持有 {held:g} 股、已有賣單在掛，沒有可再賣的股數"); results.append(rec); continue
                        # 目標只因「手上沒那麼多股」才調低；被別張在掛賣單佔住的，目標不變、之後補（否則那張撤掉後線已經不見）
                        short = max(0, p["qty"] - max(0, math.floor(held - float(p.get("keep") or 0) + 1e-9)))
                        p = {**p, "qty": room, **({"alert_target": float(p["alert_target"]) - short} if p.get("alert_target") else {})}
                        rec.update(qty=room, capped=True)
                    if eg.user_skipped(today.isoformat()):
                        rec.update(status="user_skip", why="用戶按了「今天不要跑」"); results.append(rec); continue
                dur = "day" if (p.get("order") or {}).get("duration") == "day" else "gt90"
                r = _ft_stock_order(sym, act.lower(), p["qty"], p["order"]["limit"], dur)
                res = r.get("result") or r
                oid = res.get("order_id") if isinstance(res, dict) else None
                if not oid or any(k in str(res.get("state") or "").upper() for k in ("REJECT", "CANCEL")):
                    rec.update(status="error", broker=r); results.append(rec); continue
                is_bounce = (p.get("order") or {}).get("stage") == "bounce"
                rec.update(status="placed", order_id=oid, state=res.get("state"), duration=dur)
                if is_bounce:
                    rec.update(stage="bounce", failsafe=(p.get("failsafe") or {}).get("level"), refresh=bool(p.get("refresh")))
                results.append(rec)  # 單已在券商——先記 placed，後處理任何錯誤都不能把它變成 error
                base_rule = (rule or "").split("-")[0] if rule not in ("user-close-line", "options-mgmt") else rule
                # 立刻登記到 registry（含 first_seen=今天），讓下一個 pass 的去重看得到；其餘後處理各自 try
                reg.setdefault("orders", {})[oid] = {"symbol": sym, "transaction": side, "shares": p["qty"], "limit_price": p["order"]["limit"],
                                                     "state": "ORDER-REQUESTED", "first_seen": today.isoformat(), "rule_ref": ("R23-bounce" if is_bounce else base_rule),
                                                     "sec_type": 1, "rule_registered_at": today.isoformat()}
                if base_rule in ("R23", "user-close-line") and not is_bounce:      # 成交才算減碼、才撤線：交給下一輪開頭的 reconcile
                    reg["orders"][oid].update(defensive=True, held_before=held, sells_before={k: eg.filled_shares(o) for k, o in book.items() if eg.filled_shares(o)}, **({"alert_id": p["alert_id"], "alert_target": p.get("alert_target") or p["qty"]} if p.get("alert_id") else {}))
                try:
                    _save_registry(reg)
                except Exception as e:  # noqa: BLE001
                    rec["post_error"] = f"registry write: {e}"
                for step in ("trim_note", "failsafe", "shadow"):
                    try:
                        if step == "trim_note" and is_bounce and not p.get("refresh"):
                            _note_defensive_trim(sym, oid, rule, today, action="bounce_pending")
                        elif step == "failsafe" and p.get("failsafe") and not p.get("refresh"):
                            fs = p["failsafe"]
                            subprocess.run([sys.executable, str(ROOT / "tools" / "price_alerts.py"), "add", "--symbol", sym, "--below", str(fs["level"]),
                                            "--mode", "close_confirm", "--id", fs["alert_id"], "--expires", (today + timedelta(days=60)).isoformat(),
                                            "--note", f"→ 動作：收盤 < {fs['level']} 失守 → 賣 {sym} {fs['qty']} 股（R23 兩段式失守線 = 10 日收盤低 −3%；auto_exec 先撤反彈單 {oid} 再貼盤賣）。這不是買進訊號、不是加碼點"],
                                           capture_output=True, text=True, timeout=30)
                        elif step == "shadow":
                            kind = {"R30": "cf-r30-add", "R23": "cf-r23-exec", "user": "cf-r23-exec", "R25": "cf-r25-sleeve"}.get(base_rule.split("-")[0])
                            if kind and not p.get("refresh"):
                                subprocess.run([sys.executable, str(ROOT / "tools" / "shadow_signals.py"), "record", "--kind", kind, "--ticker", sym,
                                                "--price", str(p["order"]["limit"]), "--size", str(round(p["qty"] * p["order"]["limit"], 2)),
                                                "--correct-if", "over" if act == "BUY" else "under", "--note", f"auto_exec {rule} {oid}"],
                                               capture_output=True, text=True, timeout=60)
                    except Exception as e:  # noqa: BLE001
                        rec[f"post_error_{step}"] = str(e)[-120:]
                continue
            else:
                rec.update(status="skipped", why="非現股限價單（CLOSE_SPREAD/GTC-tier 類）→ Telegram 手掛")
        except Exception as e:  # noqa: BLE001
            rec.update(status="error", error=str(e)[-200:])
        results.append(rec)
    try:
        subprocess.run([sys.executable, str(ROOT / "tools" / "trade_ledger.py"), "snapshot-orders"], capture_output=True, text=True, timeout=120)
    except Exception:  # noqa: BLE001
        pass
    return results


def audit(day: str | None = None) -> int:
    """乾跑對照：當天 plan vs 實際（order-registry 當天出現的單 + trade-ledger 當天成交）。
    三類差異：missed（plan 有、實際沒下）/ unplanned（實際下了機械型賣單、plan 沒有）/ mismatch（股數差）。
    exit 2 = 有差異（runner 直推 Telegram）；0 = 一致或當天無 plan。結果 append 到 research/auto-exec-audit.jsonl。
    時序：runner 早上（ET 11:00）用「前一收盤」產 plan → 同日 briefing 執行 → 同日事後 audit，三者同一個 date。
    手動在盤後跑 main() 會產生「今日 asof、明日才執行」的 plan，此時 --audit 會報預告性 missed，忽略即可（不要寫進帳）。"""
    day = day or date.today().isoformat()
    plan_doc = _load(OUT, {})
    plan = plan_doc.get("plan", []) if plan_doc.get("asof") == day else []
    reg = _load(REGISTRY, {})
    fills = []
    led = ROOT / "research" / "trade-ledger.jsonl"
    if led.exists():
        for line in led.read_text().splitlines():
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("date") == day:
                fills.append(r)
    orders_today = [o for o in (reg.get("orders") or {}).values()
                    if (o.get("placed") or o.get("first_seen")) == day]
    side_map = {"SELL": "S", "BUY": "B"}
    issues = []
    for p in plan:
        if p["action"] not in side_map:
            continue  # spread/GTC-tier 類先不比對
        want = side_map[p["action"]]
        got_o = [o for o in orders_today if o.get("symbol") == p["symbol"] and o.get("transaction") == want]
        got_f = [f for f in fills if f.get("symbol") == p["symbol"] and f.get("side", "").upper().startswith("SOLD" if want == "S" else "BOUGHT")]
        if not got_o and not got_f:
            issues.append({"type": "missed", "symbol": p["symbol"], "rule": p["rule"], "qty": p.get("qty"),
                           "msg": f"plan 要 {p['action']} {p['symbol']} {p.get('qty')}，當天無掛單也無成交"})
        else:
            qty_got = sum((o.get("shares") or 0) for o in got_o) or sum((f.get("qty") or 0) for f in got_f)
            if p.get("qty") and abs(qty_got - p["qty"]) > 0.5:
                issues.append({"type": "mismatch", "symbol": p["symbol"], "rule": p["rule"],
                               "msg": f"plan {p['qty']} 股 vs 實際 {qty_got:g} 股"})
    planned_sells = {p["symbol"] for p in plan if p["action"] == "SELL"}
    # 規則單成交也算 planned：有 rule_ref 的單（register-order 登記過）= 系統決策，不論是機器掛的還是用戶照 plan 手動下的
    # （9/15 MYRG：9/14 plan 的 14 股由用戶 09:35 手動執行，plan 當天早上重算後已無此項 → 舊邏輯誤報 unplanned）
    for oid, o in (reg.get("orders") or {}).items():
        if o.get("rule_ref") and o.get("transaction") == "S" and "FILLED" in str(o.get("state", "")) \
                and (o.get("rule_registered_at") or o.get("first_seen") or "")[:10] == day:
            planned_sells.add(o.get("symbol"))
    st = _load(STATE, {})
    buckets = {p["symbol"]: p.get("bucket") for p in st.get("positions", [])}
    for f in fills:
        if f.get("side", "").upper().startswith("SOLD") and f.get("symbol") not in planned_sells \
                and buckets.get(f.get("symbol")) == "認列" and not f.get("symbol", "").endswith(("C", "P")) \
                and len(f.get("symbol", "")) <= 5:
            issues.append({"type": "unplanned", "symbol": f["symbol"],
                           "msg": f"認列桶 {f['symbol']} 賣 {f.get('qty')} 股不在 plan（模型自判機械觸發？或非機械賣出）"})
    rec = {"date": day, "plan_n": len(plan), "issues": issues}
    with open(ROOT / "research" / "auto-exec-audit.jsonl", "a") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if not plan and not issues:
        print(f"🧾 auto_exec audit {day}：當天無 plan、無認列桶非計畫賣出"); return 0
    if not issues:
        print(f"🧾 auto_exec audit {day}：plan {len(plan)} 項全部對上 ✅"); return 0
    print(f"🧾 auto_exec audit {day}：{len(issues)} 項差異")
    for i in issues:
        print(f"  ✗ {i['type']:<9} {i['symbol']:<6} {i['msg']}")
    return 2


if __name__ == "__main__":
    if "--reconcile" in sys.argv:
        sys.exit(cmd_reconcile())
    if "--audit" in sys.argv:
        d = [a for a in sys.argv[1:] if re.match(r"\d{4}-\d{2}-\d{2}$", a)]
        sys.exit(audit(d[0] if d else None))
    sys.exit(main(sys.argv[1:]))
