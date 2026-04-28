"""Telegram 通知服务（中文模板）。

所有面向用户的通知均使用中文标题与中文枚举值。
枚举翻译集中由 ``utils.i18n_zh.zh`` 完成，本模块不包含
任何硬编码的 if/else 映射。
"""

from __future__ import annotations

import html
from typing import Any

import requests

from utils.config_loader import get_bool_env, get_env, load_project_env
from utils.i18n_zh import zh, zh_bool


class TelegramNotifier:
    """Telegram 消息推送器。"""

    def __init__(
        self,
        enabled: str | bool | None = None,
        bot_token: str | None = None,
        chat_id: str | None = None,
        timeout: int = 10,
    ) -> None:
        load_project_env()

        self.enabled = self._to_bool(enabled if enabled is not None else get_bool_env("TG_ENABLED", False))
        self.bot_token = bot_token if bot_token is not None else str(get_env("TG_BOT_TOKEN", ""))
        self.chat_id = chat_id if chat_id is not None else str(get_env("TG_CHAT_ID", ""))
        self.timeout = timeout

    @staticmethod
    def _to_bool(value: str | bool | None) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}

    def _api_url(self) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}/sendMessage"

    def send_text(self, message: str) -> bool:
        """发送原始 HTML 文本。"""
        if not self.enabled:
            return False

        if not self.bot_token or not self.chat_id:
            return False

        payload = {
            "chat_id": self.chat_id,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }

        try:
            resp = requests.post(self._api_url(), json=payload, timeout=self.timeout)
            if resp.status_code != 200:
                return False
            data = resp.json()
            return bool(data.get("ok"))
        except Exception:
            return False

    # ──────────────── 策略信号 ────────────────

    @staticmethod
    def _calculate_tp_sl_rr(
        side: str, entry_price: float, tp: Any = None, sl: Any = None
    ) -> dict[str, str]:
        """计算止盈、止损和盈亏比。"""
        from utils.config_loader import get_float_env

        tp_pct = get_float_env("TAKE_PROFIT_PCT", 0.02)
        sl_pct = get_float_env("STOP_LOSS_PCT", 0.01)

        try:
            tp_price = float(tp) if tp and float(tp) > 0 else 0.0
            sl_price = float(sl) if sl and float(sl) > 0 else 0.0
        except (ValueError, TypeError):
            tp_price = 0.0
            sl_price = 0.0

        if entry_price <= 0:
            return {"tp": "无法计算", "sl": "无法计算", "rr": "无法计算"}

        is_buy = "BUY" in str(side).upper()

        if tp_price <= 0:
            tp_price = entry_price * (1 + tp_pct) if is_buy else entry_price * (1 - tp_pct)
        if sl_price <= 0:
            sl_price = entry_price * (1 - sl_pct) if is_buy else entry_price * (1 + sl_pct)

        risk = abs(entry_price - sl_price)
        reward = abs(tp_price - entry_price)

        rr_ratio = "无法计算"
        if risk > 1e-9:
            rr_ratio = f"{reward / risk:.2f}"

        return {
            "tp": f"{tp_price:.2f}",
            "sl": f"{sl_price:.2f}",
            "rr": rr_ratio
        }

    # ──────────────── 策略信号 ────────────────

    def send_signal(self, signal: dict[str, Any]) -> bool:
        """发送策略信号通知。

        Args:
            signal: 信号字典，包含 symbol, strategy_code, signal_type,
                    signal_price, signal_time, interval 等字段。

        Returns:
            发送是否成功。
        """
        symbol = html.escape(str(signal.get("symbol", "")))
        strategy_code = html.escape(str(signal.get("strategy_code", "")))
        signal_type = html.escape(zh(signal.get("signal_type", "")))
        signal_price = html.escape(str(signal.get("signal_price", "")))
        signal_time = html.escape(str(signal.get("signal_time", "")))
        interval = html.escape(str(signal.get("interval", "")))

        text = (
            "<b>📊 策略信号</b>\n"
            f"<b>交易对：</b>{symbol}\n"
            f"<b>周期：</b>{interval}\n"
            f"<b>信号：</b>{signal_type}\n"
            f"<b>策略：</b>{strategy_code}\n"
            f"<b>价格：</b>{signal_price}\n"
            f"<b>时间：</b>{signal_time}\n"
            "说明：仅为策略信号，不代表一定下单。"
        )
        return self.send_text(text)

    # ──────────────── 订单创建 ────────────────

    def send_order(self, order: dict[str, Any]) -> bool:
        """发送订单创建/更新通知。

        Args:
            order: 订单字典，包含 symbol, side, order_type, quantity, price,
                   status, order_mode, notional, is_real_order 等字段。

        Returns:
            发送是否成功。
        """
        symbol = html.escape(str(order.get("symbol", "")))
        side_val = str(order.get("side", ""))
        side = html.escape(zh(side_val))
        order_type = html.escape(str(order.get("order_type", "")))
        quantity = html.escape(str(order.get("quantity", "")))
        
        # 价格优先级：avg_fill_price > executed_price > price (limit price)
        entry_price_val = order.get("avg_fill_price", order.get("executed_price", order.get("price", 0)))
        try:
            entry_price = float(entry_price_val) if entry_price_val else 0.0
        except (ValueError, TypeError):
            entry_price = 0.0

        price_label = "买入价格" if "BUY" in side_val.upper() else "卖出价格"
        price_display = f"{entry_price:.2f} USDT" if entry_price > 0 else "暂未成交"

        status = html.escape(zh(order.get("status", "")))
        order_id = html.escape(str(order.get("id", order.get("order_id", ""))))
        mode = html.escape(zh(order.get("order_mode", "")))
        notional = html.escape(str(order.get("notional", "")))
        is_real = html.escape(zh_bool(order.get("is_real_order", False)))

        calc = self._calculate_tp_sl_rr(
            side_val, 
            entry_price, 
            order.get("take_profit_price", order.get("tp_price")),
            order.get("stop_loss_price", order.get("sl_price"))
        )

        text = (
            "<b>📋 订单创建</b>\n"
            f"<b>模式：</b>{mode}\n"
            f"<b>订单ID：</b>{order_id}\n"
            f"<b>交易对：</b>{symbol}\n"
            f"<b>方向：</b>{side}\n"
            f"<b>数量：</b>{quantity}\n"
            f"<b>{price_label}：</b>{price_display}\n"
            f"<b>名义价值：</b>{notional} USDT\n"
            f"<b>止盈价格：</b>{calc['tp']} USDT\n"
            f"<b>止损价格：</b>{calc['sl']} USDT\n"
            f"<b>盈亏比：</b>{calc['rr']}\n"
            f"<b>真实下单：</b>{is_real}\n"
            f"<b>订单状态：</b>{status}"
        )
        return self.send_text(text)

    # ──────────────── 订单成交 ────────────────

    def send_fill(self, fill: dict[str, Any]) -> bool:
        """发送成交明细通知。

        Args:
            fill: 成交信息字典，包含 symbol, side, fill_price, fill_qty,
                  fee_asset, fee_amount, position_side, order_mode, status 等字段。

        Returns:
            发送是否成功。
        """
        symbol = html.escape(str(fill.get("symbol", "")))
        side_val = str(fill.get("side", ""))
        side = html.escape(zh(side_val))
        
        # 成交均价优先级
        entry_price_val = fill.get("fill_price", fill.get("avg_fill_price", 0))
        try:
            entry_price = float(entry_price_val) if entry_price_val else 0.0
        except (ValueError, TypeError):
            entry_price = 0.0

        fill_qty = html.escape(str(fill.get("fill_qty", "")))
        fee_asset = html.escape(str(fill.get("fee_asset", "")))
        fee_amount = html.escape(str(fill.get("fee_amount", "")))
        position_side = html.escape(zh(fill.get("position_side", "")))
        order_id = html.escape(str(fill.get("order_id", "")))
        mode = html.escape(zh(fill.get("order_mode", "")))
        status = html.escape(zh(fill.get("status", "")))
        notional = html.escape(str(fill.get("notional", "")))

        calc = self._calculate_tp_sl_rr(
            side_val, 
            entry_price, 
            fill.get("take_profit_price", fill.get("tp_price")),
            fill.get("stop_loss_price", fill.get("sl_price"))
        )

        text = (
            "<b>✅ 订单成交</b>\n"
            f"<b>模式：</b>{mode}\n"
            f"<b>订单ID：</b>{order_id}\n"
            f"<b>交易对：</b>{symbol}\n"
            f"<b>方向：</b>{side}\n"
            f"<b>成交价格：</b>{entry_price:.2f} USDT\n"
            f"<b>成交数量：</b>{fill_qty}\n"
            f"<b>名义价值：</b>{notional} USDT\n"
            f"<b>止盈价格：</b>{calc['tp']} USDT\n"
            f"<b>止损价格：</b>{calc['sl']} USDT\n"
            f"<b>盈亏比：</b>{calc['rr']}\n"
            f"<b>手续费：</b>{fee_amount} {fee_asset}\n"
            f"<b>订单状态：</b>{status}"
        )
        return self.send_text(text)

    # ──────────────── 错误通知 ────────────────

    def send_error(self, title: str, message: str) -> bool:
        """发送错误通知。

        Args:
            title: 错误标题。
            message: 错误详细信息。

        Returns:
            发送是否成功。
        """
        safe_title = html.escape(title)
        safe_message = html.escape(message)
        text = f"<b>❌ 异常告警</b>\n<b>{safe_title}</b>\n{safe_message}"
        return self.send_text(text)

    # ──────────────── 风控预警 ────────────────

    def send_risk(self, title: str, detail: str) -> bool:
        """发送风控预警通知。

        Args:
            title: 风控标题（如 max_symbol_position_exceeded）。
            detail: 风控详细信息。

        Returns:
            发送是否成功。
        """
        safe_title = html.escape(title)
        safe_detail = html.escape(detail)
        text = f"<b>⚠️ 风控拦截</b>\n<b>{safe_title}</b>\n{safe_detail}"
        return self.send_text(text)

    # ──────────────── 心跳 ────────────────

    def send_heartbeat(self, summary: dict[str, Any]) -> bool:
        """发送心跳/健康检查通知。

        Args:
            summary: 运行摘要字典，包含 cycle_count, total_symbols,
                     generated_signals, placed_orders, order_mode 等字段。

        Returns:
            发送是否成功。
        """
        cycle_count = html.escape(str(summary.get("cycle_count", "")))
        total_symbols = html.escape(str(summary.get("total_symbols", "")))
        generated_signals = html.escape(str(summary.get("generated_signals", "")))
        placed_orders = html.escape(str(summary.get("placed_orders", "")))
        applied_positions = html.escape(str(summary.get("applied_positions", "")))
        uptime_minutes = html.escape(str(summary.get("uptime_minutes", "")))
        mode = html.escape(zh(summary.get("order_mode", "")))

        text = (
            "<b>💓 系统心跳</b>\n"
            f"<b>运行模式：</b>{mode}\n"
            f"<b>运行时长：</b>{uptime_minutes} 分钟\n"
            f"<b>循环次数：</b>{cycle_count}\n"
            f"<b>监控交易对：</b>{total_symbols}\n"
            f"<b>产生信号：</b>{generated_signals}\n"
            f"<b>下单数量：</b>{placed_orders}\n"
            f"<b>持仓更新：</b>{applied_positions}"
        )
        return self.send_text(text)

    # ──────────────── 启动通知 ────────────────

    def send_startup(self, message: str) -> bool:
        """发送系统启动通知。

        Args:
            message: 启动摘要信息。

        Returns:
            发送是否成功。
        """
        safe_message = html.escape(message)
        text = f"<b>🚀 系统启动</b>\n{safe_message}"
        return self.send_text(text)
