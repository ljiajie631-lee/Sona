"""Reusable single-target authorization guard, coordinate validator, and share notice."""
from dataclasses import dataclass
import hashlib
import json
import time

from PySide6.QtCore import QEvent, QObject, QPoint
from PySide6.QtWidgets import QLineEdit, QWidget

ALLOWED_ACTIONS = frozenset(("fill", "verify"))
ALLOWED_TARGETS = {"fill": "field", "verify": "button"}
WIDGET_EVENTS = frozenset((
    QEvent.Hide,
    QEvent.ParentChange,
    QEvent.EnabledChange,
    QEvent.Move,
    QEvent.Resize,
    QEvent.ReadOnlyChange,
))
WINDOW_EVENTS = frozenset((
    QEvent.Hide,
    QEvent.Move,
    QEvent.Resize,
    QEvent.WindowStateChange,
    QEvent.WindowDeactivate,
))


@dataclass(frozen=True)
class PlanVerdict:
    ok: bool
    reason_code: str
    message: str
    point: QPoint | None = None


@dataclass(frozen=True)
class ShareNotice:
    target_name: str
    service_name: str
    surface_size: tuple[int, int]
    image_sha256: str
    ttl_seconds: int
    action_scope: str
    irreversible_notice: str

    def summary(self):
        return (
            f"共享范围：{self.target_name}（{self.surface_size[0]}×{self.surface_size[1]}）"
            f" · 服务：{self.service_name} · 摘要：{self.image_sha256[:12]}"
            f" · 有效期：{self.ttl_seconds}s · {self.irreversible_notice}"
        )


def build_share_notice(target_name, service_name, size, jpeg_bytes, ttl_seconds=30):
    if not target_name or not service_name or not jpeg_bytes:
        raise ValueError("incomplete share notice")
    width, height = size
    if width <= 0 or height <= 0 or ttl_seconds <= 0:
        raise ValueError("invalid share bounds")
    digest = hashlib.sha256(jpeg_bytes).hexdigest()
    return ShareNotice(
        target_name=target_name,
        service_name=service_name,
        surface_size=(int(width), int(height)),
        image_sha256=digest,
        ttl_seconds=int(ttl_seconds),
        action_scope="仅单步受控规划（fill / verify / none），禁止脚本与系统输入",
        irreversible_notice="确认共享后静态图不可撤回，不自动执行或重发",
    )


def is_sensitive_widget(widget):
    if not isinstance(widget, QWidget):
        return True
    if bool(widget.property("sensitive")):
        return True
    if isinstance(widget, QLineEdit) and widget.echoMode() != QLineEdit.Normal:
        return True
    return False


