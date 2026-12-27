#!/usr/bin/env python3
"""
trade_ledger.py — Structured fill ledger with decision attribution and
benchmark-adjusted alpha scoring.

Answers the question the prose journals cannot: for each trade, *who decided*
(the plan, or a discretionary override), and did that decision beat simply
holding the benchmark?

Deterministic by design: ingest/dedup, order-registry matching, the origin
priority chain, split adjustment, and alpha arithmetic all live here. The calling
skill (/trade-review) supplies only the reasoning judgment ("was the signal
available at the time?").

Storage
  research/trade-ledger.jsonl    one fill per line, keyed by fill_id
  research/order-registry.json   {order_id: {...}} snapshots of resting orders
  briefing-out/cache/eod-prices.json   EODHD daily closes (benchmark + symbols)

Why the order registry: Firstrade's order_status endpoint returns ONLY currently
open orders — filled and cancelled ones vanish. So order_id → fill linkage is
prospective: snapshot each briefing, and when a fill lands we can match it to the
order that produced it. See ORIGIN_CHAIN below for how retro fills are handled.

Usage
  python3 tools/trade_ledger.py snapshot-orders
  python3 tools/trade_ledger.py ingest --range ly
  python3 tools/trade_ledger.py ingest --from 2026-01-01 --to 2026-07-25
  python3 tools/trade_ledger.py backfill-origin
  python3 tools/trade_ledger.py score --by origin
  python3 tools/trade_ledger.py score --by origin-side --since 2026-06-01
  python3 tools/trade_ledger.py stats
  python3 tools/trade_ledger.py orders
  python3 tools/trade_ledger.py annotate --id <fill_id> --origin user --evidence "..."
"""

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import exec_gates as eg  # noqa: E402
DEFAULT_LEDGER = ROOT / "research" / "trade-ledger.jsonl"
DEFAULT_REGISTRY = ROOT / "research" / "order-registry.json"
DEFAULT_FLAGS = ROOT / "research" / "position-flags.json"
PRICE_CACHE = ROOT / "briefing-out" / "cache" / "eod-prices.json"
FT_SERVER_DIR = Path("/Users/supatrick/laptop/project/mcp-servers/firstrade-server")

VALID_ORIGINS = {"system", "user", "unknown"}
VALID_CONF = {"high", "low"}

# ── benchmark map ───────────────────────────────────────────────────────────
# Semis / AI hardware move with SMH, not SPY; scoring a semi buy against SPY
# during a chip selloff manufactures fake alpha. Everything else → SPY.
SEMI_AI = {
    "AMD", "ANET", "ARM", "ASML", "AVGO", "COHR", "CRDO", "DIOD", "ICHR",
    "INTC", "LITE", "LRCX", "MRVL", "MU", "NVDA", "ON", "ONTO", "QCOM",
    "SNPS", "STX", "TSM", "CIEN", "CDNS", "KLAC", "AMAT", "TER",
}
BENCH_DEFAULT = "SPY.US"
BENCH_SEMI = "SMH.US"

# ── corporate actions ───────────────────────────────────────────────────────
# {symbol: [(effective_date, ratio)]} — a fill BEFORE effective_date has its price
# divided by ratio and its quantity multiplied by it, so both are comparable to
# post-split quotes and to the current share count.
# Add new splits here; ingest recomputes split_adj_price on every run (resplit()).
# ratio < 1 = reverse split. `split-audit` 對照 yfinance 的分割紀錄抓漏（runner 每週一跑）。
# 2026-12-27：原本只有 NVDA／ANET／CRWD，且已存的列沒有重算——68 筆 2023–2025 成交的 split_adj_price 口徑錯。
SPLITS = {
    "NVDA": [("2024-06-10", 10.0)],
    "ANET": [("2024-12-04", 4.0)],
    "CRWD": [("2026-07-02", 4.0)],
    "SMCI": [("2024-10-01", 10.0)],
    "NOW": [("2025-12-18", 5.0)],
    "XLE": [("2025-12-05", 2.0)],
    "TQQQ": [("2025-11-20", 2.0)],
    "USD": [("2024-11-07", 2.0), ("2025-11-20", 2.0)],
    "TMF": [("2023-12-04", 0.1)],
    "CAN": [("2026-12-04", 0.04)],
}

EODHD_BASE = "https://eodhd.com/api"

ORIGIN_CHAIN = """\
origin — WHO DECIDED (the only axis that scores decision quality):
  1. fill matches a registry order whose id is referenced in plan.md → system/high
  2. fill matches a registry order NOT referenced in plan.md         → user/high
  3. no registry match while snapshots cover that date               → user/high
     (system orders are registered in plan.md before being placed, so a fill with
      no resting order behind it was entered live in the App)
  4. journal trade-table reason column keywords (+/-2 days)           → system|user/high
  5. fill price lands exactly on a plan.md ladder level               → system/low
  6. nothing matched                                                 → unknown

exec_via — HOW IT WAS ENTERED (never implies origin; 2026-06-18 was a
plan-directed cleanup executed by hand in the App):
  gtc-ladder  matched a resting limit order
  manual-app  multi-symbol burst, option contract, or average-price market fill
  unknown     no fingerprint
"""

# USER is tested BEFORE SYS, which is what makes the bare `\bplan\b` in SYS safe:
# negated mentions ("偏離 plan", "未列於 plan") are claimed by USER first. A bare
# `plan` is needed because journals write things like "plan 列移除不留 bench" —
# the 2026-06-18 cut rationale — which no `plan #N` / `plan.md` variant catches.
USER_REASON_PAT = re.compile(
    r"未列於\s*plan|未在\s*roster|偏離\s*plan|plan\s*外|不在\s*plan|"
    r"高於計畫目標區|高於階梯|屬追高|違反|手動|用戶|盤中低點|理由欄空白",
)
SYS_REASON_PAT = re.compile(
    r"\bplan\b|GTC|規則執行|harvest 訊號|梯級|階梯成交|飛輪|買梯|ladder|"
    r"停損規則|週三未動即砍|集中度|列移除",
    re.IGNORECASE,
)


# ── small helpers ───────────────────────────────────────────────────────────
def _today(asof=None):
    return date.fromisoformat(asof) if asof else date.today()


def fill_id(rec):
    """Stable id so re-ingesting the same window is idempotent."""
    raw = "|".join(str(rec.get(k, "")) for k in
                   ("date", "exec_time", "symbol", "side", "qty", "price"))
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def _fill_key(rec):
    """Identity of a fill without exec_time (see cmd_ingest)."""
    return (rec["date"], rec["symbol"], rec["side"], float(rec["qty"]), round(float(rec["price"]), 4))


def benchmark_for(symbol):
    return BENCH_SEMI if symbol.upper() in SEMI_AI else BENCH_DEFAULT


def split_adjust(symbol, trade_date, price):
    """Divide by every split effective AFTER the trade date."""
    for eff, ratio in SPLITS.get(symbol.upper(), []):
        if trade_date < eff:
            price = price / ratio
    return round(price, 6)


def resplit(fills):
    """把每一列的 split_adj_price 依現行 SPLITS 從原始 price 重算。回傳改動的列數。"""
    n = 0
    for f in fills:
        new = split_adjust(f.get("underlying") if f.get("is_option") else f["symbol"], f["date"], f["price"])
        if abs((f.get("split_adj_price") or 0.0) - new) > 1e-9:
            f["split_adj_price"] = new
            n += 1
    return n


def split_adjust_qty(symbol, trade_date, qty):
    """Multiply by every split effective AFTER the trade date.

    Needed to reconcile historical fills against today's share count: 3 pre-split
    NVDA shares are 30 shares now.
    """
    for eff, ratio in SPLITS.get(symbol.upper(), []):
        if trade_date < eff:
            qty = qty * ratio
    return qty


# ── Firstrade bridge ────────────────────────────────────────────────────────
def _ft_call(snippet):
    """Run a snippet inside the firstrade-server venv and parse its stdout JSON.

    The firstrade MCP server is stdio, so there is no HTTP bypass like
    tools/fmp_query.py. Shelling into its venv gives a fresh session every run and
    is immune to a stale MCP session in the calling Claude Code client.
    """
    code = (
        "import json, importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('ftsrv', '{FT_SERVER_DIR}/server.py')\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "_, data = m._get_data()\n"
        "acct = data.account_numbers[0]\n"
        f"{snippet}\n"
    )
    proc = subprocess.run(
        ["uv", "run", "python", "-c", code],
        cwd=str(FT_SERVER_DIR), capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"firstrade bridge failed: {proc.stderr.strip()[-500:]}")
    out = proc.stdout.strip()
    start = out.find("{")
    if start < 0:
        raise RuntimeError(f"firstrade bridge returned no JSON: {out[-300:]}")
    return json.loads(out[start:])


def fetch_history(date_range="ly", custom=None):
    if custom:
        snippet = (
            f"print(json.dumps(data.get_account_history(acct, date_range='cust', "
            f"custom_range=['{custom[0]}','{custom[1]}'])))"
        )
    else:
        snippet = (
            f"print(json.dumps(data.get_account_history(acct, date_range='{date_range}')))"
        )
    return _ft_call(snippet)


def fetch_orders():
    return _ft_call("print(json.dumps(data.get_orders(acct, per_page=0)))")


def fetch_positions():
    """{'equities': {SYM: {qty, unit_cost, last}}, 'cash': float, 'equity_value': float}"""
    payload = _ft_call("print(json.dumps(data.get_positions(acct)))")
    bal = _ft_call("print(json.dumps(data.get_account_balances(acct)))")
    eq, opts, opt_value = {}, defaultdict(list), 0.0
    for item in payload.get("items", []):
        sym = (item.get("symbol") or "").strip().upper()
        if not sym:
            continue
        if item.get("sec_type") == 2:
            opt_value += float(item.get("market_value") or 0)
            root = re.match(r"^([A-Z]+)\d{6}[CP]\d+$", sym)
            opts[(root.group(1) if root else sym)].append({
                "contract": sym,
                "qty": float(item.get("quantity") or 0),
                "market_value": float(item.get("market_value") or 0),
                "unrealized": float(item.get("gainloss") or 0),
                "unrealized_pct": float(item.get("gainloss_percent") or 0),
            })
            continue
        eq[sym] = {"qty": float(item.get("quantity") or 0),
                   "unit_cost": float(item.get("unit_cost") or 0),
                   "last": float(item.get("last") or 0),
                   "prev_close": float(item.get("close") or 0),
                   "market_value": float(item.get("market_value") or 0)}
    res = bal.get("result") or bal
    return {"equities": eq,
            "options_by_underlying": dict(opts),
            "cash": float(res.get("cash_balance") or 0),
            "equity_value": sum(v["market_value"] for v in eq.values()),
            "option_value": opt_value,
            "total_account_value": float(res.get("total_account_value") or 0)}


# ── parsing broker payloads ─────────────────────────────────────────────────
_EXEC_RE = re.compile(r"EXEC TIME:\s*([\d\-]{10}[ T][\d:]{8})")


def parse_history(payload):
    """Broker history JSON → list of fill records (BOUGHT/SOLD only)."""
    fills = []
    for item in payload.get("items", []):
        side = item.get("trans_str")
        if side not in ("BOUGHT", "SOLD"):
            continue
        price = float(item.get("trade_price") or 0)
        if price <= 0:                      # split share distributions etc.
            continue
        desc_arr = item.get("descriptionArray") or []
        joined = " ".join(desc_arr)
        exec_time = ""
        for seg in desc_arr:
            hit = _EXEC_RE.search(seg or "")
            if hit:
                exec_time = hit.group(1).replace("T", " ")
        head = (desc_arr[0] if desc_arr else "").strip()
        is_option = bool(re.match(r"(PUT|CALL)\s", head))
        symbol = (item.get("symbol") or "").strip().upper()
        qty = abs(float(item.get("quantity") or 0))
        rec = {
            "date": item.get("report_date"),
            "exec_time": exec_time,
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "price": price,
            "notional": round(price * qty * (100 if is_option else 1), 2),
            "amount": float(item.get("amount") or 0),
            "is_option": is_option,
            "avg_price_trade": "AVERAGE PRICE TRADE" in joined,
            "underlying": head.split()[1].upper() if is_option and len(head.split()) > 1 else symbol,
        }
        rec["split_adj_price"] = split_adjust(
            rec["underlying"] if is_option else symbol, rec["date"], price
        )
        rec["id"] = fill_id(rec)
        fills.append(rec)
    return fills


