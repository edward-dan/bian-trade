from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.database import Database
from db.db_path import get_database_path
from tools import report_paper_daily as daily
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


def _to_int(value: Any, default: int = 0) -> int:
    try:
        if value is None:
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _fmt(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}"


def _zh_bool(v: bool) -> str:
    return "是" if v else "否"


@dataclass
class PeriodWindow:
    start: date
    end: date  # inclusive

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def start_str(self) -> str:
        return self.start.strftime("%Y-%m-%d")

    @property
    def end_str(self) -> str:
        return self.end.strftime("%Y-%m-%d")


def _parse_window(start: str, end: str) -> PeriodWindow:
    s = datetime.strptime(start, "%Y-%m-%d").date()
    e = datetime.strptime(end, "%Y-%m-%d").date()
    if e < s:
        s, e = e, s
    return PeriodWindow(start=s, end=e)


def _daterange(window: PeriodWindow) -> list[date]:
    out: list[date] = []
    d = window.start
    while d <= window.end:
        out.append(d)
        d += timedelta(days=1)
    return out


def _safe_get(dct: dict[str, Any], key: str, default: Any = 0) -> Any:
    return dct.get(key, default)


def _empty_summary(window: PeriodWindow, symbol: str | None, interval: str | None, strategy_code: str | None, order_mode: str, db_path: str) -> dict[str, Any]:
    return {
        "window": window,
        "days": window.days,
        "db_path": db_path,
        "order_mode": order_mode,
        "symbol": symbol or "ALL",
        "interval": interval or "ALL",
        "strategy_code": strategy_code or "ALL",
        "strategy_version": "N/A",
        "param_hash": "",
        "source": "",
        "status": "",
        "signal_total": 0,
        "signal_buy": 0,
        "signal_sell": 0,
        "signal_hold": 0,
        "effective_signal_count": 0,
        "paper_order_count": 0,
        "filled_order_count": 0,
        "rejected_order_count": 0,
        "buy_order_count": 0,
        "sell_order_count": 0,
        "real_order_count": 0,
        "total_notional": 0.0,
        "avg_notional": 0.0,
        "take_profit_count": 0,
        "stop_loss_count": 0,
        "signal_reverse_count": 0,
        "end_of_data_count": 0,
        "other_exit_count": 0,
        "stop_take_ratio": None,
        "net_pnl": None,
        "win_rate": None,
        "profit_factor": None,
        "risk_rejected_count": 0,
        "cooldown_blocked_count": 0,
        "risk_reason_top5": {},
        "real_trading_risk": False,
        "real_trading_risk_days": 0,
        "current_position_count": 0,
        "current_position": None,
        "walk_forward_avg_pf": None,
        "walk_forward_avg_return_pct": None,
        "walk_forward_avg_drawdown_pct": None,
        "negative_test_window_ratio": None,
        "evaluation": "当前统计区间暂无足够 paper 数据，继续观察。",
        "recommendation": "数据不足，继续观察",
    }


def _load_from_daily_csv(path: Path, window: PeriodWindow, symbol: str | None, interval: str | None, strategy_code: str | None, order_mode: str) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            d = row.get("date", "")
            try:
                dd = datetime.strptime(d, "%Y-%m-%d").date()
            except Exception:
                continue
            if dd < window.start or dd > window.end:
                continue
            if order_mode and str(row.get("order_mode", "")).lower() != order_mode.lower():
                continue
            if symbol and str(row.get("symbol", "")).upper() != symbol:
                continue
            if interval and str(row.get("interval", "")) != interval:
                continue
            if strategy_code and str(row.get("strategy_code", "")) != strategy_code:
                continue
            rows.append(row)
    return rows


