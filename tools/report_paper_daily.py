from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# Support running directly: python3 tools/report_paper_daily.py
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.database import Database
from db.db_path import get_database_path
from utils.config_loader import get_bool_env, load_project_env


def _to_bool(value: str | bool | None, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _fmt_num(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}"


def _zh_bool(value: bool) -> str:
    return "是" if value else "否"


def _safe_json_loads(text: Any) -> dict[str, Any]:
    if not text:
        return {}
    try:
        obj = json.loads(str(text))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


@dataclass
class QueryWindow:
    start: datetime
    end: datetime

    @property
    def start_str(self) -> str:
        return self.start.strftime("%Y-%m-%d %H:%M:%S")

    @property
    def end_str(self) -> str:
        return self.end.strftime("%Y-%m-%d %H:%M:%S")


def _parse_window(args: argparse.Namespace) -> QueryWindow:
    if args.start and args.end:
        start = datetime.strptime(args.start, "%Y-%m-%d")
        end = datetime.strptime(args.end, "%Y-%m-%d")
        if end <= start:
            end = start + timedelta(days=1)
        return QueryWindow(start=start, end=end)

    if args.date:
        start = datetime.strptime(args.date, "%Y-%m-%d")
        end = start + timedelta(days=1)
        return QueryWindow(start=start, end=end)

    today = datetime.now().date()
    start = datetime(today.year, today.month, today.day)
    end = start + timedelta(days=1)
    return QueryWindow(start=start, end=end)


def _table_exists(db: Database, table: str) -> bool:
    row = db.query_one(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (table,),
    )
    return row is not None


def _table_columns(db: Database, table: str) -> set[str]:
    if not _table_exists(db, table):
        return set()
    rows = db.query_all(f"PRAGMA table_info({table})")
    return {str(r.get("name")) for r in rows if r.get("name")}


def _pick_order_table(db: Database) -> str | None:
    if _table_exists(db, "local_order"):
        return "local_order"
    if _table_exists(db, "trade_order"):
        return "trade_order"
    return None


def _build_time_where(col: str, w: QueryWindow) -> tuple[str, tuple[Any, ...]]:
    return f"{col} >= ? AND {col} < ?", (w.start_str, w.end_str)


def _query_signals(
    db: Database,
    w: QueryWindow,
    symbol: str | None,
    strategy_code: str | None,
) -> dict[str, Any]:
    if not _table_exists(db, "trade_signal"):
        return {
            "total": 0,
            "buy": 0,
            "sell": 0,
            "hold": 0,
            "by_symbol": {},
            "by_strategy": {},
            "latest": None,
        }

    where, params = _build_time_where("signal_time", w)
    clauses = [where]
    if symbol:
        clauses.append("symbol = ?")
        params += (symbol,)
    if strategy_code:
        clauses.append("strategy_code = ?")
        params += (strategy_code,)
    where_sql = " AND ".join(clauses)

    rows = db.query_all(
        f"SELECT * FROM trade_signal WHERE {where_sql} ORDER BY signal_time ASC, id ASC",
        params,
    )
    buy = sum(1 for r in rows if str(r.get("signal_type", "")).upper() == "BUY")
    sell = sum(1 for r in rows if str(r.get("signal_type", "")).upper() == "SELL")
    hold = sum(1 for r in rows if str(r.get("signal_type", "")).upper() == "HOLD")

    by_symbol: dict[str, int] = {}
    by_strategy: dict[str, int] = {}
    for r in rows:
        s = str(r.get("symbol", ""))
        c = str(r.get("strategy_code", ""))
        by_symbol[s] = by_symbol.get(s, 0) + 1
        by_strategy[c] = by_strategy.get(c, 0) + 1

    latest = rows[-1] if rows else None
    return {
        "total": len(rows),
        "buy": buy,
        "sell": sell,
        "hold": hold,
        "by_symbol": by_symbol,
        "by_strategy": by_strategy,
        "latest": latest,
    }


def _query_orders(
    db: Database,
    order_table: str | None,
    w: QueryWindow,
    symbol: str | None,
    strategy_code: str | None,
    interval: str | None,
    order_mode: str,
) -> dict[str, Any]:
    if not order_table:
        return {
            "table": None,
            "rows": [],
            "paper_order_count": 0,
            "filled_count": 0,
            "rejected_count": 0,
            "buy_count": 0,
            "sell_count": 0,
            "real_order_count": 0,
            "total_notional": 0.0,
            "avg_notional": 0.0,
            "exit_reason_counts": {},
            "take_profit_count": 0,
            "stop_loss_count": 0,
            "signal_reverse_count": 0,
            "end_of_data_count": 0,
            "risk_rejected_count": 0,
            "hold_signal_count": 0,
            "other_exit_count": 0,
            "net_pnl": None,
            "fee": None,
            "win_rate": None,
            "profit_factor": None,
        }

    cols = _table_columns(db, order_table)
    time_col = "created_at" if "created_at" in cols else "updated_at"
    where, params = _build_time_where(time_col, w)
    clauses = [where]

    if symbol and "symbol" in cols:
        clauses.append("symbol = ?")
        params += (symbol,)
    if strategy_code and "strategy_code" in cols:
        clauses.append("strategy_code = ?")
        params += (strategy_code,)

    where_sql = " AND ".join(clauses)
    rows = db.query_all(f"SELECT * FROM {order_table} WHERE {where_sql} ORDER BY {time_col} ASC, id ASC", params)

    if interval and "interval" in cols:
        rows = [r for r in rows if str(r.get("interval", "")) == interval]

    buy_count = sum(1 for r in rows if str(r.get("side", "")).upper() == "BUY")
    sell_count = sum(1 for r in rows if str(r.get("side", "")).upper() == "SELL")
    filled_count = sum(1 for r in rows if str(r.get("status", "")).upper() in {"FILLED", "PAPER_FILLED"})
    rejected_count = sum(1 for r in rows if str(r.get("status", "")).upper() in {"REJECTED", "FAILED"})

    real_order_count = 0
    for r in rows:
        is_real = False
        if "order_mode" in cols and str(r.get("order_mode", "")).lower() == "live":
            is_real = True
        if "is_real_order" in cols and int(_to_float(r.get("is_real_order"), 0)) == 1:
            is_real = True
        exch = str(r.get("exchange_order_id", "")).strip()
        if exch and exch not in {"0", "None", "null"}:
            is_real = True
        if is_real:
            real_order_count += 1

    paper_order_count = len(rows)
    if "order_mode" in cols:
        paper_order_count = sum(1 for r in rows if str(r.get("order_mode", "")).lower() == order_mode)

    total_notional = 0.0
    for r in rows:
        if "notional" in cols and r.get("notional") is not None:
            n = _to_float(r.get("notional"), 0.0)
        else:
            qty = _to_float(r.get("quantity"), 0.0)
            price = _to_float(r.get("avg_fill_price"), 0.0)
            if price <= 0:
                price = _to_float(r.get("price"), 0.0)
            n = qty * price
        total_notional += n
    avg_notional = total_notional / len(rows) if rows else 0.0

    exit_reason_counts: dict[str, int] = {}
    for r in rows:
        reason = ""
        if "exit_reason" in cols:
            reason = str(r.get("exit_reason", "")).strip().lower()
        if not reason and "extra_json" in cols:
            detail = _safe_json_loads(r.get("extra_json"))
            reason = str(detail.get("exit_reason", "")).strip().lower()
        if reason:
            exit_reason_counts[reason] = exit_reason_counts.get(reason, 0) + 1

    take_profit_count = exit_reason_counts.get("take_profit", 0)
    stop_loss_count = exit_reason_counts.get("stop_loss", 0)
    signal_reverse_count = exit_reason_counts.get("signal_reverse", 0)
    end_of_data_count = exit_reason_counts.get("end_of_data", 0)
    risk_rejected_count = exit_reason_counts.get("risk_rejected", 0)
    hold_signal_count = exit_reason_counts.get("hold_signal", 0)
    known = {
        "take_profit",
        "stop_loss",
        "signal_reverse",
        "end_of_data",
        "risk_rejected",
        "hold_signal",
    }
    other_exit_count = sum(c for k, c in exit_reason_counts.items() if k not in known)

    pnl_fields = [f for f in ["net_pnl", "realized_pnl"] if f in cols]
    fee_field = "fee" if "fee" in cols else None

    net_pnl = None
    fee = None
    win_rate = None
    profit_factor = None
    if pnl_fields:
        pnl_values = [_to_float(r.get(pnl_fields[0]), 0.0) for r in rows]
        net_pnl = sum(pnl_values)
        wins = [p for p in pnl_values if p > 0]
        losses = [p for p in pnl_values if p < 0]
        closed = [p for p in pnl_values if p != 0]
        win_rate = (len(wins) / len(closed) * 100.0) if closed else 0.0
        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))
        profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (999.0 if gross_profit > 0 else 0.0)
    if fee_field:
        fee = sum(_to_float(r.get(fee_field), 0.0) for r in rows)

    return {
        "table": order_table,
        "rows": rows,
        "paper_order_count": paper_order_count,
        "filled_count": filled_count,
        "rejected_count": rejected_count,
        "buy_count": buy_count,
        "sell_count": sell_count,
        "real_order_count": real_order_count,
        "total_notional": total_notional,
        "avg_notional": avg_notional,
        "exit_reason_counts": exit_reason_counts,
        "take_profit_count": take_profit_count,
        "stop_loss_count": stop_loss_count,
        "signal_reverse_count": signal_reverse_count,
        "end_of_data_count": end_of_data_count,
        "risk_rejected_count": risk_rejected_count,
        "hold_signal_count": hold_signal_count,
        "other_exit_count": other_exit_count,
        "net_pnl": net_pnl,
        "fee": fee,
        "win_rate": win_rate,
        "profit_factor": profit_factor,
    }


