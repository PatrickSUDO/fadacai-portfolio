"""2026-12-29：journal 骨架／成交段刷新／缺理由稽核、手動單檢查、卡片接回的回歸測試（不連網、不碰真實資料檔）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal_stub as js  # noqa: E402
import manual_check as mc  # noqa: E402
import reentry_gate as rg  # noqa: E402

DAY = "2026-12-21"


def setup(tmp_path, monkeypatch, fills, orders=None):
    (tmp_path / "journal").mkdir()
    led = tmp_path / "ledger.jsonl"
    led.write_text("\n".join(json.dumps(f) for f in fills))
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"orders": orders or {}}))
    st = tmp_path / "state.json"
    st.write_text(json.dumps({"asof": DAY, "source": "t", "total_account_value": 1000, "cash": 10, "positions": [
        {"symbol": "FN", "bucket": "認列", "qty": 3, "unit_cost": 1, "last": 1, "weight_pct": 1, "unrealized_pct": 0, "drawdown_from_peak_pct": 0}]}))
    for k, v in (("JOURNAL", tmp_path / "journal"), ("LEDGER", led), ("REGISTRY", reg), ("STATE", st), ("_REFS", set())):
        monkeypatch.setattr(js, k, v)
    return tmp_path / "journal" / f"{DAY}.md"


def fill(sym, side="BOUGHT", qty=10, px=100.0, **kw):
    return {"date": DAY, "symbol": sym, "side": side, "qty": qty, "price": px, "notional": qty * px, **kw}


def test_stub_refresh_keeps_handwritten_and_masks_user_order_ids(tmp_path, monkeypatch):
    path = setup(tmp_path, monkeypatch, [])
    assert js.main([DAY]) == 0
    txt = path.read_text()
    assert "機械補檔" not in txt and "- 無成交" in txt and js.F_START in txt
    path.write_text(txt + "\n## 簡報補記\n- 手寫的一行\n")
    js.LEDGER.write_text("\n".join(json.dumps(f) for f in [
        fill("FN", origin="user", origin_evidence="order G00000-1935 not in plan", order_id="G00000-1935"),
        fill("CLS", "SOLD", 3, 50.25, order_id="G00000-1910")]))
    js.REGISTRY.write_text(json.dumps({"orders": {"G00000-1910": {"rule_ref": "R8", "rule_note": "梯級"}}}))
    assert js.main([DAY, "--refresh"]) == 0
    txt = path.read_text()
    assert "手寫的一行" in txt and "- 無成交" not in txt
    assert "單號末四碼 1935" in txt and "G00000-1935" not in txt          # 用戶單不留完整單號
    assert "| CLS | 賣 | 3 | 50.25 | 系統 | R8 梯級" in txt


def test_refresh_leaves_old_format_alone(tmp_path, monkeypatch):
    path = setup(tmp_path, monkeypatch, [fill("FN")])
    old = f"# {DAY}\n\n{js.OLD_BANNER}：…\n\n## 當日成交（trade-ledger）\n- 無成交\n\n## 決策項（待補）\n- （機械補檔：當日 briefing 見 x）\n"
    path.write_text(old)
    assert js.refresh(path, DAY) is False and path.read_text() == old


def test_audit_counts_only_non_system_fills_without_handwritten_reason(tmp_path, monkeypatch):
    path = setup(tmp_path, monkeypatch, [
        fill("FN", origin="user"), fill("NET", origin="user"), fill("CLS", "SOLD", origin="system"),
        fill("SEI", order_id="G1-0009"), fill("AVGO", qty=0.3, px=350.0, origin="user")],
        orders={"G1-0009": {"rule_ref": "R35"}})
    js.main([DAY])
    # FN 只出現在倉位快照（機械）→ 不算有理由；NET 在手寫段有提
    path.write_text(path.read_text() + f"\n{mc.JOURNAL_HEAD}\n- FN 買 10 股（事實，不是理由）\n\n## 用戶手動加碼\n- NET：反彈日順手加\n")
    res = js.audit(DAY, DAY)
    assert res["fills_checked"] == 4 and [g["symbol"] for g in res["no_reason"]] == ["FN"], res      # 零股 AVGO 不查
    path.write_text(path.read_text() + f"\n{mc.REASON_HEAD}\n- FN（你回覆）：倉位太少\n")
    assert js.audit(DAY, DAY)["no_reason"] == []


def test_fill_without_order_id_matches_registry(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, [])
    orders = {"G1-0001": {"symbol": "FORM", "transaction": "B", "filled": 8.0, "filled_on": DAY, "rule_ref": "R35"}}
    assert js.is_system(fill("FORM", qty=8.0, px=20.5), orders)
    assert not js.is_system(fill("FORM", qty=5.0, px=20.5), orders)
    assert not js.is_system(fill("FORM", qty=8.0, px=20.5, origin="user"), orders)


def test_manual_check_journal_append_and_reason(tmp_path, monkeypatch):
    path = setup(tmp_path, monkeypatch, [])
    monkeypatch.setattr(mc, "JOURNAL", tmp_path / "journal")
    monkeypatch.setattr(mc, "STATE", tmp_path / "mc.json")
    mc.journal_append(DAY, mc.JOURNAL_HEAD, ["- 第一筆"])
    path.write_text(path.read_text() + "\n## 後面的段落\n- x\n")
    mc.journal_append(DAY, mc.JOURNAL_HEAD, ["- 第二筆"])
    txt = path.read_text()
    assert txt.index("- 第一筆") < txt.index("- 第二筆") < txt.index("## 後面的段落") and txt.count(mc.JOURNAL_HEAD) == 1
    mc.jsave(mc.STATE, {"orders": {}, "notices": {"77": {"date": DAY, "tickers": ["FN", "AMD"]}}})
    assert mc.cmd_reason(type("A", (), {"mid": "77", "text": "強勢反彈\n倉位太少"})()) == 0
    assert "AMD、FN" not in path.read_text() and "FN、AMD" in path.read_text() and "強勢反彈 倉位太少" in path.read_text()
    assert mc.cmd_reason(type("A", (), {"mid": "78", "text": "x"})()) == 1


def test_selftests():
    assert mc.selftest(None) == 0
    assert rg.selftest(None) == 0


def test_refresh_moves_lines_written_inside_the_block(tmp_path, monkeypatch):
    path = setup(tmp_path, monkeypatch, [])
    js.main([DAY])
    txt = path.read_text().replace("- 無成交", "- 🆕 STRL 買 7 股（G00000-1915）：左側第一批")       # 模型把字寫進機械段
    path.write_text(txt)
    js.LEDGER.write_text(json.dumps(fill("STRL", qty=7, px=30.5)))
    assert js.refresh(path, DAY)
    out = path.read_text()
    block = out.split(js.F_START)[1].split(js.F_END)[0]
    assert "G00000-1915" not in block and "| STRL | 買 | 7 |" in block
    assert out.count("左側第一批") == 1 and out.index("左側第一批") > out.index(js.F_END)
    before = path.read_text()
    assert js.refresh(path, DAY) and path.read_text() == before                      # 再跑一次不重複搬


def test_handwritten_keeps_reasons_typed_into_old_generated_sections(tmp_path, monkeypatch):
    path = setup(tmp_path, monkeypatch, [fill("NET", origin="user"), fill("AMD", origin="user")])
    path.write_text(f"# {DAY}\n\n{js.OLD_BANNER}：…\n\n## 倉位快照（x）\n- 總值 **$1**\n| AMD | 認列 |\n\n"
                    "## 當日成交（trade-ledger）\n- 📈 NET 加碼 3 股：用戶手動，反彈日\n\n## 決策項（待補）\n- （機械補檔：當日 briefing 見 x）\n")
    assert [g["symbol"] for g in js.audit(DAY, DAY)["no_reason"]] == ["AMD"]         # 快照表裡的 AMD 不算、寫在舊成交段的 NET 算


def test_system_refs_ignore_journal(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, [])
    monkeypatch.setattr(js, "ROOT", tmp_path)
    monkeypatch.setattr(js, "_REFS", None)
    (tmp_path / "plan.md").write_text("R8 梯級 G00000-1910；另一張 `1911`")
    (tmp_path / "research").mkdir()
    (tmp_path / "research" / "reentry-gate-state.json").write_text(json.dumps({"tickers": {"X": {"auto_order": {"order_id": "G00000-1920"}}}}))
    (tmp_path / "research" / "auto-exec-log.jsonl").write_text(json.dumps({"order_id": "G00000-1930"}) + "\n" + json.dumps({"status": "shadow"}))
    (tmp_path / "journal" / f"{DAY}.md").write_text("NET 買 3 股（G00000-1917，用戶手動）")
    assert js.system_refs() == {"1910", "1911", "1920", "1930"}


def test_mask_matches_attribution_regex():
    r = fill("FN", origin="user", origin_evidence="單號G00000-1935股、另一張 `1936`")
    assert js.basis(r, {}) == "單號單號末四碼 1935股、另一張 單號末四碼 1936"


def test_parse_tickers_needs_prefix_or_known_name():
    import tg_flag_decisions as tg
    known = {"FN", "AMD"}
    assert tg.parse_tickers("FN", known) == ["FN"] and tg.parse_tickers("FN AMD FN", known) == ["FN", "AMD"]
    assert tg.parse_tickers("買 sitm, fn", known) == ["SITM", "FN"] and tg.parse_tickers("查MU", known) == ["MU"]
    for junk in ("OK", "AI", "GO GO GO", "buy now", "check this", "ok 收到", "hi", "...", "買進了嗎"):
        assert tg.parse_tickers(junk, known) == [], junk


def test_buy_card_not_voided_while_fund_card_open(tmp_path, monkeypatch):
    from datetime import date
    dec = tmp_path / "decisions.json"
    card = {"id": "entry-FN-20261208", "ticker": "FN", "status": "answered", "history": [],
            "answer": {"key": "buy", "label": "買起手倉 2 股 @10", "at": "2026-12-08T12:00:00-05:00"}}
    fund = {"id": "fund-fn-20261216", "ticker": "FN", "status": "answered", "history": [], "answer": {"key": "fund"}}
    monkeypatch.setattr(rg, "DECISIONS", dec)
    dec.write_text(json.dumps({"decisions": [card, fund]}))
    assert not any("作廢" in str(x.get("result")) for x in rg.apply_answers({"tickers": {}}, {}, date(2026, 12, 17), dry=True))
    dec.write_text(json.dumps({"decisions": [card, {**fund, "status": "done"}]}))
    assert any("作廢" in str(x.get("result")) for x in rg.apply_answers({"tickers": {}}, {}, date(2026, 12, 17), dry=True))