def _aggregate_csv_rows(rows: list[dict[str, Any]], summary: dict[str, Any]) -> dict[str, Any]:
    if not rows:
        return summary

    for row in rows:
        summary["signal_total"] += _to_int(row.get("signal_total"))
        summary["signal_buy"] += _to_int(row.get("signal_buy"))
        summary["signal_sell"] += _to_int(row.get("signal_sell"))
        summary["signal_hold"] += _to_int(row.get("signal_hold"))
        summary["paper_order_count"] += _to_int(row.get("paper_order_count"))
        summary["filled_order_count"] += _to_int(row.get("filled_order_count"))
        summary["rejected_order_count"] += _to_int(row.get("rejected_order_count"))
        summary["real_order_count"] += _to_int(row.get("real_order_count"))
        summary["take_profit_count"] += _to_int(row.get("take_profit_count"))
        summary["stop_loss_count"] += _to_int(row.get("stop_loss_count"))
        summary["signal_reverse_count"] += _to_int(row.get("signal_reverse_count"))
        summary["risk_rejected_count"] += _to_int(row.get("risk_rejected_count"))
        summary["cooldown_blocked_count"] += _to_int(row.get("cooldown_blocked_count"))
        summary["real_trading_risk"] = summary["real_trading_risk"] or (_to_int(row.get("real_trading_risk")) > 0)
        summary["total_notional"] += _to_float(row.get("total_notional"))

        net = row.get("net_pnl")
        if net not in {None, ""}:
            if summary["net_pnl"] is None:
                summary["net_pnl"] = 0.0
            summary["net_pnl"] += _to_float(net)

    summary["effective_signal_count"] = summary["signal_buy"] + summary["signal_sell"]
    summary["avg_notional"] = summary["total_notional"] / summary["paper_order_count"] if summary["paper_order_count"] > 0 else 0.0
    summary["real_trading_risk_days"] = sum(1 for r in rows if _to_int(r.get("real_trading_risk")) > 0)
    return summary


def _aggregate_from_db(window: PeriodWindow, db_path: str, symbol: str | None, interval: str | None, strategy_code: str | None, order_mode: str, summary: dict[str, Any]) -> dict[str, Any]:
    # fall back to daily rollup via existing daily report logic to maximize compatibility
    day_rows: list[dict[str, Any]] = []
    for d in _daterange(window):
        args = argparse.Namespace(
            date=d.strftime("%Y-%m-%d"),
            start="",
            end="",
            symbol=symbol or "",
            interval=interval or "",
            strategy_code=strategy_code or "",
            order_mode=order_mode,
            db=db_path,
            export_md="false",
            export_csv="false",
            send_tg="false",
        )
        rep = daily.build_report(args)
        day_rows.append({
            "signal_total": rep["signals"]["total"],
            "signal_buy": rep["signals"]["buy"],
            "signal_sell": rep["signals"]["sell"],
            "signal_hold": rep["signals"]["hold"],
            "paper_order_count": rep["orders"]["paper_order_count"],
            "filled_order_count": rep["orders"]["filled_count"],
            "rejected_order_count": rep["orders"]["rejected_count"],
            "real_order_count": rep["orders"]["real_order_count"],
            "take_profit_count": rep["orders"]["take_profit_count"],
            "stop_loss_count": rep["orders"]["stop_loss_count"],
            "signal_reverse_count": rep["orders"]["signal_reverse_count"],
            "risk_rejected_count": rep["risk"]["rejected"],
            "cooldown_blocked_count": rep["risk"]["cooldown_blocked"],
            "real_trading_risk": int(rep["real_trading_risk"]),
            "total_notional": rep["orders"]["total_notional"],
            "net_pnl": rep["orders"].get("net_pnl", ""),
        })

        if rep["strategy"].get("active"):
            active = rep["strategy"]["active"]
            summary["strategy_version"] = active.get("strategy_version", summary["strategy_version"])
            summary["param_hash"] = active.get("param_hash", summary["param_hash"])
            summary["source"] = active.get("source", summary["source"])
            summary["status"] = active.get("status", summary["status"])

        if rep["positions"].get("open_rows"):
            summary["current_position"] = rep["positions"]["open_rows"][0]
            summary["current_position_count"] = rep["positions"]["open_count"]

    return _aggregate_csv_rows(day_rows, summary)


def _load_strategy_info(db: Database, symbol: str | None, interval: str | None, strategy_code: str | None, summary: dict[str, Any]) -> None:
    if not daily._table_exists(db, "strategy_config"):
        return
    if strategy_code:
        clauses = ["strategy_code=?", "status='paper_enabled'"]
        params: tuple[Any, ...] = (strategy_code,)
        if symbol:
            clauses.append("symbol=?")
            params += (symbol,)
        if interval:
            clauses.append("interval=?")
            params += (interval,)
        row = db.query_one(f"SELECT * FROM strategy_config WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC LIMIT 1", params)
        if row:
            summary["strategy_version"] = row.get("strategy_version", summary["strategy_version"])
            summary["param_hash"] = row.get("param_hash", summary["param_hash"])
            summary["source"] = row.get("source", summary["source"])
            summary["status"] = row.get("status", summary["status"])


