# -*- coding: utf-8 -*-
"""
UI / backend class 化重构验证脚本（PyQt5 版）

对应你要求的两项验证：
  1. backend 和 ui 都是 class；
  2. backend.init_model() 三个模型的加载信息，能通过进程管道显示在 UI 的 Console 上。

运行：
    D:/python/python.exe verify_refactor.py
"""
import ast
import inspect
import multiprocessing
import os
import queue as pyqueue
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

PASS, FAIL, SKIP = "✅", "❌", "⏭️"

UI_FILE = _ROOT / "UI" / "ui_main.py"


def hr(title):
    print("\n" + "=" * 66)
    print(f"  {title}")
    print("=" * 66)


# ══════════════════════════════════════════════════════════════════
#  验证 1：UI / Backend 是否是 class
# ══════════════════════════════════════════════════════════════════
def _static_class_info(path, cls_name):
    """AST 静态解析：返回 (是否 class, 方法集合, __init__ 里 self.xxx 集合)。"""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            methods = {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
            attrs = set()
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef) and fn.name == "__init__":
                    for stmt in ast.walk(fn):
                        if (isinstance(stmt, ast.Assign)
                                and isinstance(stmt.targets[0], ast.Attribute)
                                and isinstance(stmt.targets[0].value, ast.Name)
                                and stmt.targets[0].value.id == "self"):
                            attrs.add(stmt.targets[0].attr)
            return True, methods, attrs
    return False, set(), set()


def _check_ui():
    """优先真实 import UI 判定；import 失败时退回 AST 静态判定。"""
    need_methods = ["__init__", "init", "select_task", "start_task", "end_task",
                    "_poll_log_queue", "write_log", "_build_ui", "_set_task_buttons"]
    need_attr = ["task", "log_queue", "cmd_queue", "stop_event",
                 "backend_process", "game_windows", "window_ready"]
    print("  -- UI (PyQt5) --")
    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # 无头渲染
        from UI.ui_main import UI
        ok = inspect.isclass(UI)
        print(f"    {PASS if ok else FAIL} UI 是 class: {ok}（真实 import，基类 {UI.__bases__[0].__name__}）")
        for m in need_methods:
            good = callable(getattr(UI, m, None))
            ok &= good
            print(f"    {PASS if good else FAIL} UI.{m}()")
        _, _, attrs = _static_class_info(UI_FILE, "UI")
        for a in need_attr:
            good = a in attrs
            ok &= good
            print(f"    {PASS if good else FAIL} self.{a}")
        return ok
    except Exception as exc:
        print(f"    {SKIP} UI 无法 import（{type(exc).__name__}: {exc}），改用 AST 静态判定")
        is_cls, methods, attrs = _static_class_info(UI_FILE, "UI")
        ok = is_cls
        print(f"    {PASS if is_cls else FAIL} UI 是 class: {is_cls}")
        for m in need_methods:
            good = m in methods
            ok &= good
            print(f"    {PASS if good else FAIL} UI.{m}()")
        for a in need_attr:
            good = a in attrs
            ok &= good
            print(f"    {PASS if good else FAIL} self.{a}")
        return ok


def verify_classes():
    hr("验证 1：backend 和 ui 是否为 class")
    ok = _check_ui()

    print()
    try:
        from backend.backend_main import Backend
        good = inspect.isclass(Backend)
        print(f"  {PASS if good else FAIL} Backend 是 class: {good}   (已真实 import)")
    except Exception as exc:
        print(f"  {FAIL} Backend import 失败: {exc}")
        return False

    from backend.backend_main import Backend
    print("  -- Backend 方法 --")
    for m in ["__init__", "init_model", "main", "poll_stop", "log",
              "zhuabaobao", "paohuan", "paoyu", "datu", "shimen", "end_task"]:
        good = callable(getattr(Backend, m, None))
        ok &= good
        print(f"    {PASS if good else FAIL} Backend.{m}()")

    tmap = getattr(Backend, "TASK_MAP", {})
    expect = {"抓宝宝": "zhuabaobao", "跑环": "paohuan", "跑玉": "paoyu",
              "打图": "datu", "师门": "shimen", "结束任务": "end_task"}
    print("  -- 任务映射（TASK_MAP value 为函数对象，比对 __name__）--")
    good = all(getattr(tmap.get(k), "__name__", None) == v for k, v in expect.items())
    ok &= good
    for k, v in expect.items():
        got = getattr(tmap.get(k), "__name__", None)
        hit = got == v
        print(f"    {PASS if hit else FAIL} '{k}' -> {v}()" + ("" if hit else f"  实际: {got}"))

    print(f"\n  结论: 验证 1 {'通过' if ok else '失败'}")
    return ok