def _query_positions(db: Database, symbol: str | None) -> dict[str, Any]:
    if not _table_exists(db, "position"):
        return {"open_count": 0, "open_rows": []}

    rows = db.query_all("SELECT * FROM position WHERE status='OPEN' ORDER BY updated_at DESC, id DESC")
    if symbol:
        rows = [r for r in rows if str(r.get("symbol", "")) == symbol]

    return {
        "open_count": len(rows),
        "open_rows": rows,
    }


def _query_risk(db: Database, w: QueryWindow, symbol: str | None, strategy_code: str | None) -> dict[str, Any]:
    if not _table_exists(db, "risk_event"):
        return {
            "total": 0,
            "rejected": 0,
            "reason_counts": {},
            "cooldown_blocked": 0,
            "real_trading_risk": False,
        }

    where, params = _build_time_where("create_time", w)
    clauses = [where]
    if symbol:
        clauses.append("symbol = ?")
        params += (symbol,)
    if strategy_code:
        clauses.append("strategy_code = ?")
        params += (strategy_code,)
    rows = db.query_all(f"SELECT * FROM risk_event WHERE {' AND '.join(clauses)} ORDER BY create_time DESC", params)

    rejected = sum(1 for r in rows if int(_to_float(r.get("allowed"), 0)) == 0)
    reason_counts: dict[str, int] = {}
    for r in rows:
        reason = str(r.get("reason", "")).strip() or "unknown"
        reason_counts[reason] = reason_counts.get(reason, 0) + 1

    cooldown_blocked = sum(c for k, c in reason_counts.items() if "cooldown" in k.lower())
    risk_keys = [
        "live_guard",
        "real_order",
        "binance_live",
        "enable_live_trading",
    ]
    real_trading_risk = any(any(k in key.lower() for k in risk_keys) for key in reason_counts)

    top5 = dict(sorted(reason_counts.items(), key=lambda kv: kv[1], reverse=True)[:5])
    return {
        "total": len(rows),
        "rejected": rejected,
        "reason_counts": reason_counts,
        "reason_top5": top5,
        "cooldown_blocked": cooldown_blocked,
        "real_trading_risk": real_trading_risk,
    }