def _load_walk_forward_metrics(db: Database, summary: dict[str, Any], symbol: str | None, interval: str | None, strategy_code: str | None) -> None:
    if not daily._table_exists(db, "strategy_evaluation"):
        return
    if not summary.get("param_hash"):
        return
    row = db.query_one(
        """
        SELECT *
        FROM strategy_evaluation
        WHERE param_hash = ? AND evaluation_type='walk_forward'
        ORDER BY create_time DESC, id DESC
        LIMIT 1
        """,
        (summary["param_hash"],),
    )
    if not row:
        return

    summary["walk_forward_avg_pf"] = _to_float(row.get("avg_test_profit_factor", row.get("profit_factor")), None)
    summary["walk_forward_avg_return_pct"] = _to_float(row.get("avg_test_return_pct", row.get("total_return_pct")), None)
    summary["walk_forward_avg_drawdown_pct"] = _to_float(row.get("avg_test_max_drawdown_pct", row.get("max_drawdown_pct")), None)
    summary["negative_test_window_ratio"] = _to_float(row.get("negative_test_window_ratio"), None)


def _finalize_summary(summary: dict[str, Any]) -> dict[str, Any]:
    total = summary["signal_total"]
    hold_ratio = (summary["signal_hold"] / total * 100.0) if total > 0 else 0.0
    summary["hold_ratio"] = hold_ratio
    summary["daily_signal_avg"] = total / summary["days"] if summary["days"] > 0 else 0.0
    summary["daily_effective_signal_avg"] = summary["effective_signal_count"] / summary["days"] if summary["days"] > 0 else 0.0

    summary["stop_take_ratio"] = (
        summary["take_profit_count"] / summary["stop_loss_count"]
        if summary["stop_loss_count"] > 0
        else None
    )

    return summary


def _decide(summary: dict[str, Any]) -> tuple[str, str]:
    # recommendation, evaluation
    if summary["real_order_count"] > 0 or summary["real_trading_risk"]:
        return "禁止 burn-in", "今日出现真实下单风险，必须立即停止。"

    if summary["days"] < 7 or summary["paper_order_count"] < 5 or summary["effective_signal_count"] < 5:
        return "数据不足，继续观察", "当前统计区间暂无足够 paper 数据，继续观察。"

    if summary["risk_rejected_count"] >= 10 or summary["stop_loss_count"] >= summary["take_profit_count"] + 3:
        return "暂停策略，重新评估", "今日风控频繁拦截，建议检查参数。"

    if summary["net_pnl"] is not None and _to_float(summary["net_pnl"], 0.0) < 0:
        return "暂停策略，重新评估", "paper 表现明显弱于预期，建议重新优化。"

    # burn-in candidate hard gates
    if (
        summary["days"] >= 7
        and summary["real_order_count"] == 0
        and not summary["real_trading_risk"]
        and summary["paper_order_count"] >= 5
        and summary["risk_rejected_count"] <= 5
    ):
        return "可考虑 burn-in 候选", "今日有模拟交易，继续观察。"

    return "继续观察", "今日有模拟交易，继续观察。"


