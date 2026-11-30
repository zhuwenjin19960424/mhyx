# -*- coding: utf-8 -*-
"""
sub_function 业务通用工具包

保留内容:
- tool.py —— 业务层通用能力：截图 / 鼠标闭环移动 / OCR 找字移动 / 战斗判断。

已移除（迁移到 backend/backend_main.py 的 Backend 类，按 TASK_MAP 分发）:
- 旧的散函数业务模块 init_env / paohuan / paoyu / datu / shimen / start_task / end_task
- 旧的占位模块 _base.py / zhuabaobao.py（其中的宝宝名单已迁为 Backend 侧 BAOBAO_DICT）
- 旧的 FUNCTION_MAP（入口改为 Backend.main(task)）
"""

from . import tool

__all__ = ["tool"]
