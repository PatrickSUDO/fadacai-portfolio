"""2026-12-17 雙重審查修正的回歸測試（不連網、不碰真實資料檔）。"""
import fcntl
import json
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import account_metrics as am  # noqa: E402
import leftside_scan as ls  # noqa: E402
import position_guard as pg  # noqa: E402
import price_alerts as pa  # noqa: E402
import trade_ledger as tl  # noqa: E402


@pytest.fixture
def alerts(tmp_path, monkeypatch):
    (tmp_path / "briefing-out").mkdir()
    f = tmp_path / "alerts.json"
    f.write_text(json.dumps({"alerts": [{"id": "A", "symbol": "A", "type": "price_below", "level": 1, "note": "n"}]}))
    monkeypatch.setattr(pa, "ROOT", tmp_path)
    monkeypatch.setattr(pa, "ALERTS_FILE", f)
    monkeypatch.setattr(pa, "LOCK_WAIT_S", 0.6)
    monkeypatch.setattr(pa, "load_env", lambda: None)
    return f


def ids(f):
    return [a["id"] for a in json.loads(f.read_text())["alerts"]]


def test_remove_reports_failure_when_poller_holds_lock(alerts, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["price_alerts.py", "remove", "--id", "A"])
    with open(alerts.parent / "briefing-out" / ".price-alerts.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        assert pa.main() == 1
        assert ids(alerts) == ["A"]
    assert pa.main() == 0
    assert ids(alerts) == []


def test_poller_save_keeps_concurrent_changes(alerts):
    polled = pa.load_alerts()
    polled["alerts"][0]["last_fired"] = "2026-12-17"
    now = pa.load_alerts()
    now["alerts"].append({"id": "B", "symbol": "B"})
    pa.save_alerts(now)
    pa.save_fired_state(polled)
    out = {a["id"]: a for a in json.loads(alerts.read_text())["alerts"]}
    assert out["A"]["last_fired"] == "2026-12-17" and "B" in out


def test_forced_flag_stays_active():
    data = {"flags": []}
    kw = dict(ticker="AAA", slug="s", reason="r", deadline="2026-01-10")
    tl.open_flag(data, **kw)
    for _ in range(tl.FORCED_AFTER_DEFERRALS):
        tl.defer_flag(data, flag_id_="AAA:s", to="2026-01-20", reason="x")
    assert data["flags"][0]["status"] == "forced"
    assert tl.open_flag(data, **kw)["action"] == "already_open"
    assert tl.defer_flag(data, flag_id_="AAA:s", to="2026-02-01", reason="x")["action"] == "refused_forced"
    assert len(data["flags"]) == 1 and pg.open_flags(data, "AAA")


def test_weekend_mark_keeps_friday_move():
    s = [("2026-11-19", 100.0), ("2026-11-20", 100.0), ("2026-11-21", 93.0), ("2026-11-23", 93.0)]
    s = [(f"2026-11-{d:02d}", 100.0) for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18)] + s
    s += [(f"2026-11-{d}", 93.0) for d in (24, 25, 26, 27, 30)] + [(f"2026-12-{d:02d}", 93.0) for d in (1, 2, 3, 4)]
    m = am.equity_metrics(s)
    vol = next(v for k, v in m.items() if "vol" in k and isinstance(v, (int, float)))
    assert vol > 10 and not math.isnan(vol)


def test_leftside_outage_keeps_list(tmp_path, monkeypatch):
    pd = pytest.importorskip("pandas")
    yf = pytest.importorskip("yfinance")
    names = [f"T{c}" for c in "ABCDEFGHIJ"]   # isalpha
    files = {n: tmp_path / f"{n}.json" for n in ("UNI", "LIST", "LEDGER", "OUT")}
    files["UNI"].write_text(json.dumps({"tickers": {n: "x" for n in names}}))
    files["LIST"].write_text(json.dumps({"asof": "2026-01-01", "members": {n: {"scans": 1} for n in names}}))
    for k, v in files.items():
        monkeypatch.setattr(ls, k, v)
    idx = pd.bdate_range("2025-10-01", periods=300)
    px = pd.DataFrame({n: [100 - i * 0.15 for i in range(300)] for n in names} | {"SPY": [100.0] * 300}, index=idx)
    monkeypatch.setattr(yf, "download", lambda *a, **k: pd.concat({"Close": px}, axis=1))
    monkeypatch.setattr(ls, "_fund", lambda t: None)
    before = files["LIST"].read_text()
    rc = ls.cmd_scan(type("A", (), {"max_age_days": 0})())
    assert rc == 1 and files["LIST"].read_text() == before
