#!/usr/bin/env python3
"""journal_stub.py — 當日 journal 的骨架、成交段自動更新、缺理由稽核

骨架（2026-09-14）：9/14 launchd telegram tier 跑完沒寫 journal。journal 是歸因（plan_order_refs 掃 journal 找單號）
與旗標稽核的資料層，斷一天就有一天的成交無法歸因 → 缺檔時由 position-state + trade-ledger 生成骨架。已存在則不動。

2026-12-29 改版（/trade-review 連五期寫「journal 全部機械補檔」）：
  實情是 SessionStart hook 每天第一個建檔，簡報與互動 session 再把決策寫在下面；但骨架開頭那行「模型當日未寫 journal」
  永遠留著，「當日成交」也停在建檔那一刻（12/21 骨架寫「無成交」，當天其實有五筆）。所以：
  1. 骨架開頭改成中性說明，不再宣稱模型沒寫。
  2. 成交段包在 `<!-- stub:fills:start/end -->` 之間，`--refresh` 會用最新的成交帳重寫這一段（手寫內容不動）。
     runner 跑完與收盤前後各刷新一次。非系統單的單號只留末四碼——歸因程式把 journal 裡的完整單號當成系統單。
  3. `audit`：哪幾筆成交既不是系統規則單、手寫內容裡也沒提到那一檔 = 真的缺理由。/trade-review 用它數，不看開頭那行。

Usage:
  python3 tools/journal_stub.py [YYYY-MM-DD] [--refresh]        # 預設美東今天；沒有就建，--refresh 另外重寫成交段
  python3 tools/journal_stub.py audit --since YYYY-MM-DD [--to YYYY-MM-DD]   # 有缺理由的成交 exit 2
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
JOURNAL = ROOT / "journal"
LEDGER = ROOT / "research" / "trade-ledger.jsonl"
REGISTRY = ROOT / "research" / "order-registry.json"
STATE = ROOT / "research" / "position-state.json"
F_START, F_END = "<!-- stub:fills:start -->", "<!-- stub:fills:end -->"
BANNER = "> 骨架由 journal_stub.py 生成：倉位快照與當日成交是機械資料，決策理由由簡報或互動 session 寫在下方。權威倉位以 Firstrade live 為準。"
OLD_BANNER = "> ⚠️ 機械補檔（journal_stub.py）"
NO_HAND = "> 這一段會被程式重寫，手寫內容請放在下面的小節。"
MIN_NOTIONAL = 200            # 零股清算不追理由
ORDER_RE = re.compile(r"G\d{5}-(\d{4})|`(\d{4})`")      # 與 trade_ledger._REF_RE 同一個樣式：這兩種寫法都會被歸因鏈當成系統單
SIDE_ZH = {"BOUGHT": "買", "SOLD": "賣"}
ORIGIN_ZH = {"system": "系統", "user": "你", None: "未歸因", "unknown": "未歸因"}


def today_et() -> str:
    return datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def _jload(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def fills_of(frm: str, to: str) -> list[dict]:
    out = []
    if LEDGER.exists():
        for line in LEDGER.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if frm <= (r.get("date") or "") <= to:
                out.append(r)
    return out


_REFS = None


def system_refs() -> set:
    """系統單的單號末四碼：plan.md 記過的、撿回閘門掛的起手單、自動執行紀錄裡的。訂單登記檔的 rule_ref 由呼叫端另外看。
    **不吃 journal**（歸因鏈的 plan_order_refs 會吃）：簡報常把你在 App 下的單連完整單號寫進 journal（12/7 NET 案），
    吃了就會把手動單當成系統單——當天的手動單檢查會漏掉它。"""
    global _REFS  # noqa: PLW0603
    if _REFS is None:
        refs = set()
        try:
            for m in ORDER_RE.finditer((ROOT / "plan.md").read_text(encoding="utf-8")):
                refs.add(m.group(1) or m.group(2))
        except OSError:
            pass
        for st in (_jload(ROOT / "research" / "reentry-gate-state.json", {}).get("tickers") or {}).values():
            oid = str((st.get("auto_order") or {}).get("order_id") or "")
            if oid:
                refs.add(oid.split("-")[-1])
        try:
            for ln in (ROOT / "research" / "auto-exec-log.jsonl").read_text(encoding="utf-8").splitlines():
                oid = str((json.loads(ln) if ln.strip() else {}).get("order_id") or "")
                if oid:
                    refs.add(oid.split("-")[-1])
        except (OSError, ValueError):
            pass
        _REFS = refs
    return _REFS


def order_of(r: dict, orders: dict) -> dict:
    """成交對應的委託。剛 ingest 的列還沒有 order_id（歸因在 /trade-review 才補）→ 用 標的＋成交日＋方向＋股數 對訂單登記檔。"""
    if r.get("order_id") and r["order_id"] in orders:
        return {"order_id": r["order_id"], **orders[r["order_id"]]}
    side = {"BOUGHT": "B", "SOLD": "S"}.get(r.get("side"))
    hits = [{"order_id": oid, **o} for oid, o in orders.items()
            if o.get("symbol") == r.get("symbol") and o.get("transaction") == side
            and str(o.get("filled_on") or o.get("last_seen") or o.get("placed") or o.get("first_seen") or "")[:10] == r.get("date")
            and abs((o.get("filled") or 0) - abs(r.get("qty") or 0)) < 1e-4]
    return hits[0] if len(hits) == 1 else {}


def is_system(r: dict, orders: dict) -> bool:
    """系統規則單：成交帳已歸因 system、對應委託在訂單登記檔裡有 rule_ref（register-order 登過），或 plan.md 記過這張單。
    成交帳已明確歸因 user 的以成交帳為準。"""
    if r.get("origin") in ("system", "user"):
        return r["origin"] == "system"
    o = order_of(r, orders)
    oid = o.get("order_id") or ""
    return bool(o.get("rule_ref")) or (bool(oid) and oid.split("-")[-1] in system_refs())


def basis(r: dict, orders: dict) -> str:
    o = order_of(r, orders)
    txt = " ".join(x for x in (o.get("rule_ref"), o.get("rule_note"), r.get("origin_evidence")) if x)[:140]
    if not is_system(r, orders):                       # 完整單號寫進 journal 會被歸因鏈當成系統單
        txt = ORDER_RE.sub(lambda m: f"單號末四碼 {m.group(1) or m.group(2)}", txt)
    return txt.replace("|", "／") or "—"


def fills_block(day: str) -> list[str]:
    orders = _jload(REGISTRY, {}).get("orders") or {}
    fills = fills_of(day, day)
    stamp = datetime.now(ZoneInfo("America/New_York")).strftime("%H:%M")
    lines = [F_START, f"## 當日成交（trade-ledger，{stamp} ET 更新）", NO_HAND]
    if fills:
        lines += ["| 標的 | 方向 | 股數 | 價 | 誰決定 | 依據 |", "|---|---|---:|---:|---|---|"]
        for r in fills:
            who = "系統" if is_system(r, orders) else ORIGIN_ZH.get(r.get("origin"), r.get("origin"))
            lines.append(f"| {r.get('symbol')} | {SIDE_ZH.get(r.get('side'), r.get('side'))} | {r.get('qty')} | {r.get('price')} | {who} | {basis(r, orders)} |")
    else:
        lines.append("- 無成交")
    return lines + [F_END]


def build(day: str, snapshot: bool = True) -> str:
    """snapshot=False：補建過去日期的檔時不寫倉位快照（position-state 是今天的，寫進去會變成那天的淨值標記）。"""
    st = _jload(STATE, {}) if snapshot else {}
    lines = [f"# {day} 交易日誌", "", BANNER, ""]
    if st:
        lines += [f"## 倉位快照（position_guard {st.get('asof')}，來源 {st.get('source')}）",
                  f"- 總值 **${st.get('total_account_value', 0):,.0f}**｜現金 ${st.get('cash', 0):,.0f}（+停泊 ${st.get('parked_cash_equiv', 0):,.0f}）", "",
                  "| 標的 | 桶 | 股數 | 成本 | 現價 | 權重 | 未實現 | 自峰 | R23 |", "|---|---|---:|---:|---:|---:|---:|---:|---|"]
        for p in st.get("positions", []):
            lines.append(f"| {p.get('symbol')} | {p.get('bucket')} | {p.get('qty')} | {p.get('unit_cost')} | {p.get('last')} | "
                         f"{p.get('weight_pct')}% | {p.get('unrealized_pct')}% | {p.get('drawdown_from_peak_pct')}% | {p.get('r23_armed') or '—'} |")
        lines.append("")
    lines += fills_block(day) + ["", "## 決策項", ""]
    return "\n".join(lines)


def refresh(path: Path, day: str) -> bool:
    """重寫成交段；沒有標記的舊格式檔不動（回 False）。"""
    txt = path.read_text(encoding="utf-8")
    if F_START not in txt or F_END not in txt:
        return False
    head, rest = txt.split(F_START, 1)
    if F_END not in rest:
        return False
    old, tail = rest.split(F_END, 1)
    # 有人把字寫進了機械段（舊格式時代簡報常這樣做，12/7、12/15）：不是程式產生的行搬到段落後面，不丟
    stray = [ln for ln in old.splitlines() if ln.strip() and not _generated_line(ln)]
    moved = ("\n\n## 成交補記（原本寫在機械段內）\n" + "\n".join(stray) + "\n") if stray else ""
    new = head + "\n".join(fills_block(day)) + moved + tail
    if _strip_stamp(new) != _strip_stamp(txt):         # 只有更新時間不同就不寫，免得每 5 分鐘改一次檔
        path.write_text(new, encoding="utf-8")
    return True


def _generated_line(ln: str) -> bool:
    """成交段裡程式自己寫的行：標題、說明、表格列、「無成交」。"""
    s = ln.strip()
    return s.startswith(("## 當日成交（trade-ledger", "|", NO_HAND[:6])) or s == "- 無成交"


def _strip_stamp(t: str) -> str:
    return re.sub(r"（trade-ledger，\d\d:\d\d ET 更新）", "", t)


# ── audit ─────────────────────────────────────────────────────────────────
GENERATED_HEADS = ("## 倉位快照", "## 當日成交（trade-ledger", "## 決策項（待補）")
FACT_HEAD = "## 你自己下的單（manual_check.py"       # 手動單檢查記的事實（上限、旗標），不是理由 → 整段不算


def handwritten(txt: str) -> str:
    """去掉機械產生的部分（開頭說明、倉位快照、成交段、舊格式的「決策項（待補）」佔位），剩下的才算有人寫的理由。"""
    txt = re.sub(re.escape(F_START) + r".*?" + re.escape(F_END), "", txt, flags=re.S)
    keep, gen, facts = [], False, False
    for ln in txt.splitlines():
        if ln.startswith("#"):
            gen, facts = ln.startswith(GENERATED_HEADS), ln.startswith(FACT_HEAD)
            if gen or facts:
                continue
        if facts or ln.startswith((BANNER[:8], OLD_BANNER)) or "（機械補檔：當日 briefing 見" in ln:
            continue
        # 機械小節裡只濾程式產生的行（表格列、總值、無成交）；模型直接寫在這些小節裡的理由照算（12/7、12/15 的寫法）
        if gen and (ln.lstrip().startswith(("|", "- 總值")) or ln.strip() == "- 無成交"):
            continue
        keep.append(ln)
    return "\n".join(keep)


def audit(frm: str, to: str) -> dict:
    orders = _jload(REGISTRY, {}).get("orders") or {}
    by_day: dict[str, list[dict]] = {}
    for r in fills_of(frm, to):
        if abs(r.get("notional") or 0) >= MIN_NOTIONAL:
            by_day.setdefault(r["date"], []).append(r)
    gaps, missing, n = [], [], 0
    for day in sorted(by_day):
        path = JOURNAL / f"{day}.md"
        hand = handwritten(path.read_text(encoding="utf-8")) if path.exists() else None
        if hand is None:
            missing.append(day)
        for r in by_day[day]:
            n += 1
            sym = r.get("underlying") or r.get("symbol") or ""
            if is_system(r, orders) or (hand and re.search(rf"(?<![A-Z]){re.escape(sym)}(?![A-Z])", hand)):
                continue
            gaps.append({"date": day, "symbol": r.get("symbol"), "side": SIDE_ZH.get(r.get("side"), r.get("side")), "qty": r.get("qty"),
                         "price": r.get("price"), "origin": r.get("origin") or "未歸因"})
    return {"from": frm, "to": to, "fills_checked": n, "days_with_fills": len(by_day), "journal_missing": missing,
            "no_reason": gaps,
            "note": "no_reason = 不是系統規則單、當天 journal 的手寫內容也沒提到那一檔。這才是缺口；骨架是不是機械建的不算。"}


def main(argv: list[str]) -> int:
    if argv and argv[0] == "audit":
        get = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d  # noqa: E731
        frm = get("--since")
        if not frm:
            print(__doc__)
            return 1
        res = audit(frm, get("--to", today_et()))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 2 if res["no_reason"] or res["journal_missing"] else 0
    do_refresh = "--refresh" in argv
    days = [a for a in argv if not a.startswith("-")]
    day = days[0] if days else today_et()
    path = JOURNAL / f"{day}.md"
    if not path.exists():
        path.write_text(build(day), encoding="utf-8")
        print(f"已建立 journal 骨架：{path.name}（{len(fills_of(day, day))} 筆成交）")
        return 0
    if do_refresh:
        print(f"journal 已存在：{path.name}（成交段{'已更新' if refresh(path, day) else '是舊格式，不動'}）")
    else:
        print(f"journal 已存在：{path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
