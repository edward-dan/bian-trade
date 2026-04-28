"""中文枚举映射工具。

集中管理系统中所有枚举值的中文翻译，供 Telegram 通知、中文回测报告、
控制台汇总等场景使用。日志和 CSV 仍保留英文原始值。

用法::

    from utils.i18n_zh import zh

    zh("BUY")          # -> "买入"
    zh("live")         # -> "实盘"
    zh("true")         # -> "是"
    zh("UNKNOWN_VAL")  # -> "UNKNOWN_VAL"（未知值原样返回）
"""

from __future__ import annotations

from typing import Any

# ────────────────────────────────────────────────────────────
# 统一映射表（key 全部小写，查询时自动转小写匹配）
# ────────────────────────────────────────────────────────────
_ZH_MAP: dict[str, str] = {
    # 1. 运行模式 ORDER_MODE
    "signal_only": "仅信号",
    "paper": "模拟盘",
    "live": "实盘",

    # 2. 订单方向 / 信号方向
    "buy": "买入",
    "sell": "卖出",
    "hold": "观望",

    # 3. 持仓方向
    "long": "多头",
    "short": "空头",
    "flat": "空仓",

    # 4. 订单状态
    "new": "新建",
    "filled": "已成交",
    "partially_filled": "部分成交",
    "canceled": "已取消",
    "rejected": "已拒绝",
    "expired": "已过期",

    # 5. 策略参数状态
    "draft": "草稿",
    "candidate": "候选",
    "paper_enabled": "模拟盘启用",
    "live_enabled": "实盘启用",
    "disabled": "已禁用",

    # 6. 策略参数来源
    "manual": "手动配置",
    "backtest": "回测生成",
    "param_scan": "参数扫描",
    "paper_verified": "模拟盘验证",
    "live_verified": "实盘验证",

    # 7. 评估类型
    # "backtest" 已在上面（回测生成），这里专门处理评估类型的语境
    # 如果需要区分，可以使用 zh_eval() 或直接调用 zh()
    "walk_forward": "样本外验证",
    # "paper" 已在上面（模拟盘）
    "burn_in": "实盘预热",
    # "live" 已在上面（实盘）

    # 8. 布尔值
    "true": "是",
    "false": "否",

    # 9. 订单意图
    "open_long": "开多",
    "open_short": "开空",
    "open": "开仓",
    "add_position": "加仓",
    "add": "加仓",
    "reduce_position": "减仓",
    "reduce": "减仓",
    "close_position": "平仓",
    "close": "平仓",

    # 10. 数据来源
    "local": "本地数据",
    "binance": "Binance 在线数据",
    "auto": "自动选择",
}


def zh(value: Any) -> str:
    """将枚举值翻译为中文。

    未知值原样返回（转为字符串），不会报错。

    Args:
        value: 待翻译的枚举值，支持 str / bool / None。

    Returns:
        翻译后的中文字符串。

    Examples:
        >>> zh("BUY")
        '买入'
        >>> zh(True)
        '是'
        >>> zh("UNKNOWN")
        'UNKNOWN'
    """
    if isinstance(value, bool):
        return "是" if value else "否"

    if value is None:
        return ""

    key = str(value).strip().lower()
    return _ZH_MAP.get(key, str(value))


def zh_bool(value: Any) -> str:
    """专门翻译布尔值。

    Args:
        value: 布尔值或布尔字符串。

    Returns:
        '是' 或 '否'。
    """
    if isinstance(value, bool):
        return "是" if value else "否"
    return "是" if str(value).strip().lower() in {"1", "true", "yes", "y", "on"} else "否"