def _query_strategy(db: Database, symbol: str | None, interval: str | None, strategy_code: str | None) -> dict[str, Any]:
    if not _table_exists(db, "strategy_config"):
        return {"active": None, "paper_enabled": []}

    clauses = ["status='paper_enabled'"]
    params: tuple[Any, ...] = ()
    if symbol:
        clauses.append("symbol = ?")
        params += (symbol,)
    if interval:
        clauses.append("interval = ?")
        params += (interval,)
    if strategy_code:
        clauses.append("strategy_code = ?")
        params += (strategy_code,)

    rows = db.query_all(
        f"SELECT * FROM strategy_config WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, id DESC",
        params,
    )

    active = rows[0] if rows else None
    if not active and strategy_code:
        # fallback candidate for observe mode
        c_clauses = ["status IN ('candidate','paper_enabled')", "strategy_code=?"]
        c_params: tuple[Any, ...] = (strategy_code,)
        if symbol:
            c_clauses.append("symbol=?")
            c_params += (symbol,)
        if interval:
            c_clauses.append("interval=?")
            c_params += (interval,)
        fallback = db.query_all(
            f"SELECT * FROM strategy_config WHERE {' AND '.join(c_clauses)} ORDER BY CASE status WHEN 'paper_enabled' THEN 0 ELSE 1 END, updated_at DESC LIMIT 1",
            c_params,
        )
        active = fallback[0] if fallback else None

    eval_row = None
    if active and _table_exists(db, "strategy_evaluation"):
        eval_row = db.query_one(
            """
            SELECT * FROM strategy_evaluation
            WHERE param_hash = ?
            ORDER BY create_time DESC, id DESC
            LIMIT 1
            """,
            (active.get("param_hash", ""),),
        )

    return {"active": active, "paper_enabled": rows, "evaluation": eval_row}