# ══════════════════════════════════════════════════════════════════
#  验证 2：子进程 init_model -> log_queue 管道 -> UI Console
# ══════════════════════════════════════════════════════════════════
def verify_pipeline():
    hr("验证 2：init_model 三模型加载信息是否经管道送达 UI Console")
    from backend.backend_main import backend_entry

    ctx = multiprocessing.get_context("spawn")
    log_queue, cmd_queue, stop_event = ctx.Queue(), ctx.Queue(), ctx.Event()
    # 用仍是占位实现的「师门」做管道验证，避免真的去操作游戏键鼠
    proc = ctx.Process(target=backend_entry,
                       args=("师门", log_queue, cmd_queue, stop_event), daemon=True)
    print("  ▶ 启动后端子进程 task='师门'（同 UI 的 spawn 方式）...")
    t0 = time.time()
    proc.start()

    messages = []
    deadline = time.time() + 240
    while time.time() < deadline:
        try:
            messages.append(log_queue.get(timeout=1.0))
        except pyqueue.Empty:
            if not proc.is_alive():
                time.sleep(0.5)
                try:
                    while True:
                        messages.append(log_queue.get_nowait())
                except Exception:
                    pass
                break
    proc.join(timeout=5)
    print(f"  ⏱  子进程 exitcode={proc.exitcode}  耗时 {time.time()-t0:.1f}s")
    print(f"  📥 经进程管道共收到 {len(messages)} 条日志")

    joined = "\n".join(m for _, m in messages)
    checks = [
        ("验证码模型 code.pt", "code.pt" in joined),
        ("鼠标模型 mouse.pt", "mouse.pt" in joined),
        ("OCR 模型", "OCR" in joined),
        ("加载结果汇总", "模型加载完成" in joined),
        ("任务分发入口 main", "开始执行任务" in joined),
    ]
    print("\n  -- 管道日志内容校验 --")
    ok = True
    for desc, good in checks:
        ok &= good
        print(f"    {PASS if good else FAIL} 含「{desc}」")

    print("\n  -- 管道实际收到的完整日志 --")
    for level, msg in messages:
        print(f"      [{level:<7}] {msg}")

    # 真实渲染到 UI 的 Console 控件并读回文本
    print("\n  -- 写入 UI Console 校验（PyQt5 offscreen）--")
    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        from UI.ui_main import UI
        app = QApplication.instance() or QApplication(sys.argv)
        ui = UI(app)
        ui._running = False                 # 停掉定时轮询，手动驱动
        for level, msg in messages:
            ui.write_log(msg, level)
        text = ui.console.toPlainText()
        allin = ("code.pt" in text) and ("mouse.pt" in text) and ("OCR" in text)
        ok &= allin
        print(f"    {PASS if allin else FAIL} 三条模型加载信息已渲染进 UI Console 控件")
        print("\n    ---- Console 实际内容 ----")
        for line in text.strip().splitlines():
            print(f"      | {line}")
        ui.close()
    except Exception as exc:
        print(f"    {FAIL} 创建 UI Console 失败: {type(exc).__name__}: {exc}")
        ok = False

    print(f"\n  结论: 验证 2 {'通过' if ok else '失败'}")
    return ok


def main():
    ok1 = verify_classes()
    ok2 = verify_pipeline()
    hr("总览")
    print(f"  验证 1 (class 化)       : {'通过' if ok1 else '失败'}")
    print(f"  验证 2 (管道 -> Console): {'通过' if ok2 else '失败'}")
    print(f"  总体                    : {'全部通过' if ok1 and ok2 else '存在失败项'}")
    return 0 if (ok1 and ok2) else 1


if __name__ == "__main__":
    sys.exit(main())
