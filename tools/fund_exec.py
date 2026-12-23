#!/usr/bin/env python3
"""fund_exec.py — 補足卡按下當場執行（2026-12-23 用戶「好的」；FIVE 案）

補足卡（`fund-<代號>-<日期>`，reentry_gate.py live 在現金不夠買滿起手倉時開的）原本按了只記錄、
等下一次簡報才下單。簡報 11:00 跑完之後才按，就要等到隔天——FIVE 12/23 11:20 按、到 15:20 用戶來問才補做。
現在 tg_flag_decisions.py 收到「賣停泊 ETF 補足」或「只買現金夠的」就在背景叫這支：

  1. 只在開盤後 5 分鐘到收盤前 5 分鐘之間做；休市、或按了「今天不要跑」→ 不動，留給下一次簡報（原本的路）。
  2. 向券商現抓現金、持股、委託簿與報價，交給 `reentry_gate.py live` 重判（門檻、名額、財報窗、槓桿照舊）。
     股數與限價一律用它的輸出，這裡不自己算。
  3. 要賣停泊 ETF 的：day 限價單掛在買價下方一點，等成交；等不到就撤掉、不買（C7 不開槓桿）。
  4. 在掛買單 + 這張 ≤ 現金才掛買單（gt90 限價），向券商確認狀態後登記單號、結掉卡片、補 journal。
  5. 不管結果如何都發一則 Telegram。沒做成的，卡片保留 answered，下一次簡報照原流程再判。

同一張卡只會跑一次（檔案鎖 + 卡片狀態）；執行期間寫 `fund-exec-inflight.json`，簡報的 `live` 看到會跳過這一檔。

Usage：
  python3 tools/fund_exec.py run --card fund-five-20261223 [--dry-run] [--force-hours]
  python3 tools/fund_exec.py selftest
"""
import argparse
import fcntl
import json
import math
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import exec_gates as eg  # noqa: E402

DECISIONS = ROOT / "research" / "decisions.json"
POS_STATE = ROOT / "research" / "position-state.json"
ROSTER = ROOT / "research" / "roster.json"
CACHE = ROOT / "briefing-out" / "cache"
INFLIGHT = CACHE / "fund-exec-inflight.json"
LOG = ROOT / "research" / "fund-exec-log.jsonl"
FUND_PREFIX = "fund-"
KEYS = ("fund", "small")
OPEN_GRACE_MIN = 5           # 開盤後、收盤前各留幾分鐘不做
SELL_HAIRCUT = 0.001         # 賣停泊 ETF 的限價 = 買價 × (1 − 0.1%)：一定吃得到買價，又不是市價單
FILL_WAIT_S = (5, 10, 15, 30)  # 等賣單成交：每隔幾秒查一次（共 60 秒）
MAX_SPREAD = 0.01            # 買賣價差超過 1% = 報價不正常，不做
BAD_STATES = ("REJECT", "CANCEL", "EXPIRE")


