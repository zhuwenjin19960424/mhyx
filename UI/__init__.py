# -*- coding: utf-8 -*-
"""
UI 界面包：以 class 形式承载面板与日志管道。

对外入口:
    from UI.ui_main import UI
    ui = UI(root)          # 或 UI() 自行创建 Tk 根窗口
    ui.root.mainloop()
"""
from .ui_main import UI

__all__ = ["UI"]