def _derive_evaluation_text(data: dict[str, Any]) -> str:
    orders = data["orders"]
    signals = data["signals"]
    risk = data["risk"]

    if orders["real_order_count"] > 0:
        return "今日出现真实下单风险，必须立即停止。"
    if orders["paper_order_count"] == 0 and signals["total"] == 0:
        return "今日暂无模拟交易，仅完成状态检查。"
    if orders["paper_order_count"] == 0:
        return "今日无交易，仅信号观察。"
    if orders["stop_loss_count"] > orders["take_profit_count"] and orders["stop_loss_count"] >= 2:
        return "今日止损偏多，建议谨慎观察。"
    if risk["rejected"] >= 3:
        return "今日风控频繁拦截，建议检查参数。"
    if orders["paper_order_count"] > 0:
        return "今日有模拟交易，继续观察。"
    return "今日数据不足，暂不评价。"


def _render_console(report: dict[str, Any]) -> str:
    s = report["signals"]
    o = report["orders"]
    p = report["positions"]
    r = report["risk"]
    st = report["strategy"]
    active = st.get("active") or {}
    latest = s.get("latest") or {}

    lines: list[str] = []
    lines.append("=" * 60)
    lines.append(f"  Paper 模拟盘日报 | {report['symbol_display']} | {report['interval_display']}")
    lines.append("=" * 60)
    lines.append(f"报告日期：{report['report_date']}")
    lines.append(f"统计区间：{report['window'].start_str} ~ {report['window'].end_str}")
    lines.append("运行模式：模拟盘")
    lines.append("真实下单：否")
    lines.append("")
    lines.append(f"策略：{active.get('strategy_code', report['strategy_code_display'])}")
    lines.append(f"策略版本：{active.get('strategy_version', 'N/A')}")
    lines.append(f"参数来源：{active.get('source', 'N/A')}")
    lines.append(f"参数状态：{active.get('status', 'N/A')}")
    lines.append(f"param_hash：{active.get('param_hash', 'N/A')}")
    lines.append("")
    lines.append("【信号统计】")
    lines.append(f"总信号数：{s['total']}")
    lines.append(f"买入信号：{s['buy']}")
    lines.append(f"卖出信号：{s['sell']}")
    lines.append(f"观望信号：{s['hold']}")
    lines.append(f"有效交易信号：{s['buy'] + s['sell']}")
    hold_ratio = (s['hold'] / s['total'] * 100.0) if s['total'] else 0.0
    lines.append(f"HOLD占比：{_fmt_num(hold_ratio)}%")
    if latest:
        lines.append(f"最近信号：{latest.get('signal_type', '')} @ {latest.get('signal_price', '')} ({latest.get('signal_time', '')})")
    lines.append("")
    lines.append("【订单统计】")
    lines.append(f"paper订单数：{o['paper_order_count']}")
    lines.append(f"成交订单数：{o['filled_count']}")
    lines.append(f"拒绝订单数：{o['rejected_count']}")
    lines.append(f"真实下单数量：{o['real_order_count']}")
    lines.append(f"总名义价值：{_fmt_num(o['total_notional'])} USDT")
    lines.append(f"平均名义价值：{_fmt_num(o['avg_notional'])} USDT")
    lines.append("")
    lines.append("【出场统计】")
    lines.append(f"止盈次数：{o['take_profit_count']}")
    lines.append(f"止损次数：{o['stop_loss_count']}")
    lines.append(f"信号反转平仓次数：{o['signal_reverse_count']}")
    lines.append(f"数据末尾平仓次数：{o['end_of_data_count']}")
    lines.append(f"其他平仓次数：{o['other_exit_count']}")
    rr = (o['take_profit_count'] / o['stop_loss_count']) if o['stop_loss_count'] > 0 else None
    lines.append(f"止盈/止损比：{_fmt_num(rr) if rr is not None else 'N/A'}")
    lines.append("")
    lines.append("【收益统计】")
    if o["net_pnl"] is None:
        lines.append("暂无已完成交易收益数据")
    else:
        lines.append(f"模拟净收益：{_fmt_num(o['net_pnl'])}")
        lines.append(f"胜率：{_fmt_num(o['win_rate'])}%")
        lines.append(f"Profit Factor：{_fmt_num(o['profit_factor'])}")
        if o["fee"] is not None:
            lines.append(f"手续费：{_fmt_num(o['fee'])}")
    lines.append("")
    lines.append("【持仓统计】")
    lines.append(f"当前持仓数量：{p['open_count']}")
    if p["open_rows"]:
        row = p["open_rows"][0]
        lines.append(f"交易对：{row.get('symbol', '')}")
        lines.append(f"方向：{row.get('position_side', '')}")
        lines.append(f"数量：{row.get('quantity', '')}")
        lines.append(f"入场价格：{row.get('avg_price', '')}")
        unreal = row.get("unrealized_pnl")
        lines.append(f"未实现盈亏：{unreal if unreal is not None else '暂无'}")
    else:
        lines.append("暂无持仓")
    lines.append("")
    lines.append("【冷却与风控】")
    lines.append(f"冷却拦截次数：{r['cooldown_blocked']}")
    lines.append(f"风控拒绝次数：{r['rejected']}")
    if r.get("reason_top5"):
        top = "，".join([f"{k}:{v}" for k, v in r["reason_top5"].items()])
        lines.append(f"风控原因Top5：{top}")
    lines.append(f"真实下单风险：{_zh_bool(report['real_trading_risk'])}")
    lines.append("")
    lines.append("【策略评价】")
    lines.append(report["evaluation"])

    if report["real_trading_risk"]:
        lines.append("")
        lines.append("【严重警告】")
        lines.append("检测到可能的真实下单记录，请立即停止程序并人工检查。")

    lines.append("=" * 60)
    return "\n".join(lines)