def _render_console(summary: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append(f"  Paper 模拟盘周期汇总 | {summary['symbol']} | {summary['interval']}")
    lines.append("=" * 60)
    lines.append(f"统计区间：{summary['window'].start_str} ~ {summary['window'].end_str}（含结束日）")
    lines.append(f"统计天数：{summary['days']}")
    lines.append("运行模式：模拟盘")
    lines.append("真实下单：否")
    lines.append("")
    lines.append(f"策略：{summary['strategy_code']}")
    lines.append(f"策略版本：{summary['strategy_version']}")
    lines.append(f"param_hash：{summary['param_hash'] or 'N/A'}")
    lines.append(f"参数来源：{summary['source'] or 'N/A'}")
    lines.append(f"参数状态：{summary['status'] or 'N/A'}")
    lines.append("")
    lines.append("【信号汇总】")
    lines.append(f"总信号数：{summary['signal_total']}")
    lines.append(f"买入信号：{summary['signal_buy']}")
    lines.append(f"卖出信号：{summary['signal_sell']}")
    lines.append(f"观望信号：{summary['signal_hold']}")
    lines.append(f"有效交易信号：{summary['effective_signal_count']}")
    lines.append(f"HOLD占比：{_fmt(summary['hold_ratio'])}%")
    lines.append("")
    lines.append("【订单汇总】")
    lines.append(f"paper订单数：{summary['paper_order_count']}")
    lines.append(f"成交订单数：{summary['filled_order_count']}")
    lines.append(f"拒绝订单数：{summary['rejected_order_count']}")
    lines.append(f"真实下单数量：{summary['real_order_count']}")
    lines.append(f"总名义价值：{_fmt(summary['total_notional'])} USDT")
    lines.append(f"平均名义价值：{_fmt(summary['avg_notional'])} USDT")
    lines.append("")
    lines.append("【出场汇总】")
    lines.append(f"止盈次数：{summary['take_profit_count']}")
    lines.append(f"止损次数：{summary['stop_loss_count']}")
    lines.append(f"信号反转平仓次数：{summary['signal_reverse_count']}")
    lines.append(f"止盈/止损比：{_fmt(summary['stop_take_ratio']) if summary['stop_take_ratio'] is not None else 'N/A'}")
    lines.append("")
    lines.append("【收益汇总】")
    if summary["net_pnl"] is None:
        lines.append("暂无足够已完成交易收益数据")
    else:
        lines.append(f"模拟净收益：{_fmt(summary['net_pnl'])}")
        if summary["win_rate"] is not None:
            lines.append(f"胜率：{_fmt(summary['win_rate'])}%")
        if summary["profit_factor"] is not None:
            lines.append(f"Profit Factor：{_fmt(summary['profit_factor'])}")
    lines.append("")
    lines.append("【风险汇总】")
    lines.append(f"风控拒绝次数：{summary['risk_rejected_count']}")
    lines.append(f"冷却拦截次数：{summary['cooldown_blocked_count']}")
    lines.append(f"真实下单风险：{_zh_bool(summary['real_trading_risk'])}")
    lines.append("")
    lines.append("【Walk-forward 对比】")
    lines.append(f"平均测试PF：{_fmt(summary['walk_forward_avg_pf']) if summary['walk_forward_avg_pf'] is not None else 'N/A'}")
    lines.append(f"平均测试收益：{_fmt(summary['walk_forward_avg_return_pct'])+'%' if summary['walk_forward_avg_return_pct'] is not None else 'N/A'}")
    lines.append(f"平均测试回撤：{_fmt(summary['walk_forward_avg_drawdown_pct'])+'%' if summary['walk_forward_avg_drawdown_pct'] is not None else 'N/A'}")
    lines.append(f"当前paper评价：{summary['evaluation']}")
    lines.append("")
    lines.append("【结论】")
    lines.append(summary["recommendation"] + "。")
    if summary["real_trading_risk"]:
        lines.append("")
        lines.append("【严重警告】")
        lines.append("检测到可能的真实下单记录，请立即停止程序并人工检查。")
    lines.append("=" * 60)
    return "\n".join(lines)


def _render_markdown(summary: dict[str, Any]) -> str:
    hold_ratio = _fmt(summary["hold_ratio"])
    day_sig = _fmt(summary["daily_signal_avg"])
    day_eff = _fmt(summary["daily_effective_signal_avg"])
    tp_sl_ratio = _fmt(summary["stop_take_ratio"]) if summary["stop_take_ratio"] is not None else "N/A"
    net_pnl = "暂无" if summary["net_pnl"] is None else _fmt(summary["net_pnl"])
    win_rate = "暂无" if summary["win_rate"] is None else f"{_fmt(summary['win_rate'])}%"
    pf = "暂无" if summary["profit_factor"] is None else _fmt(summary["profit_factor"])
    wf_pf = "N/A" if summary["walk_forward_avg_pf"] is None else _fmt(summary["walk_forward_avg_pf"])
    wf_ret = "N/A" if summary["walk_forward_avg_return_pct"] is None else f"{_fmt(summary['walk_forward_avg_return_pct'])}%"
    wf_dd = "N/A" if summary["walk_forward_avg_drawdown_pct"] is None else f"{_fmt(summary['walk_forward_avg_drawdown_pct'])}%"

    pos = summary.get("current_position")
    if pos:
        pos_md = (
            f"- 当前持仓数量：{summary['current_position_count']}\n"
            f"- 交易对：{pos.get('symbol', '')}\n"
            f"- 方向：{pos.get('position_side', '')}\n"
            f"- 数量：{pos.get('quantity', '')}\n"
            f"- 入场价：{pos.get('avg_price', '')}\n"
            f"- 未实现盈亏：{pos.get('unrealized_pnl', '暂无')}\n"
        )
    else:
        pos_md = "- 当前持仓数量：0\n- 暂无持仓\n"

    reason_top5 = summary.get("risk_reason_top5") or {}
    if reason_top5:
        reason_lines = "\n".join([f"  - `{k}`: {v}" for k, v in reason_top5.items()])
    else:
        reason_lines = "  - 无"

    danger_block = ""
    if summary["real_trading_risk"]:
        danger_block = (
            "\n## 严重警告\n"
            "检测到可能的真实下单记录，请立即停止程序并人工检查。\n"
            "当前建议：**禁止 burn-in**。\n"
        )

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return f"""# Paper 模拟盘周期汇总报告

## 报告元信息
- 生成时间：{now}
- 数据库：`{summary['db_path']}`
- 统计区间：{summary['window'].start_str} ~ {summary['window'].end_str}（含结束日）
- 统计天数：{summary['days']}
- 运行模式：模拟盘
- 真实下单：否
- 交易对：{summary['symbol']}
- 周期：{summary['interval']}

## 策略信息
- 策略代码：{summary['strategy_code']}
- 策略版本：{summary['strategy_version']}
- 参数哈希：`{summary['param_hash'] or 'N/A'}`
- 参数来源：{summary['source'] or 'N/A'}
- 参数状态：{summary['status'] or 'N/A'}

## 信号汇总
| 指标 | 数值 |
|---|---:|
| 总信号数 | {summary['signal_total']} |
| 买入信号数 | {summary['signal_buy']} |
| 卖出信号数 | {summary['signal_sell']} |
| 观望信号数 | {summary['signal_hold']} |
| 有效交易信号数（BUY+SELL） | {summary['effective_signal_count']} |
| HOLD 占比 | {hold_ratio}% |
| 日均信号数 | {day_sig} |
| 日均有效交易信号数 | {day_eff} |

## 订单汇总
| 指标 | 数值 |
|---|---:|
| paper 订单总数 | {summary['paper_order_count']} |
| 成交订单数 | {summary['filled_order_count']} |
| 拒绝订单数 | {summary['rejected_order_count']} |
| 买入订单数 | {summary['buy_order_count']} |
| 卖出订单数 | {summary['sell_order_count']} |
| 总名义价值(USDT) | {_fmt(summary['total_notional'])} |
| 平均订单名义价值(USDT) | {_fmt(summary['avg_notional'])} |
| 真实下单数量 | {summary['real_order_count']} |

## 出场汇总
| 指标 | 数值 |
|---|---:|
| 止盈次数 | {summary['take_profit_count']} |
| 止损次数 | {summary['stop_loss_count']} |
| 信号反转平仓次数 | {summary['signal_reverse_count']} |
| 数据末尾平仓次数 | {summary['end_of_data_count']} |
| 其他平仓次数 | {summary['other_exit_count']} |
| 止盈/止损比 | {tp_sl_ratio} |

## 收益汇总
| 指标 | 数值 |
|---|---:|
| 模拟净收益 | {net_pnl} |
| 胜率 | {win_rate} |
| Profit Factor | {pf} |

> 说明：若订单收益字段缺失，收益相关指标显示为“暂无”。

## 持仓汇总
{pos_md}

## 风险汇总
- 风控拒绝总数：{summary['risk_rejected_count']}
- 冷却拦截总数：{summary['cooldown_blocked_count']}
- 出现真实下单风险天数：{summary['real_trading_risk_days']}
- 真实下单风险：{_zh_bool(summary['real_trading_risk'])}
- 风控原因 Top 5：
{reason_lines}

## Walk-forward 预期对比
| 指标 | Walk-forward | 本周期表现 |
|---|---:|---:|
| Profit Factor | {wf_pf} | {pf} |
| Return % | {wf_ret} | {'暂无' if summary['net_pnl'] is None else _fmt(summary['net_pnl'])} |
| Max Drawdown % | {wf_dd} | N/A |

### 对比评语
{summary['evaluation']}

## 周期结论
**{summary['recommendation']}**

### 后续建议
1. 若“数据不足”，继续至少累计到 7~14 天再评估。
2. 若“暂停策略”，先回看止损触发与风控拒绝原因。
3. 若“可考虑 burn-in 候选”，仅进入人工审核，不自动升级。
4. 若“禁止 burn-in”，优先排查真实下单风险来源。
{danger_block}
---
模拟盘表现不代表未来实盘收益，不能作为直接实盘依据。
"""


def _write_md(summary: dict[str, Any]) -> Path:
    reports = Path("reports")
    reports.mkdir(parents=True, exist_ok=True)
    name = f"paper_period_{summary['symbol']}_{summary['interval']}_{summary['window'].start.strftime('%Y%m%d')}_{summary['window'].end.strftime('%Y%m%d')}.md"
    path = reports / name
    path.write_text(_render_markdown(summary), encoding="utf-8")
    return path


def _write_csv(summary: dict[str, Any]) -> Path:
    reports = Path("reports")
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / "paper_period_summary.csv"
    exists = path.exists()

    row = {
        "start_date": summary["window"].start_str,
        "end_date": summary["window"].end_str,
        "days": summary["days"],
        "order_mode": summary["order_mode"],
        "symbol": summary["symbol"],
        "interval": summary["interval"],
        "strategy_code": summary["strategy_code"],
        "strategy_version": summary["strategy_version"],
        "param_hash": summary["param_hash"],
        "signal_total": summary["signal_total"],
        "signal_buy": summary["signal_buy"],
        "signal_sell": summary["signal_sell"],
        "signal_hold": summary["signal_hold"],
        "effective_signal_count": summary["effective_signal_count"],
        "paper_order_count": summary["paper_order_count"],
        "filled_order_count": summary["filled_order_count"],
        "rejected_order_count": summary["rejected_order_count"],
        "real_order_count": summary["real_order_count"],
        "take_profit_count": summary["take_profit_count"],
        "stop_loss_count": summary["stop_loss_count"],
        "signal_reverse_count": summary["signal_reverse_count"],
        "net_pnl": "" if summary["net_pnl"] is None else summary["net_pnl"],
        "win_rate": "" if summary["win_rate"] is None else summary["win_rate"],
        "profit_factor": "" if summary["profit_factor"] is None else summary["profit_factor"],
        "max_drawdown_pct": "",
        "risk_rejected_count": summary["risk_rejected_count"],
        "cooldown_blocked_count": summary["cooldown_blocked_count"],
        "real_trading_risk": int(summary["real_trading_risk"]),
        "walk_forward_avg_pf": "" if summary["walk_forward_avg_pf"] is None else summary["walk_forward_avg_pf"],
        "walk_forward_avg_return_pct": "" if summary["walk_forward_avg_return_pct"] is None else summary["walk_forward_avg_return_pct"],
        "walk_forward_avg_drawdown_pct": "" if summary["walk_forward_avg_drawdown_pct"] is None else summary["walk_forward_avg_drawdown_pct"],
        "evaluation": summary["evaluation"],
        "recommendation": summary["recommendation"],
    }

    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(row.keys()))
        if not exists:
            writer.writeheader()
        writer.writerow(row)
    return path