def jload(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:  # noqa: BLE001
        return default


def in_session(now: datetime) -> bool:
    close = eg.session_close(now.date())
    if close is None:
        return False
    start = now.replace(hour=9, minute=30, second=0, microsecond=0) + timedelta(minutes=OPEN_GRACE_MIN)
    return start <= now <= close - timedelta(minutes=OPEN_GRACE_MIN)


def sell_limit(bid: float) -> float:
    return math.floor(bid * (1 - SELL_HAIRCUT) * 100) / 100


def quote_ok(q: dict) -> str | None:
    bid, ask = float(q.get("bid") or 0), float(q.get("ask") or 0)
    if bid <= 0 or ask <= 0 or ask < bid:
        return f"報價不完整（買 {bid}／賣 {ask}）"
    if (ask - bid) / bid > MAX_SPREAD:
        return f"買賣價差 {(ask - bid) / bid:.1%} 太大"
    return None


def no_leverage(cash: float, open_buys: float, cost: float) -> bool:
    """C7：在掛買單 + 這張 ≤ 已到手的現金。"""
    return open_buys + cost <= cash + 0.005


def open_buy_notional(orders: dict) -> float:
    return sum(eg.remaining(o) * float(o.get("limit_price") or 0) for o in orders.values()
               if o.get("transaction") == "B" and o.get("sec_type") in (1, None) and eg.is_open(o))


def card_of(card_id: str) -> dict | None:
    return next((d for d in jload(DECISIONS, {"decisions": []}).get("decisions", []) if d.get("id") == card_id), None)


# ── 券商（走 trade_ledger._ft_call：firstrade-server venv 內全新 session）─────────────
def ft_quote(sym: str) -> dict:
    import trade_ledger as tl
    return (tl._ft_call(f"print(m.get_single_quote({sym!r}))") or {}).get("result") or {}


def ft_orders() -> dict:
    import trade_ledger as tl
    payload = tl.fetch_orders()
    if not isinstance(payload.get("items"), list):
        raise RuntimeError(f"委託簿抓取失敗：{str(payload)[:120]}")
    return tl.parse_orders(payload, eg.now_et().date().isoformat())


def ft_place(sym: str, side: str, qty: int, price: float, duration: str) -> str:
    import trade_ledger as tl
    r = tl._ft_call(f"print(m._stock_order({sym!r}, {side!r}, {int(qty)}, 'limit', {duration!r}, {float(price)}, None, False))")
    oid = ((r or {}).get("result") or {}).get("order_id")
    if not oid or (r or {}).get("error"):
        raise RuntimeError(f"券商沒收單：{str(r)[:200]}")
    return oid


def ft_cancel(oid: str):
    import trade_ledger as tl
    return tl._ft_call(f"print(m.cancel_order({oid!r}))")


def run_tool(args: list[str], timeout: int = 120) -> tuple[int, str]:
    r = subprocess.run([sys.executable, str(TOOLS / args[0]), *args[1:]], capture_output=True, text=True, timeout=timeout, cwd=str(ROOT))
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def notify(text: str, dry: bool) -> None:
    try:
        run_tool(["tg_send.py", text] + (["--dry-run"] if dry else []), timeout=60)
    except Exception:  # noqa: BLE001
        pass


def log(entry: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(json.dumps({"at": eg.now_et().isoformat(timespec="seconds"), **entry}, ensure_ascii=False) + "\n")


def set_inflight(tk: str, on: bool) -> None:
    d = jload(INFLIGHT, {}) or {}
    if on:
        d[tk] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    else:
        d.pop(tk, None)
    INFLIGHT.parent.mkdir(parents=True, exist_ok=True)
    INFLIGHT.write_text(json.dumps(d))


def journal(lines: list[str]) -> None:
    p = ROOT / "journal" / f"{eg.now_et().date().isoformat()}.md"
    if p.exists():          # 沒有當日 journal 就不建（骨架由 briefing／journal_stub 生成），成交仍由下一次簡報對帳
        with p.open("a") as f:
            f.write(f"\n### {eg.now_et():%H:%M} ET 補足卡當場執行（fund_exec.py）\n" + "\n".join(f"- {x}" for x in lines) + "\n")


# ── 主流程 ────────────────────────────────────────────────────────────────
def execute(card_id: str, dry: bool, force_hours: bool) -> tuple[str, str]:
    """回 (結果代碼, 給用戶看的一段話)。結果代碼 done 以外，卡片都保留 answered 給下一次簡報。"""
    card = card_of(card_id)
    if not card or not card_id.startswith(FUND_PREFIX):
        return "not-fund-card", ""
    key = (card.get("answer") or {}).get("key")
    if card.get("status") != "answered" or key not in KEYS:
        return "not-answered", ""
    tk = card["ticker"]
    now = eg.now_et()
    later = "卡片保留，下一次簡報照原流程處理。"
    if not force_hours and not in_session(now):
        return "closed", f"⏳ {tk} 補足卡：現在不是盤中，沒有下單。{later}"
    if eg.user_skipped(now.date().isoformat()):
        return "user-skip", f"⏸ {tk} 補足卡：你今天按了「今天不要跑」，沒有下單。{later}"
    if jload(POS_STATE, {}).get("asof") != now.date().isoformat():
        return "stale-state", f"⚠️ {tk} 補足卡：今天的持倉檢查還沒跑過，名額與槓桿沒辦法確認，沒有下單。{later}"

    import trade_ledger as tl
    pos, orders = tl.fetch_positions(), ft_orders()
    if (pos["equities"].get(tk) or {}).get("qty"):
        return "held", f"⚠️ {tk} 補足卡：帳上已經有 {tk}，沒有再買。{later}"
    if any(o["symbol"] == tk and o.get("transaction") == "B" and eg.is_open(o) for o in orders.values()):
        return "dup-buy", f"⚠️ {tk} 補足卡：已經有一張 {tk} 買單在掛，沒有再掛。{later}"

    parking = [s for s in (jload(ROSTER, {}).get("benchmark_parking") or []) if (pos["equities"].get(s) or {}).get("qty")]
    quotes = {s: ft_quote(s) for s in [tk, *parking]}
    bad = quote_ok(quotes[tk])
    if bad:
        return "bad-quote", f"⚠️ {tk} 補足卡：{tk} {bad}，沒有下單。{later}"
    prices = {tk: float(quotes[tk].get("last") or quotes[tk]["ask"])}
    prices.update({s: float(quotes[s]["bid"]) for s in parking if not quote_ok(quotes[s])})
    rc, out = run_tool(["reentry_gate.py", "live", "--dry-run", "--inflight-ok", "--cash", str(pos["cash"]),
                        "--pending-buy", str(round(open_buy_notional(orders), 2)),
                        "--prices", ",".join(f"{k}={v}" for k, v in prices.items())])
    try:
        plan = json.loads(out[out.find("{"):])
    except Exception:  # noqa: BLE001
        return "gate-error", f"⚠️ {tk} 補足卡：重判程式出錯，沒有下單。{later}"
    od = next((o for o in plan.get("orders", []) if o.get("symbol") == tk), None)
    if not od:
        why = next((s.get("why") for s in plan.get("skipped", []) if s.get("ticker") == tk), "即時價重判沒有出單")
        return "gate-skip", f"⚠️ {tk} 補足卡：用即時價重判後不買——{why}。{later}"
    qty, limit, fund = int(od["qty"]), float(od["order"]["limit"]), od.get("fund")
    if key == "small" and fund:
        return "gate-skip", f"⚠️ {tk} 補足卡：你選只買現金夠的，但重判結果要賣停泊 ETF，沒有下單。{later}"
    if dry:
        return "dry-run", json.dumps({"buy": {"symbol": tk, "qty": qty, "limit": limit}, "fund": fund}, ensure_ascii=False)

    done_lines, sell_txt = [], ""
    if fund:
        fs, fq = fund["symbol"], int(fund["shares"])
        if any(o["symbol"] == fs and o.get("transaction") == "S" and eg.is_open(o) for o in orders.values()):
            return "dup-sell", f"⚠️ {tk} 補足卡：已經有一張 {fs} 賣單在掛，怕重複賣，沒有下單。{later}"
        fpx = sell_limit(float(quotes[fs]["bid"]))
        sid = ft_place(fs, "sell", fq, fpx, "day")
        log({"card": card_id, "step": "sell", "symbol": fs, "qty": fq, "limit": fpx, "order_id": sid})
        so = {}
        for w in FILL_WAIT_S:
            time.sleep(w)
            so = ft_orders().get(sid) or {}
            if eg.filled_shares(so) >= fq:
                break
        run_tool(["trade_ledger.py", "register-order", "--id", sid, "--rule", "R33"])
        if eg.filled_shares(so) < fq:
            ft_cancel(sid)
            got = eg.filled_shares(so)
            log({"card": card_id, "step": "sell-unfilled", "order_id": sid, "filled": got})
            journal([f"`{card_id}`：賣 {fs} {fq} 股 @{fpx}（{sid}）一分鐘內只成交 {got:g} 股 → 已送撤單，{tk} 沒買。"])
            return "sell-unfilled", (f"⚠️ {tk} 補足卡：賣 {fq} 股 {fs} @{fpx}（{sid}）一分鐘內只成交 {got:g} 股，已送撤單，{tk} 沒有買。"
                                     f"請在 App 確認 {sid} 已撤。{later}")
        avg = float(so.get("avg_exe_price") or fpx)
        sell_txt = f"賣 {fq} 股 {fs} @{avg:.2f}（{sid}）"
        done_lines.append(f"賣 {fs} {fq} 股 @{avg:.2f}（{sid}，day 限價，全數成交）。")

    cash = float(tl.fetch_positions()["cash"])
    open_buys = open_buy_notional(ft_orders())
    if not no_leverage(cash, open_buys, qty * limit):
        log({"card": card_id, "step": "c7-block", "cash": cash, "open_buys": open_buys, "cost": qty * limit})
        journal(done_lines + [f"`{card_id}`：現金 ${cash:,.0f}、在掛買單 ${open_buys:,.0f}，再掛 {tk} ${qty * limit:,.0f} 會超過現金（C7）→ 沒掛。"])
        return "c7-block", (f"⚠️ {tk} 補足卡：{sell_txt + '之後，' if sell_txt else ''}現金 ${cash:,.0f}、在掛買單 ${open_buys:,.0f}，"
                            f"再掛 {tk} ${qty * limit:,.0f} 會超過現金，沒有掛（不開槓桿）。{later}")
    bid = ft_place(tk, "buy", qty, limit, "gt90")
    time.sleep(3)
    bo = ft_orders().get(bid) or {}
    state = str(bo.get("state") or "UNKNOWN")
    log({"card": card_id, "step": "buy", "symbol": tk, "qty": qty, "limit": limit, "order_id": bid, "state": state})
    if any(b in state.upper() for b in BAD_STATES):
        journal(done_lines + [f"`{card_id}`：{tk} 買單 {qty} 股 @{limit}（{bid}）被券商退回（{state}）。"])
        return "buy-rejected", f"⚠️ {tk} 補足卡：{sell_txt + '之後，' if sell_txt else ''}買單 {qty} 股 @{limit}（{bid}）被券商退回（{state}）。{later}"
    rule = od.get("rule") or "R35"
    note = f"{sell_txt + '；' if sell_txt else ''}掛 {qty} 股 @{limit}（單號 {bid}）；fund_exec 當場執行"
    run_tool(["trade_ledger.py", "register-order", "--id", bid, "--rule", rule])
    run_tool(["reentry_gate.py", "mark-bought", tk, "--order-id", bid, "--qty", str(qty), "--limit", str(limit), "--state", state])
    for cid in {c for c in (od.get("card_id"), card_id) if c}:
        run_tool(["decision_ledger.py", "done", "--id", cid, "--note", note])
    filled = eg.filled_shares(bo) >= qty
    done_lines.append(f"{'買進' if filled else '掛'} {tk} {qty} 股 @{limit} gt90（{bid}，{rule} 起手倉，約 ${qty * limit:,.0f}）"
                      f"{'，已成交' if filled else '，未成交在掛，7 天沒成交照規則撤'}。")
    journal([f"`{card_id}` 按「{(card.get('answer') or {}).get('label')}」→ 當場執行。"] + done_lines)
    last = prices[tk]
    tail = "已成交。" if filled else (f"現價 {last:g}，要回到 {limit:g} 才成交；7 天沒成交會撤單。" if last > limit else "還沒成交，7 天沒成交會撤單。")
    return "done", f"✅ 已自動執行（{tk} 補足卡）\n" + (f"{sell_txt}，成交。\n" if sell_txt else "") + f"掛 {tk} 買 {qty} 股 @{limit:g}（{bid}）。{tail}"


def cmd_run(a) -> int:
    CACHE.mkdir(parents=True, exist_ok=True)
    lock = (CACHE / f"fund-exec-{a.card}.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print(json.dumps({"card": a.card, "result": "already-running"}))
        return 0
    tk = (card_of(a.card) or {}).get("ticker")
    try:
        if tk and not a.dry_run:
            set_inflight(tk, True)
        code, msg = execute(a.card, a.dry_run, a.force_hours)
    except Exception as e:  # noqa: BLE001
        code, msg = "error", (f"⚠️ {tk or a.card} 補足卡：執行到一半出錯（{str(e)[:160]}）。"
                              "可能已經送出部分委託，請在 App 看一下委託簿；卡片保留，下一次簡報會先對帳再處理。")
    finally:
        if tk and not a.dry_run:
            set_inflight(tk, False)
    log({"card": a.card, "result": code, "dry_run": a.dry_run})
    if msg and code != "dry-run":
        notify(msg, a.dry_run)
    print(json.dumps({"card": a.card, "result": code, "message": msg}, ensure_ascii=False))
    return 0 if code in ("done", "dry-run", "closed", "user-skip", "not-answered", "not-fund-card") else 2


def cmd_selftest(_a) -> int:
    from zoneinfo import ZoneInfo
    et = ZoneInfo("America/New_York")
    assert in_session(datetime(2026, 12, 23, 11, 20, tzinfo=et))
    assert not in_session(datetime(2026, 12, 23, 9, 32, tzinfo=et))          # 開盤頭 5 分鐘不做
    assert not in_session(datetime(2026, 12, 23, 15, 57, tzinfo=et))         # 收盤前 5 分鐘不做
    assert not in_session(datetime(2026, 12, 23, 18, 0, tzinfo=et))
    assert not in_session(datetime(2026, 12, 26, 11, 0, tzinfo=et))          # 週六
    assert not in_session(datetime(2026, 12, 24, 13, 30, tzinfo=et))         # 半天交易日下午
    assert sell_limit(674.03) == 673.35 and sell_limit(100.0) == 99.9
    assert quote_ok({"bid": 176.29, "ask": 176.68}) is None
    assert quote_ok({"bid": 0, "ask": 176.68}) and quote_ok({"bid": 100, "ask": 102}) and quote_ok({"bid": 101, "ask": 100})
    assert no_leverage(6037.0, 0.0, 2105.4) and not no_leverage(3341.65, 2000.0, 2105.4)
    assert no_leverage(2105.4, 0.0, 2105.4)
    od = {"a": {"transaction": "B", "sec_type": 1, "state": "ORDER-SUBMITTED", "shares": 10, "filled": 4, "limit_price": 50.0},
          "b": {"transaction": "S", "sec_type": 1, "state": "ORDER-SUBMITTED", "shares": 10, "filled": 0, "limit_price": 50.0},
          "c": {"transaction": "B", "sec_type": 1, "state": "ORDER-FULL-FILLED", "shares": 10, "filled": 10, "limit_price": 50.0}}
    assert open_buy_notional(od) == 300.0
    print("selftest ok")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="補足卡按下當場執行")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--card", required=True)
    r.add_argument("--dry-run", action="store_true", help="現抓券商資料、重判、印出會下的單；不下單、不發訊息")
    r.add_argument("--force-hours", action="store_true", help="不看盤中時間（只給 --dry-run 測試用）")
    sub.add_parser("selftest")
    a = p.parse_args()
    if a.cmd == "run" and a.force_hours and not a.dry_run:
        p.error("--force-hours 只能跟 --dry-run 一起用")
    return {"run": cmd_run, "selftest": cmd_selftest}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