def _render_markdown(report: dict[str, Any]) -> str:
    s = report["signals"]
    o = report["orders"]
    p = report["positions"]
    r = report["risk"]
    st = report["strategy"]
    active = st.get("active") or {}

    lines = [
        f"# Paper 模拟盘日报 - {report['report_date']}",
        "",
        f"- 运行模式：模拟盘",
        f"- 真实下单：否",
        f"- 交易对：{report['symbol_display']}",
        f"- 周期：{report['interval_display']}",
        f"- 统计区间：{report['window'].start_str} ~ {report['window'].end_str}",
        "",
        "## 策略信息",
        f"- strategy_code: {active.get('strategy_code', report['strategy_code_display'])}",
        f"- strategy_version: {active.get('strategy_version', 'N/A')}",
        f"- source: {active.get('source', 'N/A')}",
        f"- status: {active.get('status', 'N/A')}",
        f"- param_hash: {active.get('param_hash', 'N/A')}",
        f"- take_profit_pct: {active.get('take_profit_pct', 'N/A')}",
        f"- stop_loss_pct: {active.get('stop_loss_pct', 'N/A')}",
        f"- cooldown_bars_after_stop_loss: {active.get('cooldown_bars_after_stop_loss', 'N/A')}",
        f"- max_consecutive_stop_losses: {active.get('max_consecutive_stop_losses', 'N/A')}",
        f"- cooldown_bars_after_consecutive_stop_losses: {active.get('cooldown_bars_after_consecutive_stop_losses', 'N/A')}",
        "",
        "## 信号统计",
        f"- total: {s['total']}",
        f"- buy: {s['buy']}",
        f"- sell: {s['sell']}",
        f"- hold: {s['hold']}",
        "",
        "## 订单统计",
        f"- paper_order_count: {o['paper_order_count']}",
        f"- filled_order_count: {o['filled_count']}",
        f"- rejected_order_count: {o['rejected_count']}",
        f"- real_order_count: {o['real_order_count']}",
        f"- total_notional: {_fmt_num(o['total_notional'])}",
        f"- avg_notional: {_fmt_num(o['avg_notional'])}",
        "",
        "## 持仓统计",
        f"- current_position_count: {p['open_count']}",
        "",
        "## 风控统计",
        f"- risk_event_total: {r['total']}",
        f"- risk_rejected_count: {r['rejected']}",
        f"- cooldown_blocked_count: {r['cooldown_blocked']}",
        f"- real_trading_risk: {_zh_bool(report['real_trading_risk'])}",
        "",
        "## 策略评价",
        report["evaluation"],
        "",
        "---",
        "模拟盘结果不代表未来实盘收益，不能作为直接实盘依据。",
    ]
    return "\n".join(lines)


