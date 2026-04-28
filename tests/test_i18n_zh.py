"""测试 utils/i18n_zh.py 中文枚举映射。"""
from __future__ import annotations

import pytest

from utils.i18n_zh import zh, zh_bool


class TestZhMapping:
    """核心 zh() 函数映射验证。"""

    # ── 运行模式 ──
    def test_signal_only(self):
        assert zh("signal_only") == "仅信号"

    def test_paper(self):
        assert zh("paper") == "模拟盘"

    def test_live(self):
        assert zh("live") == "实盘"

    # ── 信号方向（大小写均可） ──
    def test_buy_upper(self):
        assert zh("BUY") == "买入"

    def test_sell_upper(self):
        assert zh("SELL") == "卖出"

    def test_hold_upper(self):
        assert zh("HOLD") == "观望"

    def test_buy_lower(self):
        assert zh("buy") == "买入"

    # ── 持仓方向 ──
    def test_long(self):
        assert zh("LONG") == "多头"

    def test_short(self):
        assert zh("SHORT") == "空头"

    def test_flat(self):
        assert zh("FLAT") == "空仓"

    # ── 订单状态 ──
    def test_filled(self):
        assert zh("FILLED") == "已成交"

    def test_new(self):
        assert zh("NEW") == "新建"

    def test_rejected(self):
        assert zh("REJECTED") == "已拒绝"

    def test_canceled(self):
        assert zh("CANCELED") == "已取消"

    def test_partially_filled(self):
        assert zh("PARTIALLY_FILLED") == "部分成交"

    def test_expired(self):
        assert zh("EXPIRED") == "已过期"

    # ── 策略参数状态 ──
    def test_draft(self):
        assert zh("draft") == "草稿"

    def test_candidate(self):
        assert zh("candidate") == "候选"

    def test_paper_enabled(self):
        assert zh("paper_enabled") == "模拟盘启用"

    def test_live_enabled(self):
        assert zh("live_enabled") == "实盘启用"

    def test_disabled(self):
        assert zh("disabled") == "已禁用"

    # ── 策略参数来源 ──
    def test_manual(self):
        assert zh("manual") == "手动配置"

    def test_backtest(self):
        assert zh("backtest") == "回测生成"

    def test_param_scan(self):
        assert zh("param_scan") == "参数扫描"

    def test_paper_verified(self):
        assert zh("paper_verified") == "模拟盘验证"

    def test_live_verified(self):
        assert zh("live_verified") == "实盘验证"

    # ── 评估类型 ──
    def test_walk_forward(self):
        assert zh("walk_forward") == "样本外验证"

    def test_burn_in(self):
        assert zh("burn_in") == "实盘预热"

    # ── 布尔值 ──
    def test_true_str(self):
        assert zh("true") == "是"

    def test_false_str(self):
        assert zh("false") == "否"

    def test_true_bool(self):
        assert zh(True) == "是"

    def test_false_bool(self):
        assert zh(False) == "否"

    def test_true_upper(self):
        assert zh("True") == "是"

    def test_false_upper(self):
        assert zh("False") == "否"

    # ── 订单意图 ──
    def test_open_long(self):
        assert zh("OPEN_LONG") == "开多"

    def test_open_short(self):
        assert zh("OPEN_SHORT") == "开空"

    def test_add_position(self):
        assert zh("ADD_POSITION") == "加仓"

    def test_reduce_position(self):
        assert zh("REDUCE_POSITION") == "减仓"

    def test_close_position(self):
        assert zh("CLOSE_POSITION") == "平仓"

    # ── 数据来源 ──
    def test_local(self):
        assert zh("local") == "本地数据"

    def test_binance(self):
        assert zh("binance") == "Binance 在线数据"

    def test_auto(self):
        assert zh("auto") == "自动选择"

    # ── 未知值原样返回 ──
    def test_unknown_returns_original(self):
        assert zh("SOME_UNKNOWN_VALUE") == "SOME_UNKNOWN_VALUE"

    def test_none_returns_empty(self):
        assert zh(None) == ""


class TestZhBool:
    """zh_bool() 专用布尔翻译。"""

    def test_bool_true(self):
        assert zh_bool(True) == "是"

    def test_bool_false(self):
        assert zh_bool(False) == "否"

    def test_str_true(self):
        assert zh_bool("true") == "是"

    def test_str_false(self):
        assert zh_bool("false") == "否"

    def test_str_yes(self):
        assert zh_bool("yes") == "是"

    def test_str_no(self):
        assert zh_bool("no") == "否"

    def test_str_one(self):
        assert zh_bool("1") == "是"

    def test_str_zero(self):
        assert zh_bool("0") == "否"