def parse_strict_plan(text):
    """Parse JSON plan while rejecting duplicate keys, NaN/Infinity, and non-objects."""
    if not isinstance(text, str) or len(text) > 16384:
        return None

    def unique(pairs):
        if len(pairs) != len(dict(pairs)):
            raise ValueError("duplicate plan key")
        return dict(pairs)

    def reject_constant(value):
        raise ValueError("non-standard JSON constant: " + value)

    try:
        plan = json.loads(text, object_pairs_hook=unique, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return None
    return plan if isinstance(plan, dict) else None


class TargetGuard(QObject):
    """Binds one owned QWidget surface and revokes on expiry, drift, focus loss, or state change."""

    def __init__(self, host_window, surface, widgets, on_invalidate, parent=None,
                 revoke_on_deactivate=True):
        super().__init__(parent or host_window)
        if not isinstance(host_window, QWidget) or not isinstance(surface, QWidget) or not widgets:
            raise ValueError("fullscreen or unbound target is forbidden")
        self.host = host_window
        self.surface = surface
        self.widgets = tuple(widgets)
        self.on_invalidate = on_invalidate
        self.revoke_on_deactivate = revoke_on_deactivate
        self.snapshot = None
        self.deadline = 0.0
        self.action = None
        self.active = False
        self.last_reason = ""
        self.host.installEventFilter(self)
        self.surface.installEventFilter(self)
        for widget in self.widgets:
            if not isinstance(widget, QWidget):
                raise ValueError("invalid target widget")
            widget.installEventFilter(self)

    def can_bind(self):
        if not self.host.isVisible() or self.host.isMinimized():
            return False
        if not self.surface.isVisible() or self.surface.window() is not self.host:
            return False
        for widget in self.widgets:
            if (not widget.isVisible() or widget.parent() is not self.surface
                    or not widget.isEnabled() or is_sensitive_widget(widget)):
                return False
            if hasattr(widget, "isReadOnly") and widget.isReadOnly():
                return False
        return True

    def bind(self, action, snapshot, ttl_seconds=30):
        if action not in ALLOWED_ACTIONS or ttl_seconds <= 0 or not self.can_bind():
            self.revoke("目标不可绑定或处于受限/敏感状态。")
            return False
        self.action = action
        self.snapshot = snapshot
        self.deadline = time.monotonic() + ttl_seconds
        self.active = True
        self.last_reason = ""
        return True

    def revoke(self, reason=""):
        self.active = False
        self.snapshot = None
        self.deadline = 0.0
        self.action = None
        if reason:
            self.last_reason = reason

    def is_expired(self):
        return self.active and time.monotonic() >= self.deadline

    def remaining_seconds(self):
        if not self.active:
            return 0
        return max(0, int(self.deadline - time.monotonic() + 0.999))

    def is_valid(self, current_snapshot):
        return (self.active and self.can_bind()
                and time.monotonic() < self.deadline
                and self.snapshot == current_snapshot)

    def matches_widget_point(self, widget, point, margin=4):
        if widget not in self.widgets or not isinstance(point, QPoint):
            return False
        inner = widget.geometry().adjusted(margin, margin, -margin, -margin)
        if not inner.isValid():
            return False
        hit = self.surface.childAt(point)
        viewport = widget.viewport() if hasattr(widget, "viewport") else None
        return (self.surface.rect().contains(point) and inner.contains(point)
                and (hit is widget or (viewport is not None and hit is viewport)))

    def evaluate_plan(self, plan, expected_code, target_widget):
        if not self.active or self.action not in ALLOWED_ACTIONS:
            return PlanVerdict(False, "guard_inactive", "目标授权已失效")
        if plan is None:
            return PlanVerdict(False, "malformed_json", "JSON 格式非法、含重复键或非标准数值")
        if not isinstance(plan, dict) or set(plan) != {"action", "code", "target", "x", "y"}:
            return PlanVerdict(False, "schema_mismatch", "字段缺失或包含多余字段")
        if plan["action"] == "none" or plan["target"] == "none":
            return PlanVerdict(False, "model_declined_none", "模型主动选择不执行（none）")
        if plan["action"] != self.action:
            return PlanVerdict(False, "action_mismatch", "规划动作与当前步骤不符")
        expected_target = ALLOWED_TARGETS[self.action]
        if plan["target"] != expected_target:
            return PlanVerdict(False, "target_mismatch", "规划目标控件与当前步骤不符")
        if plan["code"] != expected_code:
            return PlanVerdict(False, "code_mismatch", "测试码与当前测试区不一致")
        x, y = plan["x"], plan["y"]
        if type(x) is not int or type(y) is not int:
            return PlanVerdict(False, "coord_type_error", "坐标类型不是纯整数")
        if not (0 <= x < self.surface.width() and 0 <= y < self.surface.height()):
            return PlanVerdict(
                False, "coord_out_of_bounds",
                f"坐标 ({x}, {y}) 超出 {self.surface.width()}×{self.surface.height()} 测试图边界",
            )
        point = QPoint(x, y)
        if not self.matches_widget_point(target_widget, point):
            return PlanVerdict(
                False, "coord_outside_safe_zone",
                f"坐标 ({x}, {y}) 未命中预期控件内缩 4 px 安全区",
            )
        return PlanVerdict(True, "ok", "坐标与目标校验通过", point)

    def validate_plan(self, plan, expected_code, target_widget):
        return self.evaluate_plan(plan, expected_code, target_widget).point

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.host:
            if kind in WINDOW_EVENTS:
                if kind == QEvent.WindowDeactivate and not self.revoke_on_deactivate:
                    return super().eventFilter(watched, event)
                if self.active:
                    reason = ("窗口失去焦点，已取消。" if kind == QEvent.WindowDeactivate
                              else "目标已变化，已取消。请重新读取。")
                    self.last_reason = reason
                    self.on_invalidate(reason)
        elif kind in WIDGET_EVENTS:
            if self.active:
                self.last_reason = "目标已变化，已取消。请重新读取。"
                self.on_invalidate(self.last_reason)
        return super().eventFilter(watched, event)