def _write_markdown(report: dict[str, Any]) -> Path:
    reports_dir = Path("reports")
    reports_dir.mkdir(parents=True, exist_ok=True)
    date_str = report["window"].start.strftime("%Y%m%d")
    if report["symbol_filter"]:
        name = f"paper_daily_{report['symbol_filter']}_{report['interval_display']}_{date_str}.md"
    else:
        name = f"paper_daily_{date_str}.md"
    path = reports_dir / name
    path.write_text(_render_markdown(report), encoding="utf-8")
    return path


def _write_csv_summary(report: dict[str, Any]) -> Path:
    reports_dir = Path("reports")
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / "paper_daily_summary.csv"
    exists = path.exists()

    s = report["signals"]
    o = report["orders"]
    p = report["positions"]
    r = report["risk"]
    st = report["strategy"]
    active = st.get("active") or {}

    row = {
        "date": report["report_date"],
        "start_time": report["window"].start_str,
        "end_time": report["window"].end_str,
        "order_mode": report["order_mode"],
        "symbol": report["symbol_display"],
        "interval": report["interval_display"],
        "strategy_code": active.get("strategy_code", report["strategy_code_display"]),
        "strategy_version": active.get("strategy_version", ""),
        "param_hash": active.get("param_hash", ""),
        "signal_total": s["total"],
        "signal_buy": s["buy"],
        "signal_sell": s["sell"],
        "signal_hold": s["hold"],
        "paper_order_count": o["paper_order_count"],
        "filled_order_count": o["filled_count"],
        "rejected_order_count": o["rejected_count"],
        "real_order_count": o["real_order_count"],
        "take_profit_count": o["take_profit_count"],
        "stop_loss_count": o["stop_loss_count"],
        "signal_reverse_count": o["signal_reverse_count"],
        "net_pnl": "" if o["net_pnl"] is None else o["net_pnl"],
        "win_rate": "" if o["win_rate"] is None else o["win_rate"],
        "profit_factor": "" if o["profit_factor"] is None else o["profit_factor"],
        "current_position_count": p["open_count"],
        "risk_rejected_count": r["rejected"],
        "cooldown_blocked_count": r["cooldown_blocked"],
        "real_trading_risk": int(report["real_trading_risk"]),
        "evaluation": report["evaluation"],
    }

    fieldnames = list(row.keys())
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not exists:
            writer.writeheader()
        writer.writerow(row)
    return path


def _build_telegram_text(report: dict[str, Any]) -> str:
    s = report["signals"]
    o = report["orders"]
    p = report["positions"]
    st = report["strategy"]
    active = st.get("active") or {}

    net_pnl = "暂无" if o["net_pnl"] is None else _fmt_num(o["net_pnl"])
    return (
        "【Paper模拟盘日报】\n"
        f"日期：{report['report_date']}\n"
        f"交易对：{report['symbol_display']}\n"
        f"周期：{report['interval_display']}\n"
        f"策略：{active.get('strategy_code', report['strategy_code_display'])}\n"
        f"策略版本：{active.get('strategy_version', 'N/A')}\n"
        "真实下单：否\n\n"
        f"信号：买入 {s['buy']} / 卖出 {s['sell']} / 观望 {s['hold']}\n"
        f"paper订单：{o['paper_order_count']}\n"
        f"当前持仓：{p['open_count']}\n"
        f"止盈/止损：{o['take_profit_count']} / {o['stop_loss_count']}\n"
        f"风控拒绝：{report['risk']['rejected']}\n"
        f"模拟净收益：{net_pnl}\n"
        f"策略评价：{report['evaluation']}\n\n"
        "说明：模拟盘结果不代表未来实盘收益。"
    )