def _telegram_text(summary: dict[str, Any]) -> str:
    return (
        "【Paper模拟盘周期汇总】\n"
        f"区间：{summary['window'].start_str} ~ {summary['window'].end_str}\n"
        f"交易对：{summary['symbol']}\n"
        f"周期：{summary['interval']}\n"
        f"策略：{summary['strategy_code']}\n"
        f"策略版本：{summary['strategy_version']}\n"
        "真实下单：否\n\n"
        f"信号：买入 {summary['signal_buy']} / 卖出 {summary['signal_sell']} / 观望 {summary['signal_hold']}\n"
        f"paper订单：{summary['paper_order_count']}\n"
        f"止盈/止损：{summary['take_profit_count']} / {summary['stop_loss_count']}\n"
        f"风控拒绝：{summary['risk_rejected_count']}\n"
        f"冷却拦截：{summary['cooldown_blocked_count']}\n"
        f"真实下单风险：{_zh_bool(summary['real_trading_risk'])}\n"
        f"结论：{summary['recommendation']}。\n\n"
        "说明：模拟盘结果不代表未来实盘收益。"
    )


def _send_tg(summary: dict[str, Any], enabled: bool) -> bool:
    if not enabled:
        return False
    if not get_bool_env("TG_ENABLED", False):
        return False
    try:
        from utils.telegram_notifier import TelegramNotifier

        n = TelegramNotifier()
        return bool(n.send_text(_telegram_text(summary)))
    except Exception:
        print("[WARN] Telegram 发送失败，已忽略。")
        return False