def parse_orders(payload, seen_on):
    """Broker order_status JSON → {order_id: registry entry}."""
    out = {}
    for it in payload.get("items", []):
        oid = it.get("id")
        if not oid:
            continue
        out[oid] = {
            "order_id": oid,
            "symbol": (it.get("symbol") or "").strip().upper(),
            "transaction": it.get("transaction"),
            "shares": float(it.get("shares") or 0),
            "filled": float(it.get("filled") or 0),
            "limit_price": float(it.get("limit_price") or 0),
            "avg_exe_price": float(it.get("avg_exe_price") or 0),
            "price_type": it.get("price_type"),
            "duration_type": it.get("duration_type"),
            "state": it.get("state"),
            "sec_type": it.get("sec_type"),
            "placed": (it.get("updated") or "")[:10],
            "first_seen": seen_on,
            "last_seen": seen_on,
        }
    return out


# ── plan.md / journal evidence ──────────────────────────────────────────────
_REF_RE = re.compile(r"G\d{5}-(\d{4})|`(\d{4})`")


def plan_order_refs(root=ROOT):
    """Order numbers plan.md (and journals) record as system-placed."""
    refs = set()
    texts = [root / "plan.md"]
    texts += sorted((root / "journal").glob("*.md"))
    for path in texts:
        if not path.exists():
            continue
        for m in _REF_RE.finditer(path.read_text(encoding="utf-8")):
            refs.add(m.group(1) or m.group(2))
    # 2026-09-14：規則單（R23/R24/R25/T6.5）由 guard/briefing 直接掛，不一定寫進 plan.md，
    # 改由 `register-order --id --rule` 在 order-registry 標 rule_ref；這裡一併視為 system。
    try:
        reg = load_registry()
        for oid, e in (reg.get("orders") or {}).items():
            if e.get("rule_ref"):
                refs.add(oid.split("-")[-1])
    except Exception:  # noqa: BLE001 — registry optional
        pass
    return refs


def _line_subject(line):
    """The ticker a plan.md line is *about*.

    plan.md rows name other tickers in passing ("補 MRVL/BE 空出名額"), so taking
    every uppercase token makes the line ambiguous and it gets dropped. The subject
    is the first cell of a table row, or the first bolded ticker of a bullet.
    """
    if line.startswith("|"):
        head = line.strip("|").split("|")[0]
        hit = re.search(r"([A-Z]{2,5})", head)
        return hit.group(1) if hit else None
    hit = re.search(r"\*\*~?~?([A-Z]{2,5})", line)
    return hit.group(1) if hit else None


def plan_ladder_levels(root=ROOT, symbols=None):
    """{SYMBOL: {price, ...}} limit levels named on GTC/ladder lines in plan.md."""
    levels = defaultdict(set)
    path = root / "plan.md"
    if not path.exists():
        return levels
    for line in path.read_text(encoding="utf-8").split("\n"):
        if not re.search(r"GTC|掛單|買梯|階梯|限價", line):
            continue
        sym = _line_subject(line)
        if not sym or (symbols is not None and sym not in symbols):
            continue
        for p in re.findall(r"\$([\d,]+(?:\.\d+)?)", line):
            val = float(p.replace(",", ""))
            if val > 5:              # below this it is a percentage or cash figure
                levels[sym].add(round(val, 2))
    return levels


_TRADE_VERB = re.compile(
    r"加碼|減碼|清倉|新建倉|停利|平倉|買入|賣出|買進|Roll|harvest|已砍|認列出場|出清|回補|砍因"
)
_QTY_IN_TEXT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:股|口|株)")
# "砍因：..." is a post-hoc explanation — you only justify a cut after making it —
# so it counts as execution evidence even without a share count. This is what
# carries the 2026-06-18 BE/MRVL/VRT rationale ("plan 列移除不留 bench").
_EXPLAINER = re.compile(r"砍因|出場理由|減碼理由")
# A bullet must show evidence the trade actually happened, otherwise forward-looking
# lines ("明日待辦：GTC 買梯續掛") would be read as executed system decisions.
_EXECUTED = re.compile(r"\d+\s*(?:股|口|株)|@\s*~?\$?[\d,]+|已(?:成交|砍|平|清|執行|建|減)|✅")


def journal_reasons(root=ROOT, symbols=None):
    """[(journal_date, [SYMBOL], verdict, snippet)] from journal trade records.

    Scans both the trade tables (rows starting with `|`) and bullet lines — the
    2026-06-18 cleanup, the single largest alpha event, is recorded only as bullets
    ("砍因：BE β3.74 太投機（plan 列移除不留 bench）...").

    `symbols` restricts symbol extraction to tickers we hold fills for; without it
    tokens like GTC / EV / PE / AI get mistaken for tickers and tag unrelated fills.
    """
    out = []
    for path in sorted((root / "journal").glob("*.md")):
        jdate = path.stem
        for raw in path.read_text(encoding="utf-8").split("\n"):
            line = raw.strip()
            is_row = line.startswith("|")
            is_bullet = line.startswith(("-", "*", "> -")) or bool(re.match(r"^\d+\.", line))
            if not (is_row or is_bullet):
                continue
            if not _TRADE_VERB.search(line):
                continue
            if is_bullet and not (_EXECUTED.search(line) or _EXPLAINER.search(line)):
                continue
            syms = re.findall(r"\b([A-Z]{2,5})\b", line)
            if symbols is not None:
                syms = [s for s in syms if s in symbols]
            if not syms:
                continue
            if USER_REASON_PAT.search(line):
                verdict = "user"
            elif SYS_REASON_PAT.search(line):
                verdict = "system"
            else:
                continue
            out.append((jdate, syms, verdict, line[:200]))
    return out


# ── origin attribution ──────────────────────────────────────────────────────
def _match_registry(rec, registry):
    """Find a resting order that plausibly produced this fill."""
    want = "B" if rec["side"] == "BOUGHT" else "S"
    best, best_key = None, None
    for oid, entry in registry.items():
        # register-order can create a stub before the broker snapshot fills in
        # symbol/shares (cancelled-same-day rule orders, 2026-09-16) — skip those.
        # Newer snapshots keep the id only as the dict key, so carry it in.
        if entry.get("symbol") != (rec["underlying"] if rec["is_option"] else rec["symbol"]):
            continue
        if "order_id" not in entry:
            entry = dict(entry, order_id=oid)
        if (entry.get("transaction") or "")[:1] != want:
            continue
        # 2026-12-21（AMD 案）：市價單 limit 是 0，原本只剩標的與股數在比，12/21 的 3 股被配到 9/15 一張 6 股舊市價單、判成系統單；
        # 2023 年的成交也會配到 2026 年才掛的單。加日期窗（registry 的 placed 其實是券商的「最後更新日」，first_seen 可能比成交晚一兩天，所以留 7 天）：
        #   成交日不能早於這張單首見前 7 天、不能晚於最後一次看到它之後 14 天；有記到成交日（filled_on）的只認那天往前 7 天內。
        # 沒有限價（市價單）就用成交均價比；同樣合格時，成交日相同、股數相同的優先。
        rd = date.fromisoformat(rec["date"])
        done = "FULL-FILLED" in (entry.get("state") or "")
        try:
            first, last, fo = entry.get("first_seen") or entry.get("placed"), entry.get("last_seen"), entry.get("filled_on")
            if first and rd < date.fromisoformat(first) - timedelta(days=7):
                continue
            if last and rd > date.fromisoformat(last) + timedelta(days=14):
                continue
            if fo and not (date.fromisoformat(fo) - timedelta(days=7) <= rd <= date.fromisoformat(fo)):
                continue
        except ValueError:
            pass
        ref = entry.get("limit_price") or (entry.get("avg_exe_price") if done else 0) or 0
        if ref and abs(rec["price"] - ref) / ref > 0.02:
            continue
        if entry.get("shares") and abs(rec["qty"] - entry["shares"]) > max(1.0, entry["shares"] * 0.5):
            continue
        key = (0 if entry.get("filled_on") == rec["date"] else 1, 0 if entry.get("shares") == rec["qty"] else 1,
               abs(rec["price"] - ref) if ref else float("inf"))
        if best is None or key < best_key:
            best, best_key = entry, key
    return best


def _burst_ids(fills, window_sec=360, min_symbols=3):
    """Fills belonging to a multi-symbol burst (manual App session fingerprint).

    Day-bucketed: a burst is by definition intraday, so comparing across days is
    both wrong and O(n^2) over the whole ledger.
    """
    by_day = defaultdict(list)
    for f in fills:
        if not f.get("exec_time"):
            continue
        try:
            f_ts = datetime.fromisoformat(f["exec_time"])
        except ValueError:
            continue
        by_day[f["date"]].append((f_ts, f))
    out = set()
    for same_day in by_day.values():
        same_day.sort(key=lambda pair: pair[0])
        for i, (t0, _) in enumerate(same_day):
            window = [rec for ts, rec in same_day if abs((ts - t0).total_seconds()) <= window_sec]
            if len({w["symbol"] for w in window}) >= min_symbols:
                out.update(w["id"] for w in window)
    return out


def attribute(fills, registry, *, refs=None, levels=None, reasons=None,
              snapshot_dates=None, respect_manual=True, journal_slack_days=2):
    """Run ORIGIN_CHAIN over fills, mutating origin/exec_via fields in place.

    origin and exec_via are deliberately independent. 2026-06-18 is the case that
    forces this: nine symbols were sold by hand in the App inside an hour, but the
    journal records the cut list as coming from plan v2 — system decision, manual
    execution. Inferring origin from execution fingerprints would have scored that
    session, the largest single alpha event in the book, as a discretionary trade.
    """
    symbols = {f["underlying"] if f["is_option"] else f["symbol"] for f in fills}
    refs = refs if refs is not None else plan_order_refs()
    levels = levels if levels is not None else plan_ladder_levels(symbols=symbols)
    reasons = reasons if reasons is not None else journal_reasons(symbols=symbols)
    snapshot_dates = snapshot_dates or set()
    bursts = _burst_ids(fills)

    reason_idx = defaultdict(list)
    for jdate, syms, verdict, snippet in reasons:
        for s in syms:
            reason_idx[s].append((jdate, verdict, snippet))

    for rec in fills:
        sym = rec["underlying"] if rec["is_option"] else rec["symbol"]
        hit = _match_registry(rec, registry)

        # ── exec_via: how the order reached the market ──────────────────────
        if hit:
            rec["exec_via"] = "gtc-ladder"
            rec["order_id"] = hit["order_id"]
        elif rec["is_option"] or rec["id"] in bursts or rec.get("avg_price_trade"):
            rec["exec_via"] = "manual-app"
        else:
            rec["exec_via"] = "unknown"

        if respect_manual and rec.get("origin_source") == "manual":
            continue

        # ── origin: who made the decision ──────────────────────────────────
        origin = conf = evidence = source = None
        if hit:
            num = hit["order_id"].split("-")[-1]
            if num in refs:
                origin, conf, source = "system", "high", "order_id"
                evidence = f"order {hit['order_id']} @${hit['limit_price']} recorded in plan.md"
            else:
                origin, conf, source = "user", "high", "order_id"
                evidence = f"order {hit['order_id']} @${hit['limit_price']} absent from plan.md"
        elif rec["date"] in snapshot_dates:
            origin, conf, source = "user", "high", "no_resting_order"
            evidence = "order snapshot covers this date yet no resting order matched"

        if origin is None:
            # Same-date evidence wins. Without that preference a symbol traded twice
            # in a week cross-contaminates: MU's 2026-06-18 fill matched the 06-16
            # journal row for a different, larger MU sale.
            cands = []
            for jdate, verdict, snippet in reason_idx.get(sym, []):
                delta = abs((date.fromisoformat(jdate) - date.fromisoformat(rec["date"])).days)
                if delta > journal_slack_days:
                    continue
                qtys = [float(q) for q in _QTY_IN_TEXT.findall(snippet)]
                qty_ok = (not qtys) or any(
                    abs(q - rec["qty"]) <= max(1.0, rec["qty"] * 0.25) for q in qtys
                )
                cands.append((delta, 0 if qty_ok else 1, verdict, jdate, snippet))
            cands.sort(key=lambda c: (c[1], c[0]))
            if cands and not (cands[0][0] > 0 and cands[0][1] == 1):
                _, _, verdict, jdate, snippet = cands[0]
                origin, conf, source = verdict, "high", "journal"
                conf = "high" if cands[0][0] == 0 else "low"
                evidence = f"journal {jdate}{'' if cands[0][0] == 0 else f' (±{cands[0][0]}d)'}: {snippet}"

        if origin is None and not rec["is_option"]:
            for lvl in levels.get(sym, ()):
                if abs(rec["price"] - lvl) < max(0.02, lvl * 0.001):
                    origin, conf, source = "system", "low", "ladder_price"
                    evidence = f"fill price matches plan.md ladder level ${lvl}"
                    break

        rec["origin"] = origin or "unknown"
        rec["origin_confidence"] = conf or "low"
        rec["origin_evidence"] = evidence or "no plan.md ref, journal reason, or ladder match"
        rec["origin_source"] = source or "none"
    return fills