def _send_telegram_if_needed(report: dict[str, Any], send_tg: bool) -> bool:
    if not send_tg:
        return False
    if not get_bool_env("TG_ENABLED", False):
        return False
    try:
        from utils.telegram_notifier import TelegramNotifier

        notifier = TelegramNotifier()
        return bool(notifier.send_text(_build_telegram_text(report)))
    except Exception:
        # Telegram failure must not break report job
        print("[WARN] Telegram 发送失败，已忽略。")
        return False


def build_report(args: argparse.Namespace) -> dict[str, Any]:
    load_project_env()

    db_path = args.db or get_database_path()
    db_file = Path(db_path)
    if not db_file.exists():
        raise FileNotFoundError(f"数据库文件不存在：{db_file}")

    db = Database(db_path=db_file)
    window = _parse_window(args)

    symbol = args.symbol.strip().upper() if args.symbol else None
    interval = args.interval.strip() if args.interval else None
    strategy_code = args.strategy_code.strip() if args.strategy_code else None
    order_mode = (args.order_mode or "paper").strip().lower()

    order_table = _pick_order_table(db)
    signals = _query_signals(db, window, symbol, strategy_code)
    orders = _query_orders(db, order_table, window, symbol, strategy_code, interval, order_mode)
    positions = _query_positions(db, symbol)
    risk = _query_risk(db, window, symbol, strategy_code)
    strategy = _query_strategy(db, symbol, interval, strategy_code)

    real_trading_risk = bool(orders["real_order_count"] > 0 or risk["real_trading_risk"])

    report: dict[str, Any] = {
        "db_path": str(db_file),
        "window": window,
        "report_date": window.start.strftime("%Y-%m-%d"),
        "order_mode": order_mode,
        "symbol_filter": symbol,
        "interval_filter": interval,
        "strategy_code_filter": strategy_code,
        "symbol_display": symbol or "ALL",
        "interval_display": interval or "ALL",
        "strategy_code_display": strategy_code or "ALL",
        "signals": signals,
        "orders": orders,
        "positions": positions,
        "risk": risk,
        "strategy": strategy,
        "real_trading_risk": real_trading_risk,
    }
    report["evaluation"] = _derive_evaluation_text(report)
    return report


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="生成 paper 模拟盘中文日报")
    p.add_argument("--date", default="", help="单日，如 2026-04-28")
    p.add_argument("--start", default="", help="起始日期 YYYY-MM-DD")
    p.add_argument("--end", default="", help="结束日期 YYYY-MM-DD（开区间）")
    p.add_argument("--symbol", default="", help="交易对，如 ETHUSDT")
    p.add_argument("--interval", default="", help="周期，如 1h")
    p.add_argument("--strategy_code", default="", help="策略代码")
    p.add_argument("--order_mode", default="paper", help="模式，默认 paper")
    p.add_argument("--db", default="", help="数据库路径")
    p.add_argument("--export_md", default="true", help="是否导出 Markdown")
    p.add_argument("--export_csv", default="true", help="是否导出 CSV")
    p.add_argument("--send_tg", default="false", help="是否发送 Telegram")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    export_md = _to_bool(args.export_md, True)
    export_csv = _to_bool(args.export_csv, True)
    send_tg = _to_bool(args.send_tg, False)

    try:
        report = build_report(args)
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}")
        return 1
    except Exception as exc:
        print(f"[ERROR] 生成日报失败：{exc}")
        return 1

    print(f"当前数据库：{report['db_path']}")
    print(_render_console(report))

    md_path = None
    csv_path = None
    if export_md:
        md_path = _write_markdown(report)
        print(f"Markdown 报告：{md_path}")
    if export_csv:
        csv_path = _write_csv_summary(report)
        print(f"CSV 汇总：{csv_path}")

    tg_sent = _send_telegram_if_needed(report, send_tg)
    if send_tg:
        print(f"Telegram 已发送：{_zh_bool(tg_sent)}")

    if report["real_trading_risk"]:
        print("[CRITICAL] 检测到可能的真实下单记录，请立即停止程序并人工检查。")

    # keep for tests / callers
    report["md_path"] = str(md_path) if md_path else ""
    report["csv_path"] = str(csv_path) if csv_path else ""
    report["telegram_sent"] = tg_sent
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