def build_period_report(args: argparse.Namespace) -> dict[str, Any]:
    load_project_env()
    db_path = args.db or get_database_path()
    db_file = Path(db_path)
    if not db_file.exists():
        raise FileNotFoundError(f"数据库文件不存在：{db_file}")

    window = _parse_window(args.start, args.end)
    symbol = args.symbol.strip().upper() if args.symbol else None
    interval = args.interval.strip() if args.interval else None
    strategy_code = args.strategy_code.strip() if args.strategy_code else None
    order_mode = (args.order_mode or "paper").strip().lower()

    summary = _empty_summary(window, symbol, interval, strategy_code, order_mode, str(db_file))

    source_csv = Path(args.source_csv)
    csv_rows = _load_from_daily_csv(source_csv, window, symbol, interval, strategy_code, order_mode)
    if csv_rows:
        summary = _aggregate_csv_rows(csv_rows, summary)

    # fill strategy/position/wf metrics from db always
    db = Database(db_path=db_file)
    _load_strategy_info(db, symbol, interval, strategy_code, summary)
    if summary["current_position"] is None and daily._table_exists(db, "position"):
        pos = daily._query_positions(db, symbol)
        summary["current_position"] = pos["open_rows"][0] if pos["open_rows"] else None
        summary["current_position_count"] = pos["open_count"]

    if not csv_rows:
        summary = _aggregate_from_db(window, str(db_file), symbol, interval, strategy_code, order_mode, summary)

    _load_walk_forward_metrics(db, summary, symbol, interval, strategy_code)
    summary = _finalize_summary(summary)

    recommendation, evaluation = _decide(summary)
    summary["recommendation"] = recommendation
    summary["evaluation"] = evaluation
    summary["strategy_code"] = strategy_code or "ALL"
    return summary


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="生成 paper 模拟盘周期汇总")
    p.add_argument("--start", required=True, help="开始日期 YYYY-MM-DD")
    p.add_argument("--end", required=True, help="结束日期 YYYY-MM-DD（包含该日）")
    p.add_argument("--symbol", default="")
    p.add_argument("--interval", default="")
    p.add_argument("--strategy_code", default="")
    p.add_argument("--order_mode", default="paper")
    p.add_argument("--db", default="")
    p.add_argument("--source_csv", default="reports/paper_daily_summary.csv")
    p.add_argument("--export_md", default="true")
    p.add_argument("--export_csv", default="true")
    p.add_argument("--send_tg", default="false")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    export_md = _to_bool(args.export_md, True)
    export_csv = _to_bool(args.export_csv, True)
    send_tg = _to_bool(args.send_tg, False)

    try:
        summary = build_period_report(args)
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}")
        return 1
    except Exception as exc:
        print(f"[ERROR] 周期汇总失败：{exc}")
        return 1

    print(f"当前数据库：{summary['db_path']}")
    print(_render_console(summary))

    md_path = None
    csv_path = None
    if export_md:
        md_path = _write_md(summary)
        print(f"Markdown 报告：{md_path}")
    if export_csv:
        csv_path = _write_csv(summary)
        print(f"CSV 汇总：{csv_path}")

    tg_sent = _send_tg(summary, send_tg)
    if send_tg:
        print(f"Telegram 已发送：{_zh_bool(tg_sent)}")

    if summary["real_trading_risk"]:
        print("[CRITICAL] 检测到可能的真实下单记录，请立即停止程序并人工检查。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