# ── EOD prices ──────────────────────────────────────────────────────────────
def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").split("\n"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.split("#")[0].strip().strip("'\""))


def _price_cache():
    if PRICE_CACHE.exists():
        try:
            return json.loads(PRICE_CACHE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def _save_price_cache(cache):
    PRICE_CACHE.parent.mkdir(parents=True, exist_ok=True)
    PRICE_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")


def eod_series(eodhd_symbol, start, end, cache=None, token=None):
    """{'YYYY-MM-DD': close} for one EODHD symbol, memoised on disk."""
    import requests

    cache = cache if cache is not None else _price_cache()
    key = f"{eodhd_symbol}|{start}|{end}"
    if key in cache:
        return cache[key]
    token = token or os.environ.get("EODHD_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("EODHD_API_TOKEN not set — cannot score alpha")
    try:
        resp = requests.get(
            f"{EODHD_BASE}/eod/{eodhd_symbol}",
            params={"api_token": token, "from": start, "to": end, "fmt": "json", "period": "d"},
            timeout=30,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:   # 例外訊息含完整網址：把金鑰遮掉再往上丟（型別不變）
        exc.args = (re.sub(r"(api_token=)[^&\s'\")]+", r"\1***", str(exc)),)
        raise
    series = {row["date"]: float(row["adjusted_close"] or row["close"])
              for row in resp.json() if row.get("date")}
    cache[key] = series
    _save_price_cache(cache)
    return series


def _asof_close(series, day):
    """Last close at or before `day` (handles weekends/holidays)."""
    keys = sorted(k for k in series if k <= day)
    return series[keys[-1]] if keys else None


def _daily_returns(series):
    """{date: pct_change} from a {date: close} series."""
    days = sorted(series)
    out = {}
    for prev, cur in zip(days, days[1:]):
        if series[prev]:
            out[cur] = series[cur] / series[prev] - 1
    return out


# ── beta ────────────────────────────────────────────────────────────────────
BETA_WINDOW_DAYS = 252        # ~1 trading year
BETA_MIN_OBS = 40             # below this the estimate is noise → fall back to 1.0
BETA_CAP = 5.0                # guard against a single bad print blowing up the fit


def regression_beta(stock_series, bench_series, *, end=None, window=BETA_WINDOW_DAYS):
    """Beta of a stock against THE BENCHMARK IT IS SCORED AGAINST.

    This is the whole point: broker-supplied betas are measured against a broad
    index. Applying a SPY-beta to an SMH-relative return over-adjusts semis badly —
    SMH itself carries roughly 1.5-1.8x SPY beta, so a semi's beta versus SMH is far
    below its beta versus SPY. Scoring with the wrong beta was what made the 2026-06-18
    de-risking look like +$7.6k of stock-selection alpha when much of it was simply
    removing beta before a drawdown.

    Returns (beta, n_obs). Falls back to (1.0, n) when there is too little overlap,
    which degrades to the naive benchmark-difference alpha rather than to nonsense.
    """
    sr, br = _daily_returns(stock_series), _daily_returns(bench_series)
    days = sorted(set(sr) & set(br))
    if end:
        days = [d for d in days if d <= end]
    days = days[-window:]
    n = len(days)
    if n < BETA_MIN_OBS:
        return 1.0, n
    xs = [br[d] for d in days]
    ys = [sr[d] for d in days]
    mx = sum(xs) / n
    my = sum(ys) / n
    var = sum((x - mx) ** 2 for x in xs)
    if var <= 0:
        return 1.0, n
    beta = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var
    return max(-BETA_CAP, min(BETA_CAP, beta)), n


# ── alpha scoring ───────────────────────────────────────────────────────────
def _load_series(symbols, start, today, cache=None):
    """{symbol: {date: close}} with benchmarks always included."""
    cache = cache if cache is not None else _price_cache()
    series = {}
    for sym in sorted(set(symbols) | {BENCH_DEFAULT[:-3], BENCH_SEMI[:-3]}):
        try:
            series[sym] = eod_series(f"{sym}.US", start, today, cache=cache)
        except Exception as exc:                              # noqa: BLE001
            series[sym] = {}
            print(f"⚠️  {sym}: {exc}", file=sys.stderr)
    return series


def score(fills, *, since=None, asof=None, skip_options=True, beta_start=None):
    """Attach benchmark-adjusted alpha to each scorable fill.

    Two numbers per fill, and the beta-adjusted one is the answer:
      alpha       = stock_ret - bench_ret            (naive, beta=1 assumed)
      alpha_beta  = stock_ret - beta * bench_ret     (isolates selection skill)

    Both are negated for sells: a good sell is one where the thing you sold
    underperformed. The naive figure is retained only so the size of the beta
    contamination stays visible — selling a beta-3.7 name into a decline earns a
    large naive alpha while adding no selection skill at all.
    """
    load_env()
    today = _today(asof).isoformat()
    rows = [f for f in fills
            if (not since or f["date"] >= since)
            and not (skip_options and f["is_option"])]
    if not rows:
        return []
    # Beta needs a long history even when scoring a short window.
    hist_start = beta_start or min(f["date"] for f in rows)
    hist_start = min(hist_start, (_today(asof) - timedelta(days=520)).isoformat())
    need = {(f["underlying"] if f["is_option"] else f["symbol"]) for f in rows}
    series = _load_series(need, hist_start, today)

    betas = {}
    for f in rows:
        sym = f["underlying"] if f["is_option"] else f["symbol"]
        bench = benchmark_for(sym)[:-3]
        if (sym, bench) not in betas:
            betas[(sym, bench)] = regression_beta(
                series.get(sym, {}), series.get(bench, {}), end=today)

    scored = []
    for f in rows:
        sym = f["underlying"] if f["is_option"] else f["symbol"]
        bench = benchmark_for(sym)[:-3]
        now = _asof_close(series.get(sym, {}), today)
        b_now = _asof_close(series.get(bench, {}), today)
        b_then = _asof_close(series.get(bench, {}), f["date"])
        if not (now and b_now and b_then):
            f["alpha"] = f["alpha_beta"] = None
            continue
        beta, n_obs = betas[(sym, bench)]
        stock_ret = now / f["split_adj_price"] - 1
        bench_ret = b_now / b_then - 1
        naive = stock_ret - bench_ret
        adj = stock_ret - beta * bench_ret
        flip = 1 if f["side"] == "BOUGHT" else -1
        f["alpha"] = round(flip * naive, 6)
        f["alpha_beta"] = round(flip * adj, 6)
        f["beta"] = round(beta, 3)
        f["beta_obs"] = n_obs
        f["benchmark"] = bench
        f["price_now"] = now
        scored.append(f)
    return scored


def aggregate(scored, key_fn, field="alpha_beta"):
    """Weight alpha by dollars at risk. `field` selects beta-adjusted vs naive."""
    buckets = defaultdict(list)
    for f in scored:
        buckets[key_fn(f)].append(f)
    out = {}
    for k, group in sorted(buckets.items(), key=lambda kv: str(kv[0])):
        notional = sum(g["notional"] for g in group)
        if notional <= 0:
            continue
        dollars = sum(g[field] * g["notional"] for g in group)
        naive_dollars = sum(g["alpha"] * g["notional"] for g in group)
        out[str(k)] = {
            "n": len(group),
            "alpha_weighted_pct": round(dollars / notional * 100, 2),
            "win_rate_pct": round(100 * sum(1 for g in group if g[field] > 0) / len(group), 1),
            "alpha_dollars": round(dollars, 2),
            "naive_alpha_dollars": round(naive_dollars, 2),
            "beta_contamination_dollars": round(naive_dollars - dollars, 2),
            "avg_beta": round(sum(g.get("beta", 1.0) * g["notional"] for g in group) / notional, 2),
            "notional": round(notional, 2),
        }
    return out


# ── holding alpha ───────────────────────────────────────────────────────────
def holding_alpha(positions, fills, *, window_days=90, asof=None):
    """Is holding each position still adding value, and was the original entry good?

    Two views per position, because they answer different questions:
      trailing  — last `window_days` versus the benchmark. Decision-relevant: should
                  this still be held? Available for every position.
      inception — average cost basis to today. Historical: was the entry good?
                  Only where the ledger's fills reconcile to the current share count;
                  lots opened before the account history began cannot be dated.

    Without this, a fill-level alpha metric silently rewards churn and scores a
    position held correctly for a year as contributing nothing. The book's two
    winners (MU +66%, CRWD +58%) were earned by holding, and no transaction metric
    can see that.
    """
    load_env()
    today = _today(asof)
    today_s = today.isoformat()
    then_s = (today - timedelta(days=window_days)).isoformat()
    eq = positions["equities"]
    hist_start = min(then_s, (today - timedelta(days=520)).isoformat())
    series = _load_series(eq.keys(), hist_start, today_s)

    # Entry date must be COST-WEIGHTED, not the earliest buy. Firstrade's unit_cost
    # blends every lot, so pairing it with the first purchase date charges the
    # position with benchmark movement it was never exposed to — that mispricing is
    # what produced impossible readings like MU -77% and LRCX -127%.
    net, wsum, csum = defaultdict(float), defaultdict(float), defaultdict(float)
    for f in sorted(fills, key=lambda r: r["date"]):
        if f["is_option"]:
            continue
        s = f["symbol"]
        q = split_adjust_qty(s, f["date"], f["qty"])
        net[s] += q if f["side"] == "BOUGHT" else -q
        if f["side"] == "BOUGHT":
            cost = q * f["split_adj_price"]
            wsum[s] += date.fromisoformat(f["date"]).toordinal() * cost
            csum[s] += cost
    entry_date = {s: date.fromordinal(round(wsum[s] / csum[s])).isoformat()
                  for s in csum if csum[s] > 0}

    rows = []
    for sym, pos in sorted(eq.items()):
        bench = benchmark_for(sym)[:-3]
        ss, bs = series.get(sym, {}), series.get(bench, {})
        beta, n_obs = regression_beta(ss, bs, end=today_s)
        p_now, b_now = _asof_close(ss, today_s), _asof_close(bs, today_s)
        row = {"symbol": sym, "qty": pos["qty"], "benchmark": bench,
               "beta": round(beta, 3), "beta_obs": n_obs,
               "market_value": round(pos["market_value"], 2),
               "weight_pct": round(100 * pos["market_value"] / positions["equity_value"], 2)
               if positions["equity_value"] else None}

        p_then, b_then = _asof_close(ss, then_s), _asof_close(bs, then_s)
        if p_now and p_then and b_now and b_then:
            sr, br = p_now / p_then - 1, b_now / b_then - 1
            row["trailing"] = {
                "days": window_days,
                "return_pct": round(sr * 100, 1),
                "bench_return_pct": round(br * 100, 1),
                "alpha_beta_pct": round((sr - beta * br) * 100, 1),
                "alpha_dollars": round((sr - beta * br) * pos["market_value"], 2),
            }

        reconciles = abs(net.get(sym, 0) - pos["qty"]) < max(1.0, pos["qty"] * 0.05)
        if reconciles and sym in entry_date and pos["unit_cost"] > 0:
            inc = entry_date[sym]
            b_inc = _asof_close(bs, inc)
            if p_now and b_inc and b_inc > 0:
                sr = p_now / pos["unit_cost"] - 1
                br = b_now / b_inc - 1
                # Log space for the beta leg: beta scales periodic returns, so
                # beta x a large cumulative return is not an expected return and
                # blows up over long holds.
                la = math.log1p(sr) - beta * math.log1p(br)
                row["inception"] = {
                    "cost_weighted_entry": inc,
                    "days_held": (today - date.fromisoformat(inc)).days,
                    "unit_cost": pos["unit_cost"],
                    "return_pct": round(sr * 100, 1),
                    "bench_return_pct": round(br * 100, 1),
                    "excess_return_pct": round((sr - br) * 100, 1),
                    "alpha_beta_pct": round((math.exp(la) - 1) * 100, 1),
                    "alpha_dollars": round((math.exp(la) - 1) * pos["market_value"], 2),
                }
        else:
            row["inception_unavailable"] = (
                "lots predate the account history" if not reconciles else "no cost basis")
        rows.append(row)
    return rows


# ── beta capture ────────────────────────────────────────────────────────────
def reconstruct_holdings(positions, fills, *, start, asof=None):
    """{date: {symbol: qty}} walked backward from today's share count.

    Flows are removed by construction, so returns computed from this are clean.
    Positions whose earliest lots predate the account history are still correct here:
    those lots never moved inside the window, so subtracting the window's fills is
    all that is required.
    """
    today = _today(asof)
    qty = {s: v["qty"] for s, v in positions["equities"].items()}
    by_day = defaultdict(list)
    for f in fills:
        if not f["is_option"] and start <= f["date"] <= today.isoformat():
            by_day[f["date"]].append(f)

    out, cur = {}, dict(qty)
    day = today
    while day.isoformat() >= start:
        d = day.isoformat()
        out[d] = dict(cur)
        for f in by_day.get(d, []):
            q = split_adjust_qty(f["symbol"], d, f["qty"])
            # undo the fill to get the prior day's holding
            cur[f["symbol"]] = cur.get(f["symbol"], 0.0) + (-q if f["side"] == "BOUGHT" else q)
        day -= timedelta(days=1)
    return out


def beta_capture(positions, fills, *, window_days=180, asof=None, bench=None):
    """Did the book capture its beta when the benchmark rose, and shed it when it fell?

    Alpha answers "is there skill". This answers the other half: "are we actually
    participating". They can disagree — the 2026-06-18 de-risking earned real alpha
    by cutting beta before a drawdown, but the identical decision in a rally shows up
    here as upside left on the table. Reporting only alpha would score beta timing as
    free.

    Returns up/down beta from separate regressions plus the intercept alpha. Measures
    the equity sleeve only; cash drag is reported alongside, not folded in.
    """
    load_env()
    today = _today(asof)
    today_s = today.isoformat()
    start = (today - timedelta(days=window_days)).isoformat()
    eq = positions["equities"]
    series = _load_series(eq.keys(), start, today_s)
    holdings = reconstruct_holdings(positions, fills, start=start, asof=asof)
    benches = [bench] if bench else [BENCH_DEFAULT[:-3], BENCH_SEMI[:-3]]

    # flow-free daily portfolio return: prior-day weights x today's stock returns
    rets = {s: _daily_returns(series.get(s, {})) for s in eq}
    days = sorted(d for d in holdings if d > start)
    port = {}
    for d in days:
        prev = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
        held = holdings.get(prev) or holdings.get(d) or {}
        vals, contrib = 0.0, 0.0
        for s, q in held.items():
            px = _asof_close(series.get(s, {}), prev)
            r = rets.get(s, {}).get(d)
            if not px or q <= 0 or r is None:
                continue
            vals += px * q
            contrib += px * q * r
        if vals > 0:
            port[d] = contrib / vals

    out = {"window_days": window_days, "trading_days": len(port),
           "equity_sleeve_only": True,
           "cash_pct_now": round(100 * positions["cash"] / positions["total_account_value"], 2)
           if positions["total_account_value"] else None}
    for b in benches:
        br = _daily_returns(series.get(b, {}))
        pairs = [(br[d], port[d]) for d in sorted(port) if d in br]
        if len(pairs) < BETA_MIN_OBS:
            out[b] = {"error": f"only {len(pairs)} overlapping days"}
            continue

        def _fit(sel):
            xs = [x for x, _ in sel]
            ys = [y for _, y in sel]
            n = len(xs)
            if n < 8:
                return None
            mx, my = sum(xs) / n, sum(ys) / n
            var = sum((x - mx) ** 2 for x in xs)
            if var <= 0:
                return None
            beta = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var
            alpha_bps = (my - beta * mx) * 10000
            return {"n_days": n, "beta": round(beta, 3),
                    "alpha_per_day_bps": round(alpha_bps, 2),
                    "alpha_cumulative_pct": round(alpha_bps / 10000 * n * 100, 1),
                    # mean daily moves, NOT a compounded return — the product over a
                    # sign-filtered subset is not an economically meaningful figure
                    "mean_bench_move_pct": round(mx * 100, 3),
                    "mean_port_move_pct": round(my * 100, 3)}

        up = _fit([p for p in pairs if p[0] > 0])
        dn = _fit([p for p in pairs if p[0] < 0])
        full = _fit(pairs)
        entry = {"full": full, "up_days": up, "down_days": dn}
        if up and dn and dn["beta"]:
            ratio = up["beta"] / dn["beta"]
            entry["capture_ratio_up_over_down"] = round(ratio, 2)
            entry["reading"] = (
                "capturing upside, shedding downside — the profile you want"
                if ratio > 1.05 else
                "symmetric" if ratio >= 0.95 else
                "absorbing more downside beta than it captures on the way up")
            # Harvesting into strength and laddering into weakness mechanically pushes
            # this below 1: exposure is cut as the benchmark rises and added as it
            # falls. Alpha alone cannot see that cost, which is why it is reported here.
            entry["structural_note"] = (
                "tiered profit-taking sells into strength while buy ladders add into "
                "weakness; both push up-beta down and down-beta up by construction"
                if ratio < 0.95 else None)
        out[b] = entry
    return out


def _prod(rets):
    v = 1.0
    for r in rets:
        v *= (1 + r)
    return v


# ── position flags: the deferral register ───────────────────────────────────
# Measured 2026-07-25: the single most expensive mechanism in the book is a position
# being flagged as deteriorating and then never actioned. TSLA LEAPS was marked a
# 降桶候選 on 07-01 and deferred through 07-08, 07-09 ("solved" by writing a PMCC
# instead of deciding), 07-13 ("on-track"), 07-24 (rolled) → -52.7% / -$6,399. ON was
# flagged 06-26 with an explicit 勿再向下加碼, then added to on 07-06 → -$2,301.
# Together -$8,700.
#
# The leak is that both flags lived only in briefing prose. Their thesis-ledger
# entries carry history: 0 — nothing counted the deferrals, so every briefing restated
# the same warning as if it were new. This register makes an owed decision a piece of
# data, counts deferrals, and prices what the delay has cost so far.
FORCED_AFTER_DEFERRALS = 3


def load_flags(path=DEFAULT_FLAGS):
    p = Path(path)
    if not p.exists():
        return {"flags": []}
    return json.loads(p.read_text(encoding="utf-8"))


def save_flags(data, path=DEFAULT_FLAGS):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def flag_id(ticker, slug):
    return f"{ticker.strip().upper()}:{re.sub(r'[^a-z0-9-]+', '-', slug.strip().lower()).strip('-')}"


def open_flag(data, *, ticker, slug, reason, deadline, price_at_flag=None, asof=None):
    fid = flag_id(ticker, slug)
    asof = asof or date.today().isoformat()
    for f in data["flags"]:
        if f["id"] == fid and f["status"] in ("open", "forced"):   # forced 也算未結，否則重新立旗會把延後次數歸零
            return {"action": "already_open", "id": fid, "deferrals": f["deferrals"], "status": f["status"]}
    data["flags"].append({
        "id": fid, "ticker": ticker.strip().upper(), "slug": slug,
        "reason": reason, "opened": asof, "deadline": deadline,
        "price_at_flag": price_at_flag, "deferrals": 0,
        "status": "open", "history": [],
    })
    return {"action": "opened", "id": fid, "deadline": deadline}


def defer_flag(data, *, flag_id_, to, reason, asof=None):
    asof = asof or date.today().isoformat()
    f = next((x for x in data["flags"] if x["id"] == flag_id_ and x["status"] in ("open", "forced")), None)
    if f is None:
        return {"action": "not_found", "id": flag_id_}
    if f["status"] == "forced":
        return {"action": "refused_forced", "id": flag_id_, "deferrals": f["deferrals"],
                "rule": "延後次數已滿 → 減碼 1/3，或 resolve-flag --action withdrawn 附理由"}
    # 已有用戶裁決的旗標只剩「執行」一條路——defer 等於把裁決改回待決（2026-11-04 LITE：用戶回「不 defer」後
    # 隔日 briefing 不得再以「未確認」為由 defer）
    if f.get("ruling"):
        return {"action": "refused_ruled", "id": flag_id_, "ruling": f["ruling"],
                "rule": "用戶已裁決 → 執行後 resolve-flag；要改決定由用戶重新 rule-flag"}
    f["deferrals"] += 1
    old, f["deadline"] = f["deadline"], to
    f["history"].append({"date": asof, "event": "deferred",
                         "from": old, "to": to, "reason": reason})
    forced = f["deferrals"] >= FORCED_AFTER_DEFERRALS
    if forced:
        f["status"] = "forced"
    return {"action": "deferred", "id": flag_id_, "deferrals": f["deferrals"],
            "forced": forced,
            "requirement": (f"deferral #{f['deferrals']} — at {FORCED_AFTER_DEFERRALS} the "
                            "position must be trimmed by a third or the flag explicitly "
                            "withdrawn with a written reason") if forced else None}


def resolve_flag(data, *, flag_id_, action, note, realized_pnl=None, asof=None):
    asof = asof or date.today().isoformat()
    f = next((x for x in data["flags"] if x["id"] == flag_id_ and x["status"] in
              ("open", "forced")), None)
    if f is None:
        return {"action": "not_found", "id": flag_id_}
    f["status"] = "resolved"
    f["history"].append({"date": asof, "event": "resolved", "action": action,
                         "note": note, "realized_pnl": realized_pnl})
    return {"action": "resolved", "id": flag_id_, "deferrals": f["deferrals"],
            "resolution": action}


RULING_ACTIONS = ("exit", "trim", "hold")


def rule_flag(data, *, flag_id_, action, note, asof=None):
    """用戶裁決登錄：briefing 把判斷類待辦列「要照做請回一聲；沒回明天 defer 一次」，用戶回了之後
    那句話必須變成資料，否則隔天的 briefing（新 context）只看得到 deadline，照樣 defer。
    有裁決的旗標不得再 defer（defer_flag 拒絕）；`flags` 輸出帶 `ruling`，briefing 視同用戶已裁決的
    平倉/減碼（T6.5 機械清理、無金額上限）直接執行，成交後 resolve-flag。首例 LITE 2026-11-04。"""
    asof = asof or date.today().isoformat()
    if action not in RULING_ACTIONS:
        return {"action": "bad_action", "id": flag_id_, "allowed": list(RULING_ACTIONS)}
    f = next((x for x in data["flags"] if x["id"] == flag_id_ and x["status"] in
              ("open", "forced")), None)
    if f is None:
        return {"action": "not_found", "id": flag_id_}
    f["ruling"] = {"date": asof, "action": action, "note": note}
    f["history"].append({"date": asof, "event": "user_ruling", "action": action, "note": note})
    return {"action": "ruled", "id": flag_id_, "ruling": f["ruling"],
            "next": ("直接執行（用戶已裁決 = T6.5 機械清理，無金額上限），成交後 "
                     "resolve-flag --action exited|trimmed" if action != "hold" else
                     "hold = 明文留倉；到期仍須 resolve-flag --action withdrawn|held-with-reason")}


def flag_report(data, positions, fills=None, *, asof=None):
    """Open flags with days outstanding, deferral count, and what the delay has cost.

    Three cost views, because they answer different things:
      cost_since_flag        equity held through the flag, priced from the flag date
      option_unrealized      option-backed flags (TSLA LEAPS) — the position is a
                             contract, so the underlying's move understates it
      post_flag_fills        anything bought AFTER the flag was raised. ON was told
                             勿再向下加碼 on 06-26 and added 12 shares on 07-06; this
                             is where that shows up.
    """
    load_env()
    today = _today(asof)
    today_s = today.isoformat()
    live = [f for f in data["flags"] if f["status"] in ("open", "forced")]
    if not live:
        return []
    eq = positions["equities"]
    opts = positions.get("options_by_underlying") or {}
    syms = {f["ticker"] for f in live}
    series = _load_series(syms & set(eq) | (syms & set(opts)),
                          min(f["opened"] for f in live), today_s)
    by_ticker = defaultdict(list)
    for f in (fills or []):
        if not f["is_option"]:
            by_ticker[f["symbol"]].append(f)

    rows = []
    for f in live:
        tkr = f["ticker"]
        pos = eq.get(tkr)
        row = {k: f[k] for k in ("id", "ticker", "reason", "opened", "deadline",
                                 "deferrals", "status")}
        row["days_open"] = (today - date.fromisoformat(f["opened"])).days
        row["overdue_days"] = max(0, (today - date.fromisoformat(f["deadline"])).days)
        row["forced"] = f["deferrals"] >= FORCED_AFTER_DEFERRALS
        if f.get("ruling"):                    # 用戶已裁決 → 不得 defer，直接執行
            row["ruling"] = f["ruling"]
        p0 = f.get("price_at_flag") or _asof_close(series.get(tkr, {}), f["opened"])
        p1 = _asof_close(series.get(tkr, {}), today_s) or (pos or {}).get("last")
        if p0 and p1:
            row["underlying_at_flag"] = round(p0, 2)
            row["underlying_now"] = round(p1, 2)
            row["underlying_move_pct"] = round((p1 / p0 - 1) * 100, 1)
        if pos and p0 and p1:
            row["cost_since_flag"] = round((p1 - p0) * pos["qty"], 2)
        if tkr in opts:
            row["option_legs"] = opts[tkr]
            row["option_unrealized"] = round(sum(o["unrealized"] for o in opts[tkr]), 2)
        if not pos and tkr not in opts:
            row["note"] = "position no longer held — resolve this flag"

        after = [x for x in by_ticker.get(tkr, []) if x["date"] > f["opened"]]
        if after:
            adds = [x for x in after if x["side"] == "BOUGHT"]
            spent = sum(x["qty"] * x["split_adj_price"] for x in adds)
            worth = sum(x["qty"] * p1 for x in adds) if p1 else None
            row["post_flag_fills"] = {
                "buys": len(adds),
                "shares_added": round(sum(x["qty"] for x in adds), 2),
                "spent": round(spent, 2),
                "worth_now": round(worth, 2) if worth is not None else None,
                "pnl": round(worth - spent, 2) if worth is not None else None,
                "dates": sorted({x["date"] for x in adds}),
                "verdict": "added after the flag was raised" if adds else None,
            }
        rows.append(row)
    rows.sort(key=lambda r: (not r["forced"], -(r.get("overdue_days") or 0),
                             (r.get("option_unrealized") or 0) + (r.get("cost_since_flag") or 0)))
    return rows


# ── file IO ─────────────────────────────────────────────────────────────────
def load_fills(path=DEFAULT_LEDGER):
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").split("\n"):
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def save_fills(fills, path=DEFAULT_LEDGER):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".trade-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for rec in sorted(fills, key=lambda r: (r["date"], r.get("exec_time") or "", r["symbol"])):
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        os.replace(tmp, str(p))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def load_registry(path=DEFAULT_REGISTRY):
    p = Path(path)
    if not p.exists():
        return {"orders": {}, "snapshots": []}
    return json.loads(p.read_text(encoding="utf-8"))


def save_registry(reg, path=DEFAULT_REGISTRY):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")


# ── CLI ─────────────────────────────────────────────────────────────────────
EXIT_OK, EXIT_GENERIC = 0, 1


def _emit(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_snapshot_orders(args):
    reg = load_registry(args.registry)
    seen = _today(args.asof).isoformat()
    payload = fetch_orders()
    if not isinstance(payload.get("items"), list):
        raise SystemExit(f"委託簿抓取失敗，不更新登記簿：{str(payload)[:200]}")
    fresh = parse_orders(payload, seen)
    added, updated = 0, 0
    for oid, entry in fresh.items():
        if oid in reg["orders"]:
            # 券商回的是 ground truth：除了 last_seen/state/filled，也補齊/刷新 symbol、方向、股數、限價、sec_type
            # （10/13 AMAT 案：先 register-order 再快照 → 登記簿只有 rule_ref 的空殼，guard/auto_exec 的在掛買單合計少算 $2,445；
            #   XLE 案：用戶在 App 改限價，舊值 61.15 一直留著）。rule_ref / first_seen / placed 等登記欄位不動。
            cur = reg["orders"][oid]
            if entry["filled"] > float(cur.get("filled") or 0):
                cur["filled_on"] = seen          # 成交日（GTC 單掛出日可能早很多；R30 14 日冷卻用）
            cur.update({"last_seen": seen, "state": entry["state"], "filled": entry["filled"]})
            for k in ("symbol", "transaction", "shares", "limit_price", "avg_exe_price", "price_type",
                      "duration_type", "sec_type", "order_id", "placed"):
                if entry.get(k) is not None and (cur.get(k) is None or k in ("shares", "limit_price", "avg_exe_price", "duration_type")):
                    cur[k] = entry[k]
            updated += 1
        else:
            if entry["filled"] > 0:
                entry["filled_on"] = entry["placed"] or seen
            reg["orders"][oid] = entry
            added += 1
    # 2026-12-17：REQUESTED／PARTIAL／UPDATED 也要收掉，否則送出後沒再看到的單永遠算「在掛」。今天才登記的先不動（可能還沒進委託簿）
    gone = [o for o, e in reg["orders"].items()
            if o not in fresh and (eg.is_open(e) or e.get("state") == "ORDER-UPDATED")
            and (e.get("last_seen") or e.get("first_seen") or "") < seen]
    for oid in gone:
        reg["orders"][oid]["state"] = "GONE-FILLED-OR-CANCELLED"
    if seen not in reg["snapshots"]:
        reg["snapshots"].append(seen)
        reg["snapshots"].sort()
    if not args.asof:
        reg["snapshot_at"] = datetime.now(timezone.utc).isoformat()      # auto_exec 下單前驗：委託簿要是這一輪抓的
    save_registry(reg, args.registry)
    _emit({"snapshot_date": seen, "open_orders": len(fresh), "new": added,
           "refreshed": updated, "left_book": gone,
           "snapshot_days_recorded": len(reg["snapshots"])})


# ── 同日拆單殘影去重（2026-10-30）────────────────────────────────────────────
# 當日拉的歷史沒有 exec_time，券商把一張單的分筆各列一列（CLS 10/12 1+7、DDOG 10/19 8+2+1、
# VOO 10/23 13@698.80+8@698.785）；隔日再拉，同一張單變成一列有 exec_time 的彙總（8、11、
# 21@698.794）。cmd_ingest 的五欄 key 要求股數相等，分筆對不上彙總 → 兩組同時入帳，重放股數
# 比 live 多（DDOG 60 vs 49、CLS 42 vs 34），FIFO 已實現與 profit factor 跟著灌水。
# 規則（刻意收窄）：同一（日期, 代號, 方向, 是否選擇權）內**同時**有無 exec_time 與有 exec_time
# 的列，且某幾列無 exec_time 的股數合計 == 某一列有 exec_time 的股數、成交額加權均價在半分錢內
# → 同一組成交，只留有 exec_time 的那組；反向（當日拉到彙總、隔日拉到分筆）同理只留有時間的。
# 其餘混合組（GLD 10/23 分筆 1+4+5+7=17 vs 彙總 18：兩筆同價 1 股分筆在 fill_id 撞 id 只剩一列）
# 列入 uncertain 不動，要移除走 `dedup-partials --drop-ids … --reason …`。全是有 exec_time 的多列
# （ODFL 2/9 10+10 不同秒）或全無 exec_time 的多列一律不碰——那是真的兩筆。
_ORIGIN_SOURCE_RANK = {"manual": 5, "order_id": 4, "no_resting_order": 3, "journal": 2,
                       "ladder_price": 1, "none": 0}
_PARTIAL_PRICE_TOL = 0.0051       # 彙總列均價：券商多半四捨五入到分，VOO 10/23 給 8 位小數
_ORIGIN_KEYS = ("origin", "origin_confidence", "origin_evidence", "origin_source", "model", "effort")
_CARRY_IF_MISSING = ("order_id", "exec_via", "thesis_id", "bucket", "note")
EXIT_UNCERTAIN = 2


def _origin_rank(rec):
    return _ORIGIN_SOURCE_RANK.get(rec.get("origin_source") or "none", 0)


def _wavg_price(rows):
    q = sum(float(r["qty"]) for r in rows)
    return sum(float(r["qty"]) * float(r["price"]) for r in rows) / q if q else 0.0


def _subsets_matching(rows, target_qty, target_price):
    """股數合計 == target 且加權均價在容差內的子集合；先試整組，再試真子集（列數 >12 只試整組）。"""
    def ok(sub_):
        return (abs(sum(float(r["qty"]) for r in sub_) - target_qty) < 1e-6
                and abs(_wavg_price(sub_) - target_price) <= _PARTIAL_PRICE_TOL)
    if rows and ok(rows):
        return [tuple(rows)]
    if len(rows) > 12:
        return []
    n, hits = len(rows), []
    for mask in range(1, (1 << n) - 1):
        sub_ = [rows[i] for i in range(n) if mask >> i & 1]
        if ok(sub_):
            hits.append(tuple(sub_))
    return hits


def _held_before(fills, symbol, day):
    """帳本重放該代號在 day 之前的現股股數（分割調整）。帳本自 2023-07 起算，更早建的倉會低估。"""
    q = 0.0
    for f in fills:
        if f["symbol"] != symbol or f.get("is_option") or f["date"] >= day:
            continue
        n = float(f["qty"])
        for eff, ratio in SPLITS.get(symbol.upper(), []):
            if f["date"] < eff <= day:
                n *= ratio
        q += n if f["side"] == "BOUGHT" else -n
    return round(q, 4)


def _absorb(survivor, parts, how):
    """把被合併列的身分帶到存活列：origin 只在分筆更具體時覆蓋，缺的 order_id/exec_via 等補上，
    全部列進 merged_from 留痕（ingest 的 keep 名單含 merged_from，重拉不會洗掉）。"""
    best = max(parts, key=_origin_rank)
    if _origin_rank(best) > _origin_rank(survivor):
        old = survivor.get("origin_evidence")
        for k in _ORIGIN_KEYS:
            if k in best:
                survivor[k] = best[k]
        survivor["origin_evidence"] = (f"{best.get('origin_evidence')}（自分筆 {best['id']} 帶入"
                                       + (f"；彙總列原證據：{old}" if old else "") + "）")
    for k in _CARRY_IF_MISSING:
        if survivor.get(k) in (None, "", "unknown"):
            for p_ in parts:
                if p_.get(k) not in (None, "", "unknown"):
                    survivor[k] = p_[k]
                    break
    survivor.setdefault("merged_from", [])
    for p_ in parts:
        survivor["merged_from"].append({
            "id": p_["id"], "qty": p_["qty"], "price": p_["price"], "exec_time": p_.get("exec_time") or "",
            "origin_source": p_.get("origin_source"), "origin_evidence": p_.get("origin_evidence"), "how": how})


def _row_brief(r):
    return {"id": r["id"], "qty": r["qty"], "price": r["price"], "exec_time": r.get("exec_time") or ""}


def _group_summary(key, survivors, dropped, how):
    return {"date": key[0], "symbol": key[1], "side": key[2], "how": how,
            "kept": [_row_brief(s) for s in survivors], "dropped": [_row_brief(d) for d in dropped],
            "dropped_qty": sum(float(d["qty"]) for d in dropped)}


def dedup_partials(fills, drop_ids=None, reason=None):
    """純函式，不寫檔。回 (kept, merged_groups, uncertain_groups, manual_drops, errors)。"""
    drop_ids = list(drop_ids or [])
    groups = defaultdict(lambda: {"timed": [], "timeless": []})
    for f in fills:
        key = (f["date"], f["symbol"], f["side"], bool(f.get("is_option")))
        groups[key]["timed" if f.get("exec_time") else "timeless"].append(f)
    drop, merged, uncertain, manual, errors = {}, [], [], [], []
    for key, g in sorted(groups.items()):
        if not (g["timed"] and g["timeless"]):
            continue
        timed = sorted(g["timed"], key=lambda r: (r["exec_time"], -float(r["qty"])))
        free = sorted(g["timeless"], key=lambda r: -float(r["qty"]))
        # A) 無 exec_time 分筆合計 == 有 exec_time 彙總 → 留彙總。先算完所有配對再動手：
        #    任一彙總列有 >1 種分筆子集合能湊出來（2+3 與 5 都對 5）→ 整組歧義，一列都不動。
        plan_a = [(t, _subsets_matching(free, float(t["qty"]), float(t["price"]))) for t in timed]
        ambiguous = any(len(c) > 1 for _, c in plan_a)
        if not ambiguous:
            for t, cands in plan_a:
                if len(cands) != 1 or any(p_ not in free for p_ in cands[0]):
                    continue                          # 對不上，或分筆已被前一列吃掉
                parts = list(cands[0])
                _absorb(t, parts, "partials→consolidated")
                for p_ in parts:
                    drop[p_["id"]] = t["id"]
                    free.remove(p_)
                merged.append(_group_summary(key, [t], parts, "partials→consolidated"))
            # B) 無 exec_time 彙總 == 有 exec_time 分筆合計 → 留分筆；同樣要求唯一：
            #    其餘無 exec_time 的列若也能湊出同一目標，視為歧義不動。
            for l in list(free):
                cands = _subsets_matching(timed, float(l["qty"]), float(l["price"]))
                others = [r for r in free if r is not l]
                if len(cands) != 1 or _subsets_matching(others, float(l["qty"]), float(l["price"])):
                    continue
                parts = list(cands[0])
                for t in parts:
                    _absorb(t, [l], "consolidated→partials")
                drop[l["id"]] = ",".join(t["id"] for t in parts)
                free.remove(l)
                merged.append(_group_summary(key, parts, [l], "consolidated→partials"))
        if not free:
            continue
        # C) 剩下的混合組：列出來不動（含手動 --drop-ids 要用的證據）
        held = None if key[3] else _held_before(fills, key[1], key[0])
        free_qty = sum(float(r["qty"]) for r in free)
        timed_qty = sum(float(r["qty"]) for r in timed)
        entry = {"date": key[0], "symbol": key[1], "side": key[2],
                 "timeless": [_row_brief(r) for r in free], "timed": [_row_brief(r) for r in timed],
                 "timeless_qty": free_qty, "timed_qty": timed_qty, "held_before": held}
        if key[2] == "SOLD" and held is not None and held + 1e-6 < free_qty + timed_qty:
            entry["hint"] = (f"賣超：同日所有列合計 {free_qty + timed_qty:g} > 事前持股 {held:g}，"
                             f"無 exec_time 分筆（合計 {free_qty:g}）只能是當日拉取殘影 → "
                             f"--drop-ids {','.join(r['id'] for r in free)} --reason …")
        elif ambiguous:
            entry["hint"] = "歧義：同一彙總列可由多種分筆子集合湊出，整組不動；對照 journal 當日成交數後用 --drop-ids 處理"
        else:
            entry["hint"] = ("分筆合計 ≠ 彙總（同價同股數分筆會撞 fill_id 少一列），無法機械判定；"
                             "對照 journal 當日成交數後用 --drop-ids 處理")
        pending_manual = [d for d in drop_ids if d in {r["id"] for r in free}]
        for did in pending_manual:
            if not reason:
                errors.append("--drop-ids 需附 --reason")
                break
            row = next(r for r in free if r["id"] == did)
            survivor = min(timed, key=lambda t: abs(float(t["price"]) - float(row["price"])))
            _absorb(survivor, [row], f"manual: {reason}")
            drop[did] = survivor["id"]
            free.remove(row)
            manual.append({**_group_summary(key, [survivor], [row], "manual"), "reason": reason})
        if free:
            entry["timeless"] = [_row_brief(r) for r in free]
            uncertain.append(entry)
    for did in drop_ids:
        if did not in drop:
            errors.append(f"{did}: 不在任何混合組的無 exec_time 列中（已被合併、不存在、或有 exec_time）— 拒絕移除")
    kept = [f for f in fills if f["id"] not in drop]
    return kept, merged, uncertain, manual, errors


def _backup_ledger(path, asof=None):
    src = Path(path)
    bak = Path(f"{src}.bak-{_today(asof).strftime('%Y%m%d')}")
    if bak.exists():
        bak = Path(f"{src}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
    shutil.copy2(src, bak)
    return bak


def cmd_ingest(args):
    window = args.date_range
    if args.history_file:
        payload = json.loads(Path(args.history_file).read_text(encoding="utf-8"))
        if "items" not in payload:                 # MCP wrapper {acct: {...}}
            payload = next(iter(payload.values()))
        window = f"file:{Path(args.history_file).name}"
    elif args.date_from:
        date_to = args.date_to or _today(args.asof).isoformat()
        payload = fetch_history(custom=[args.date_from, date_to])
        window = f"{args.date_from}..{date_to}"
    else:
        payload = fetch_history(date_range=args.date_range)

    incoming = parse_history(payload)
    existing = {f["id"]: f for f in load_fills(args.ledger)}
    # Same-day history comes back WITHOUT exec_time; the next day's pull carries it.
    # fill_id hashes exec_time, so the same fill would land twice (9/15–9/28 2026:
    # 27 duplicates, the annotated copy orphaned, the new copy unknown). Match the
    # timeless copy by (date, symbol, side, qty, price) and upgrade it in place,
    # keeping its id — annotations and journal references point at that id.
    timeless = {_fill_key(f): fid for fid, f in existing.items() if not f.get("exec_time")}
    # 2026-10-14: the broker also re-serialises qty/price across pulls (5 vs 5.0, 297.68 vs
    # 297.680), so two pulls of the SAME timed fill hashed to different ids — 6 duplicate
    # pairs 9/30–10/2 double-counted in `score`. Match timed fills by (exec_time + key) too.
    timed = {(f.get("exec_time"),) + _fill_key(f): fid
             for fid, f in existing.items() if f.get("exec_time")}
    added = merged = 0
    for rec in incoming:
        old_id = rec["id"]
        if old_id not in existing and rec.get("exec_time"):
            old_id = (timed.get((rec["exec_time"],) + _fill_key(rec))
                      or timeless.pop(_fill_key(rec), None) or rec["id"])
            if old_id != rec["id"]:
                merged += 1
                rec["id"] = old_id
        if old_id in existing:
            keep = {k: existing[old_id][k] for k in
                    ("origin", "origin_confidence", "origin_evidence", "origin_source",
                     "thesis_id", "bucket", "note", "order_id", "exec_via", "model", "effort",
                     "merged_from")
                    if k in existing[old_id]}
            rec.update(keep)
        else:
            added += 1
        existing[old_id] = rec
    # 2026-10-30: 當日拉的分筆 + 隔日拉的彙總（股數不等、五欄 key 配不上）→ 同組只留彙總；
    # 對不上的混合組列在 partials_uncertain，不動（見 dedup_partials）。
    final, p_merged, p_uncertain, _, _ = dedup_partials(list(existing.values()))
    resplit(final)                      # 已存的列也跟上 SPLITS（表裡新增分割後，舊成交的價格口徑才會一致）
    save_fills(final, args.ledger)
    _emit({"fetched": len(incoming), "new": added, "merged_exec_time": merged,
           "merged_partials": len(p_merged),
           "partials_dropped": [d["id"] for g in p_merged for d in g["dropped"]],
           "partials_uncertain": p_uncertain,
           "ledger_total": len(final),
           "range": window,
           "earliest": min((f["date"] for f in existing.values()), default=None),
           "latest": max((f["date"] for f in existing.values()), default=None)})


def cmd_dedup_partials(args):
    fills = load_fills(args.ledger)
    drop_ids = [x.strip() for x in (args.drop_ids or "").split(",") if x.strip()]
    if drop_ids and not args.reason:
        _emit({"error": "--drop-ids 需附 --reason", "cmd": "dedup-partials"})
        return EXIT_GENERIC
    kept, merged, uncertain, manual, errors = dedup_partials(fills, drop_ids=drop_ids, reason=args.reason)
    out = {"dry_run": bool(args.dry_run), "ledger_before": len(fills), "ledger_after": len(kept),
           "removed": len(fills) - len(kept), "merged_groups": merged, "manual_drops": manual,
           "uncertain_groups": uncertain, "errors": errors, "written": False}
    if errors:
        _emit(out)
        return EXIT_GENERIC
    if not args.dry_run and len(kept) != len(fills):
        out["backup"] = str(_backup_ledger(args.ledger, args.asof))
        save_fills(kept, args.ledger)
        out["written"] = True
    _emit(out)
    return EXIT_UNCERTAIN if uncertain else EXIT_OK


def cmd_backfill_origin(args):
    fills = load_fills(args.ledger)
    if not fills:
        _emit({"error": "ledger empty — run ingest first"})
        return EXIT_GENERIC
    reg = load_registry(args.registry)
    attribute(fills, reg["orders"], snapshot_dates=set(reg.get("snapshots", [])),
              respect_manual=not args.force)
    save_fills(fills, args.ledger)

    def _cov(rows):
        if not rows:
            return {"fills": 0}
        by_origin, by_source, by_exec = defaultdict(int), defaultdict(int), defaultdict(int)
        for f in rows:
            by_origin[f"{f.get('origin', 'unknown')}/{f.get('origin_confidence', 'low')}"] += 1
            by_source[f["origin_source"]] += 1
            by_exec[f.get("exec_via", "unknown")] += 1
        known = sum(1 for f in rows if f["origin"] != "unknown")
        return {
            "fills": len(rows),
            "origin_attributed": known,
            "origin_coverage_pct": round(100 * known / len(rows), 1),
            "origin_high_confidence": sum(1 for f in rows if f["origin"] != "unknown"
                                          and f.get("origin_confidence") == "high"),
            "by_origin": dict(by_origin),
            "by_evidence_source": dict(by_source),
            "by_exec_via": dict(by_exec),
        }

    # Journals only start 2026-06-04, so whole-ledger coverage understates how well
    # attribution works where evidence actually exists. Report both.
    journal_start = min((p.stem for p in (ROOT / "journal").glob("*.md")), default=None)
    out = {"all": _cov(fills)}
    if journal_start:
        out["journaled_window"] = {
            "since": journal_start,
            **_cov([f for f in fills if f["date"] >= journal_start]),
        }
    if args.since:
        out["since_" + args.since] = _cov([f for f in fills if f["date"] >= args.since])
    out["note"] = ("exec_via is an independent axis and never implies origin; "
                   "see `stats` → origin_chain")
    out["unknown_sample"] = [
        {"id": f["id"], "date": f["date"], "symbol": f["symbol"], "side": f["side"],
         "price": f["price"], "exec_via": f.get("exec_via")}
        for f in fills if f["origin"] == "unknown"
        and (not journal_start or f["date"] >= journal_start)][: args.limit]
    _emit(out)
    return EXIT_OK


def cmd_score(args):
    # VOID / VOID-pair = a system misfire and the fill that reversed it (HWM 9/21–22 2026).
    # Neither is a decision; scoring them would credit or debit α that nobody chose.
    fills = [f for f in load_fills(args.ledger)
             if not (f.get("origin_evidence") or "").startswith("VOID")]
    for f in fills:   # 剛 ingest、還沒跑 backfill-origin 的成交沒有歸因欄位：當 unknown/low，不讓整支當掉
        f.setdefault("origin", "unknown")
        f.setdefault("origin_confidence", "low")
    scored = score(fills, since=args.since, asof=args.asof,
                   skip_options=not args.include_options)
    keys = {
        "origin": lambda f: f["origin"],
        "side": lambda f: f["side"],
        "origin-side": lambda f: f"{f['origin']} {'買' if f['side'] == 'BOUGHT' else '賣'}",
        "symbol": lambda f: f["symbol"],
        "bucket": lambda f: f.get("bucket") or "unassigned",
        "confidence": lambda f: f"{f.get('origin', 'unknown')}/{f.get('origin_confidence', 'low')}",
        "model": lambda f: f.get("model") or "unrecorded",
    }
    hi = [f for f in scored if f.get("origin_confidence") == "high"]
    in_window = [f for f in fills
                 if (not args.since or f["date"] >= args.since)
                 and (args.include_options or not f["is_option"])]
    _emit({
        "scored": len(scored),
        "unscorable": len(in_window) - len(scored),
        "options_excluded": sum(1 for f in fills
                                if f["is_option"] and (not args.since or f["date"] >= args.since))
        if not args.include_options else 0,
        "asof": _today(args.asof).isoformat(),
        "metric": ("alpha_beta = stock_ret − beta × bench_ret, beta regressed on the same "
                   "benchmark used for scoring. naive_alpha_dollars assumes beta=1; the gap "
                   "between them is beta contamination, not skill."),
        f"by_{args.by}": aggregate(scored, keys[args.by]),
        f"by_{args.by}_high_confidence_only": aggregate(hi, keys[args.by]),
        "best": [_brief(f) for f in sorted(
            scored, key=lambda f: -f["alpha_beta"] * f["notional"])[:args.limit]],
        "worst": [_brief(f) for f in sorted(
            scored, key=lambda f: f["alpha_beta"] * f["notional"])[:args.limit]],
    })


def _brief(f):
    return {"date": f["date"], "symbol": f["symbol"], "side": f["side"],
            "qty": f["qty"], "price": f["price"], "origin": f["origin"],
            "beta": f.get("beta"),
            "alpha_beta_pct": round(f["alpha_beta"] * 100, 1),
            "alpha_beta_dollars": round(f["alpha_beta"] * f["notional"]),
            "naive_alpha_pct": round(f["alpha"] * 100, 1),
            "evidence": f.get("origin_evidence", "")[:110]}


def cmd_stats(args):
    fills = load_fills(args.ledger)
    reg = load_registry(args.registry)
    if not fills:
        _emit({"error": "ledger empty — run ingest first"})
        return EXIT_GENERIC
    known = sum(1 for f in fills if f.get("origin", "unknown") != "unknown")
    open_orders = [e for e in reg["orders"].values() if e.get("state") == "ORDER-SUBMITTED"]
    jstart = min((p.stem for p in (ROOT / "journal").glob("*.md")), default=None)
    jwin = [f for f in fills if jstart and f["date"] >= jstart]
    jknown = sum(1 for f in jwin if f.get("origin", "unknown") != "unknown")
    _emit({
        "fills": len(fills),
        "equity_fills": sum(1 for f in fills if not f["is_option"]),
        "option_fills": sum(1 for f in fills if f["is_option"]),
        "date_span": [min(f["date"] for f in fills), max(f["date"] for f in fills)],
        "attribution_coverage_pct": round(100 * known / len(fills), 1),
        "attribution_coverage_journaled_pct": round(100 * jknown / len(jwin), 1) if jwin else None,
        "journaled_since": jstart,
        "coverage_note": ("whole-ledger coverage is floored by pre-journal fills "
                          "(no evidence exists for them); track the journaled figure, "
                          "and expect order-registry snapshots to drive it toward 100% "
                          "for fills from the first snapshot onward"),
        "origin_counts": dict(sorted(
            ((k, sum(1 for f in fills if f.get("origin") == k)) for k in VALID_ORIGINS),
            key=lambda kv: -kv[1])),
        "order_registry": {"tracked": len(reg["orders"]), "currently_open": len(open_orders),
                           "snapshot_days": len(reg.get("snapshots", []))},
        "origin_chain": ORIGIN_CHAIN.strip().split("\n"),
    })
    return EXIT_OK


def cmd_orders(args):
    reg = load_registry(args.registry)
    today = _today(args.asof)
    rows = []
    for oid, e in reg["orders"].items():
        # register-order 可能早於 snapshot 建條目（只有 rule_* 欄位）→ 以 key 補 order_id、缺欄給 None
        e = {"order_id": oid, **e}
        if args.all or e.get("state") == "ORDER-SUBMITTED":
            placed = e.get("placed") or e.get("first_seen")
            try:
                age = (today - date.fromisoformat(placed)).days
            except (TypeError, ValueError):
                age = None
            rows.append({**{k: e.get(k) for k in ("order_id", "symbol", "transaction",
                                              "shares", "limit_price", "state")},
                         "placed": placed, "age_days": age,
                         "in_plan": (e["order_id"].split("-")[-1] in plan_order_refs())})
    rows.sort(key=lambda r: -(r["age_days"] or 0))
    _emit({"orders": rows, "count": len(rows),
           "stale_over_30d": [r["order_id"] for r in rows
                              if (r["age_days"] or 0) > 30 and r["state"] == "ORDER-SUBMITTED"]})


def cmd_holding_alpha(args):
    pos = fetch_positions()
    rows = holding_alpha(pos, load_fills(args.ledger),
                         window_days=args.window, asof=args.asof)
    def _agg(key):
        have = [r for r in rows if key in r]
        mv = sum(r["market_value"] for r in have)
        if not have or mv <= 0:
            return None
        return {"positions": len(have),
                "alpha_weighted_pct": round(
                    sum(r[key]["alpha_beta_pct"] * r["market_value"] for r in have) / mv, 2),
                "alpha_dollars": round(sum(r[key]["alpha_dollars"] for r in have), 2),
                "win_rate_pct": round(
                    100 * sum(1 for r in have if r[key]["alpha_beta_pct"] > 0) / len(have), 1),
                "market_value": round(mv, 2)}
    rows.sort(key=lambda r: -(r.get("trailing", {}).get("alpha_dollars") or 0))
    _emit({
        "asof": _today(args.asof).isoformat(),
        "equity_value": round(pos["equity_value"], 2),
        "cash_pct": round(100 * pos["cash"] / pos["total_account_value"], 2)
        if pos["total_account_value"] else None,
        "trailing_aggregate": _agg("trailing"),
        "inception_aggregate": _agg("inception"),
        "inception_unavailable": [r["symbol"] for r in rows if "inception" not in r],
        "inception_selection_bias_warning": (
            "the measurable subset skews to recently opened positions — long-held lots "
            "predate the account history and drop out, and those are disproportionately "
            "the winners. Read per-position, not as an aggregate."),
        "note": ("trailing answers 'should this still be held'; inception answers 'was the "
                 "entry good'. Holding alpha must sit beside trade alpha or the system "
                 "rewards churn and scores a correctly-held position as contributing nothing."),
        "positions": rows,
    })


def cmd_beta_capture(args):
    pos = fetch_positions()
    _emit(beta_capture(pos, load_fills(args.ledger),
                       window_days=args.window, asof=args.asof, bench=args.bench))


def cmd_flag(args):
    data = load_flags(args.flags)
    res = open_flag(data, ticker=args.ticker, slug=args.slug, reason=args.reason,
                    deadline=args.deadline, price_at_flag=args.price, asof=args.asof)
    save_flags(data, args.flags)
    _emit(res)
    return EXIT_OK if res["action"] == "opened" else EXIT_GENERIC


def cmd_defer(args):
    data = load_flags(args.flags)
    res = defer_flag(data, flag_id_=args.flag_id, to=args.to, reason=args.reason,
                     asof=args.asof)
    save_flags(data, args.flags)
    _emit(res)
    return EXIT_OK if res["action"] == "deferred" else EXIT_GENERIC


def cmd_rule_flag(args):
    data = load_flags(args.flags)
    res = rule_flag(data, flag_id_=args.flag_id, action=args.action, note=args.note,
                    asof=args.asof)
    save_flags(data, args.flags)
    _emit(res)
    return EXIT_OK if res["action"] == "ruled" else EXIT_GENERIC


REENTRY_LOW, REENTRY_HIGH, REENTRY_DUE_DAYS, REENTRY_ALERT_DAYS = 0.90, 1.10, 45, 60


def _last_close(sym, asof=None):
    try:
        import yfinance as yf
        h = yf.Ticker(sym).history(period="7d")["Close"].dropna()
        return float(h.iloc[-1]) if len(h) else None
    except Exception:  # noqa: BLE001
        return None


def register_reentry(ticker, exit_price, *, reason, size_usd=None, asof=None, source_flag=None):
    """出場 → 撿回條目自動化（R20 雙分支，2026-09-14 程式化）。
    ① reentry thesis（due +45d）②兩支價格警報（回檔 −10% / 走強 +10%，各需 revision 條件）③影子帳 cf-reentry（30d 後計「砍對了嗎」）。
    以前這三件事靠模型記得寫，STRL 7/02、LITE 7/06 都漏過。"""
    import subprocess
    asof = asof or date.today().isoformat()
    d0 = date.fromisoformat(asof)
    out = {"ticker": ticker, "exit_price": exit_price}
    lo, hi = round(exit_price * REENTRY_LOW, 2), round(exit_price * REENTRY_HIGH, 2)
    # ① thesis（用 thesis_ledger 模組，去重/碰撞照它的規則）
    try:
        import thesis_ledger as tl
        led = tl.load_ledger(tl.DEFAULT_LEDGER)
        res = tl.add_thesis(
            led, ticker=ticker, slug="reentry-dual-branch",
            thesis=(f"{asof} 出場 @{exit_price:.2f}（{reason[:60]}）；R20 雙分支撿回：①回檔分支 收盤 ≤ {lo}（−10%）且 30 日 revision 未惡化（down ≤ up）"
                    f"→ starter ≤2%；②走強分支 收盤 ≥ {hi}（+10%）且 30 日 revision 淨上修（up > down）→ 重新提名比選、starter ≤2%（H10）。只漲不夠、只跌不夠，兩分支皆需 revision 條件"),
            falsification=["30 日 revision 轉淨下修（down > up）→ 放棄撿回、降 L2 保留監測",
                           "任一分支到價但 revision 條件未過 → 不動，登 cf-reentry 影子"],
            trigger_type="date", trigger_date=(d0 + timedelta(days=REENTRY_DUE_DAYS)).isoformat(),
            metric="收盤 vs 出場價 ±10% + fundamentals-snapshot forward_estimates revisions_up/down_30d",
            source="exit-reentry", ev=f"出場價 {exit_price:.2f}；flag {source_flag or '-'}", asof=asof)
        tl.save_ledger(tl.DEFAULT_LEDGER, led)
        out["thesis"] = res
    except Exception as e:  # noqa: BLE001
        out["thesis"] = {"error": str(e)[:120]}
    # ② 價格警報（note 動作優先格式，2026-08-19）
    try:
        import price_alerts as pa
        al = pa.load_alerts()
        exp = (d0 + timedelta(days=REENTRY_ALERT_DAYS)).isoformat()
        common = ("這不是買進訊號。先查 30 日 revision（`fundamentals-snapshot.json forward_estimates revisions_up/down_30d`）："
                  "{cond}；通過 → 重新提名、過機會成本閘門、starter ≤2%（H10）；未通過 → 不動。兩者皆登 `shadow_signals.py record --kind cf-reentry`。")
        for aid, typ, lvl, cond in (
            (f"{ticker}-reentry-low", "price_below", lo, "回檔分支①：down ≤ up 才可接"),
            (f"{ticker}-reentry-high", "price_above", hi, "走強分支②：up > down 才算走強，只漲不算"),
        ):
            al["alerts"] = [a for a in al["alerts"] if a["id"] != aid]
            al["alerts"].append({"id": aid, "symbol": ticker, "type": typ, "level": lvl,
                                 "note": f"→ 動作：{common.format(cond=cond)} R20 撿回（resolve-flag exited 自動掛，{asof}）",
                                 # briefing_only（2026-09-22）：撿回線是「重新提名」的觀察型觸發，不是要人當下做事；
                                 # once_per_day 會在價格停留線上時天天推 Telegram（CRDO 9/21–22 案）
                                 "mode": "briefing_only", "created": asof, "status": None, "last_fired": None,
                                 "fired_count": 0, "expires": exp})
        pa.save_alerts(al)
        out["alerts"] = [f"{ticker}-reentry-low@{lo}", f"{ticker}-reentry-high@{hi}"]
    except Exception as e:  # noqa: BLE001
        out["alerts"] = {"error": str(e)[:120]}
    # ③ 影子帳：出場本身是一個「不再持有」的決定，30 天後若跑輸基準 = 砍對
    try:
        cmd = [sys.executable, str(ROOT / "tools" / "shadow_signals.py"), "record", "--kind", "cf-reentry",
               "--ticker", ticker, "--price", str(exit_price), "--correct-if", "under",
               "--note", f"出場 {asof}（{reason[:50]}）；30d 後跑輸 = 砍對；跑贏 ≥10% = ICHR 型錯砍"]
        if size_usd:
            cmd += ["--size", str(round(size_usd, 2))]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        out["shadow"] = "recorded" if r.returncode == 0 else f"error: {(r.stderr or r.stdout)[-120:]}"
    except Exception as e:  # noqa: BLE001
        out["shadow"] = f"error: {str(e)[:120]}"
    return out


def cmd_resolve_flag(args):
    data = load_flags(args.flags)
    res = resolve_flag(data, flag_id_=args.flag_id, action=args.action, note=args.note,
                       realized_pnl=args.realized_pnl, asof=args.asof)
    save_flags(data, args.flags)
    if res["action"] == "resolved" and args.action == "exited":
        f = next(x for x in data["flags"] if x["id"] == args.flag_id)
        if args.permanent_reason:
            res["reentry"] = {"skipped": "permanent（質地理由）", "reason": args.permanent_reason,
                              "rule": "exit-reentry-discipline 1：僅 mandate 不符/質地劣化/財務疑慮可判永久淘汰；組合理由不得"}
        else:
            px = args.exit_price or _last_close(f["ticker"], args.asof)
            if px is None:
                res["reentry"] = {"error": "無出場價（--exit-price）且抓不到收盤 → 撿回條目未建，請補跑 reentry"}
            else:
                res["reentry"] = register_reentry(f["ticker"], px, reason=args.note, size_usd=args.size_usd,
                                                  asof=args.asof, source_flag=args.flag_id)
    _emit(res)
    return EXIT_OK if res["action"] == "resolved" else EXIT_GENERIC


def cmd_reentry(args):
    """手動補建撿回條目（清倉不是經旗標時用，例如 R8 全清 / 用戶 App 手砍）。"""
    _emit(register_reentry(args.ticker, args.exit_price, reason=args.reason, size_usd=args.size_usd, asof=args.asof))
    return EXIT_OK


def cmd_flags(args):
    data = load_flags(args.flags)
    rows = flag_report(data, fetch_positions(), load_fills(args.ledger), asof=args.asof)
    forced = [r for r in rows if r["forced"]]
    overdue = [r for r in rows if r["overdue_days"] > 0 and not r["forced"]]
    _emit({
        "open_flags": len(rows),
        "forced_action_required": [r["id"] for r in forced],
        "overdue": [r["id"] for r in overdue],
        "total_cost_since_flag": round(sum(
            (r.get("cost_since_flag") or 0) + (r.get("option_unrealized") or 0)
            for r in rows), 2),
        "total_post_flag_add_pnl": round(sum(
            (r.get("post_flag_fills") or {}).get("pnl") or 0 for r in rows), 2),
        "rule": (f"{FORCED_AFTER_DEFERRALS} deferrals forces a decision: trim a third, or "
                 "withdraw the flag in writing with a reason"),
        "why": ("flags that live only in prose get restated daily and never actioned — "
                "TSLA LEAPS -$6,399 and ON -$2,301 were both flagged and both deferred, "
                "and neither deferral was ever recorded anywhere"),
        "flags": rows,
    })
    return EXIT_OK


def cmd_register_order(args):
    """Tag an order as rule-driven so backfill-origin scores it system without a plan.md line.
    Registry entry is created if the snapshot hasn't seen the order yet (just-placed orders)."""
    reg = load_registry()
    reg.setdefault("orders", {})
    e = reg["orders"].setdefault(args.order_id, {"first_seen": date.today().isoformat(), "state": "REGISTERED-PRE-SNAPSHOT"})
    e["rule_ref"] = args.rule
    if args.note:
        e["rule_note"] = args.note
    e["rule_registered_at"] = date.today().isoformat()
    save_registry(reg)
    print(json.dumps({"registered": args.order_id, "rule_ref": args.rule,
                      "effect": "plan_order_refs() now treats this id as system-placed"}, ensure_ascii=False))


def cmd_annotate(args):
    fills = load_fills(args.ledger)
    hit = next((f for f in fills if f["id"] == args.fill_id), None)
    if not hit:
        _emit({"error": f"fill {args.fill_id} not found"})
        return EXIT_GENERIC
    hit["origin"] = args.origin
    hit["origin_confidence"] = "high"
    hit["origin_evidence"] = args.evidence
    hit["origin_source"] = "manual"
    if args.bucket:
        hit["bucket"] = args.bucket
    if args.thesis_id:
        hit["thesis_id"] = args.thesis_id
    # Which model produced a system decision, so `score --by model` can answer
    # empirically whether the expensive tier earns its cost — and so a later,
    # stronger model's disagreement can be checked against a track record rather
    # than assumed to be an improvement.
    if args.model:
        hit["model"] = args.model
    if args.effort:
        hit["effort"] = args.effort
    save_fills(fills, args.ledger)
    _emit({"updated": _brief_min(hit)})
    return EXIT_OK


def _brief_min(f):
    return {k: f.get(k) for k in ("id", "date", "symbol", "side", "origin",
                                  "origin_evidence", "bucket", "thesis_id",
                                  "model", "effort")}


def cmd_split_audit(args):
    """分割口徑稽核：① SPLITS 對照 yfinance 的分割紀錄（每檔自第一筆成交起）② 已存列的 split_adj_price 是否等於重算值。
    有缺漏或不一致 exit 2；`--fix` 只重算已存的列（SPLITS 缺的要手動補進程式碼，輸出會印出該貼的那一行）。
    `--recent-days N` 只查近 N 天有成交的代號（runner 每週用，省時間）。"""
    import yfinance as yf
    fills = load_fills(args.ledger)
    today = args.asof or date.today().isoformat()
    first, last = {}, {}
    for f in fills:
        s = (f.get("underlying") if f.get("is_option") else f["symbol"]) or f["symbol"]
        first[s] = min(first.get(s, f["date"]), f["date"]); last[s] = max(last.get(s, f["date"]), f["date"])
    syms = sorted(first)
    if args.recent_days:
        cut = (date.fromisoformat(today) - timedelta(days=args.recent_days)).isoformat()
        syms = [s for s in syms if last[s] >= cut]
    missing, extra, failed = {}, {}, []
    for s in syms:
        try:
            sp = yf.Ticker(s.replace(".", "-")).splits
        except Exception:  # noqa: BLE001
            failed.append(s); continue
        yfs = {str(d.date()): float(v) for d, v in (sp.items() if sp is not None else []) if str(d.date()) > first[s]}
        have = {eff: ratio for eff, ratio in SPLITS.get(s.upper(), [])}
        miss = [(d, r) for d, r in sorted(yfs.items()) if not any(abs((date.fromisoformat(d) - date.fromisoformat(e)).days) <= 3 and abs(r - q) / r < 0.01 for e, q in have.items())]
        ext = [(e, q) for e, q in sorted(have.items()) if e > first[s] and not any(abs((date.fromisoformat(d) - date.fromisoformat(e)).days) <= 3 for d in yfs)]
        if miss: missing[s] = miss
        if ext: extra[s] = ext
    probe = [dict(f) for f in fills]
    stale = resplit(probe)
    fixed = 0
    if args.fix and stale:
        fixed = resplit(fills); save_fills(fills, args.ledger)
    _emit({"symbols_checked": len(syms), "yfinance_failed": failed,
           "missing_in_SPLITS": {s: [f'"{s}": [' + ", ".join(f'("{d}", {r})' for d, r in v) + "]," for _ in [0]][0] for s, v in missing.items()},
           "in_SPLITS_not_in_yfinance": extra, "stale_rows": stale, "rows_fixed": fixed})
    return 2 if (missing or extra or (stale and not fixed)) else 0


def _build_parser():
    p = argparse.ArgumentParser(description="Trade ledger — fill attribution & alpha scoring")
    p.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    p.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    p.add_argument("--flags", default=str(DEFAULT_FLAGS))
    p.add_argument("--asof", default=None, help="override today (YYYY-MM-DD)")
    sub = p.add_subparsers(dest="cmd", required=True)

    fl = sub.add_parser("flag", help="register a position that owes a decision")
    fl.add_argument("--ticker", required=True)
    fl.add_argument("--slug", required=True, help="short kebab-case handle, e.g. leaps-derate")
    fl.add_argument("--reason", required=True)
    fl.add_argument("--deadline", required=True, help="YYYY-MM-DD by which a decision is due")
    fl.add_argument("--price", type=float, default=None, help="price at flag (else EOD close)")

    df = sub.add_parser("defer", help="push a flag's deadline out — counted, not free")
    df.add_argument("--id", dest="flag_id", required=True)
    df.add_argument("--to", required=True, help="new deadline YYYY-MM-DD")
    df.add_argument("--reason", required=True)

    ru = sub.add_parser("rule-flag", help="登錄用戶裁決：有裁決的旗標不得再 defer，briefing 直接執行")
    ru.add_argument("--id", dest="flag_id", required=True)
    ru.add_argument("--action", required=True, choices=list(RULING_ACTIONS), help="exit | trim | hold")
    ru.add_argument("--note", required=True, help="用戶原話 + 日期 + 執行指示（股數／時點）")

    rf = sub.add_parser("resolve-flag", help="close a flag with the action taken")
    rf.add_argument("--id", dest="flag_id", required=True)
    rf.add_argument("--action", required=True,
                    help="trimmed | exited | withdrawn | rolled | held-with-reason")
    rf.add_argument("--note", required=True)
    rf.add_argument("--realized-pnl", type=float, default=None, dest="realized_pnl")
    rf.add_argument("--exit-price", type=float, default=None, dest="exit_price",
                    help="action=exited 時的出場價（缺則抓最近收盤）；自動建 R20 雙分支撿回條目 + 兩支警報 + cf-reentry 影子")
    rf.add_argument("--size-usd", type=float, default=None, dest="size_usd", help="出場部位金額（影子帳用）")
    rf.add_argument("--permanent-reason", default=None, dest="permanent_reason",
                    help="質地理由永久淘汰（mandate 不符/質地劣化/財務疑慮）→ 不建撿回；組合理由不得用")

    re_ = sub.add_parser("reentry", help="手動補建撿回條目（非經旗標的清倉：R8 全清 / App 手砍）")
    re_.add_argument("--ticker", required=True)
    re_.add_argument("--exit-price", type=float, required=True, dest="exit_price")
    re_.add_argument("--reason", required=True)
    re_.add_argument("--size-usd", type=float, default=None, dest="size_usd")

    sub.add_parser("flags", help="open flags: days outstanding, deferrals, cost since raised")

    sub.add_parser("snapshot-orders", help="record currently resting orders (run each briefing)")

    sa = sub.add_parser("split-audit", help="SPLITS 對照 yfinance 分割紀錄＋已存列口徑；有缺漏 exit 2")
    sa.add_argument("--fix", action="store_true", help="重算已存列的 split_adj_price")
    sa.add_argument("--recent-days", type=int, default=0, help="只查近 N 天有成交的代號")
    i = sub.add_parser("ingest", help="pull fills from broker history into the ledger")
    i.add_argument("--range", dest="date_range", default="ly",
                   help="today|1w|1m|2m|mtd|ytd|ly (default ly)")
    i.add_argument("--from", dest="date_from", default=None, help="YYYY-MM-DD (implies custom range)")
    i.add_argument("--to", dest="date_to", default=None, help="YYYY-MM-DD")
    i.add_argument("--history-file", default=None, help="use a pre-dumped history JSON instead")

    dp = sub.add_parser("dedup-partials",
                        help="合併同日拉取的拆單殘影（無 exec_time 分筆合計 == 有 exec_time 彙總）；"
                             "ingest 每次自動跑，這裡可重跑、dry-run、或對 uncertain 組手動移除。exit 2 = 仍有 uncertain")
    dp.add_argument("--dry-run", action="store_true", help="只列出，不寫檔")
    dp.add_argument("--drop-ids", default=None,
                    help="逗號分隔：uncertain 組內要移除的無 exec_time 分筆 id（需 --reason；寫檔前自動備份 .bak-YYYYMMDD）")
    dp.add_argument("--reason", default=None, help="--drop-ids 的依據（journal 當日成交數 / 事前持股）")

    b = sub.add_parser("backfill-origin", help="run the origin priority chain over all fills")
    b.add_argument("--force", action="store_true", help="also overwrite manual annotations")
    b.add_argument("--since", default=None, help="extra coverage breakdown from this date")
    b.add_argument("--limit", type=int, default=15)

    s = sub.add_parser("score", help="benchmark-adjusted alpha")
    s.add_argument("--by", default="origin",
                   choices=["origin", "side", "origin-side", "symbol", "bucket",
                            "confidence", "model"])
    s.add_argument("--since", default=None, help="YYYY-MM-DD")
    s.add_argument("--limit", type=int, default=5)
    s.add_argument("--include-options", action="store_true",
                   help="options are excluded by default (multi-leg structures score misleadingly)")

    ha = sub.add_parser("holding-alpha",
                        help="per-position holding alpha (trailing window + since inception)")
    ha.add_argument("--window", type=int, default=90, help="trailing window in days")

    bc = sub.add_parser("beta-capture",
                        help="up/down beta — is the book participating on the way up?")
    bc.add_argument("--window", type=int, default=180, help="lookback in days")
    bc.add_argument("--bench", default=None, help="single benchmark, e.g. SMH (default: both)")

    sub.add_parser("stats", help="coverage and ledger health")

    o = sub.add_parser("orders", help="resting orders with age + dead-order flags")
    o.add_argument("--all", action="store_true", help="include orders that left the book")

    ro = sub.add_parser("register-order",
                        help="tag a resting/just-placed order as rule-driven (system origin) without a plan.md line")
    ro.add_argument("--id", dest="order_id", required=True, help="e.g. G42621-1776")
    ro.add_argument("--rule", required=True, help="R8 | R23 | R24 | R25 | T6.5 | plan-L1 | options-mgmt ...")
    ro.add_argument("--note", default="")

    a = sub.add_parser("annotate", help="manually set a fill's decision origin")
    a.add_argument("--id", dest="fill_id", required=True)
    a.add_argument("--origin", required=True, choices=sorted(VALID_ORIGINS))
    a.add_argument("--evidence", required=True)
    a.add_argument("--bucket", default=None)
    a.add_argument("--thesis-id", dest="thesis_id", default=None)
    a.add_argument("--model", default=None,
                   help="model that made the call, e.g. claude-opus-5-5 (system origin only)")
    a.add_argument("--effort", default=None, help="reasoning effort at decision time")
    return p


def main(argv=None):
    args = _build_parser().parse_args(argv)
    try:
        handler = {
            "snapshot-orders": cmd_snapshot_orders,
            "ingest": cmd_ingest,
            "split-audit": cmd_split_audit,
            "dedup-partials": cmd_dedup_partials,
            "backfill-origin": cmd_backfill_origin,
            "score": cmd_score,
            "holding-alpha": cmd_holding_alpha,
            "beta-capture": cmd_beta_capture,
            "stats": cmd_stats,
            "orders": cmd_orders,
            "flag": cmd_flag,
            "defer": cmd_defer,
            "rule-flag": cmd_rule_flag,
            "resolve-flag": cmd_resolve_flag,
            "reentry": cmd_reentry,
            "flags": cmd_flags,
            "annotate": cmd_annotate,
            "register-order": cmd_register_order,
        }[args.cmd]
        return handler(args) or EXIT_OK
    except Exception as exc:                                   # noqa: BLE001
        _emit({"error": str(exc), "cmd": args.cmd})
        return EXIT_GENERIC


if __name__ == "__main__":
    sys.exit(main())
