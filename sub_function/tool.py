# -*- coding: utf-8 -*-
"""
@version: 重构版（对齐 drive 层接口）
@time: 2026/9/14

sub_function/tool.py —— 业务层通用工具：截图 / 鼠标移动 / 战斗判断

依赖（均在 drive 层，已与本项目环境对齐）:
- drive.win_capture.find_game_windows() : 返回 {id: (left,top,right,bottom)} 所有梦幻西游窗口
- drive.win_capture.grab_region(box)    : 按 box 区域截图，返回 PIL.Image
- drive.infer_yolo.predict(src, model)  : YOLO 推理（鼠标模型/验证码模型），返回扁平列表
- drive.infer_ocr.ocr(img)             : OCR，返回 [["文字",[cx,cy],[w,h]], ...]
- drive.interception_wrapper            : 键鼠设备（相对移动 / 组合键）

关于"游戏偏移"的关键修正（用户实测发现：系统光标已到位，但游戏内显示没点到 NPC）:
- 用【鼠标模型】识别游戏截图里"当前光标"的位置 (cx, cy)，它与目标点同处截图坐标系；
- 计算 delta = 目标 - 当前光标，调用 interception 的 relative_move（已对 0.625 缩放补偿）做相对移动；
- 重复 3 次形成闭环，使鼠标模型看到的光标逐步收敛到目标 —— 这绕开了"游戏内坐标映射偏移"，
  不再依赖绝对坐标换算。
- 鼠标模型给出的 (cx, cy) 是"游戏截图"坐标系，缺少窗口左上角偏移；需要换算成真实屏幕坐标时
  加上窗口 box 的 (left, top) 即可：screen = (cx + box[0], cy + box[1])。相对移动里该偏移会自动抵消，
  因此闭环内部无需手动加偏移。
"""
import os
import random
import time
from pathlib import Path

import cv2
import numpy as np

# ── 拟人化节奏参数（模拟正常人操作鼠标的水平）──
# 单一固定延时容易形成机械特征，这里统一用区间随机。
HUMAN_MOVE_INTERVAL = (0.14, 0.34)   # 闭环每一步之间的停顿
HUMAN_CLICK_BEFORE  = (0.06, 0.16)   # 点击前把光标停稳的时间
HUMAN_CLICK_AFTER   = (0.05, 0.12)   # 点击后的短暂松手间隙


def _human_sleep(rng=HUMAN_CLICK_BEFORE):
    """按区间随机睡一小会儿，模拟真人操作节奏。"""
    time.sleep(random.uniform(*rng))

# ── 项目根目录 (sub_function/ 的上一级 = E:\\codex_result) ──
_ROOT = Path(__file__).resolve().parents[1]

# 模型与模板（中文名：鼠标模型=mouse.pt，验证码模型=code.pt）
MOUSE_MODEL = str(_ROOT / "model" / "mouse.pt")
CODE_MODEL = str(_ROOT / "model" / "code.pt")
# 战斗确认模板：resource/战斗确认.png（cv2.matchTemplate 用的灰度小图）
TEMPLATE_BATTLE = str(_ROOT / "resource" / "战斗确认.png")

# ═══════════════════════════════════════════════════════════════════
#  模板匹配参数表（2026-11-18 用 resource/testdata 实测标定）
#
#  业务里调 match_template / match_template_by_name 时直接用这张表的参数，
#  不要再手工试阈值。key = resource/ 下的模板文件名。
#      threshold : 实测最佳匹配阈值
#      use_color : 是否用彩色 BGR 匹配（同形状不同颜色必须 True）
# ═══════════════════════════════════════════════════════════════════
TEMPLATE_PARAMS = {
    # ── 合成旗坐标点（地图上的红色图钉，12×14）──
    # 实测 7/7 全中、零误检；真目标 0.988~0.992，误检 0.857~0.895 → 0.90 正好卡断层。
    # 灰度 0.90 会有 4 个 UI 误检（顶部头像/底部技能栏），必须 use_color=True。
    "合成旗坐标点.jpg": {"threshold": 0.90, "use_color": True},

    # ── 合成旗（背包里的彩色旗子）──
    # 实测（非战斗背包）：彩色 0.90 → 红1 / 绿3 / 蓝5 / 黄3 / 紫1 全对。
    # 灰度会把红/蓝等亮度接近的颜色互相误命中（各报 10 处）；彩色 0.95 又会漏（蓝色只报 2/5）。
    "红色合成旗.jpg": {"threshold": 0.90, "use_color": True},
    "绿色合成旗.jpg": {"threshold": 0.90, "use_color": True},
    "蓝色合成旗.jpg": {"threshold": 0.90, "use_color": True},
    "黄色合成旗.jpg": {"threshold": 0.90, "use_color": True},
    "紫色合成旗.jpg": {"threshold": 0.90, "use_color": True},
    # 粉色合成旗（实时背包实测修正）：
    #   testdata 上彩色 0.90 命中 (431,257)；
    #   但**实时截图**里彩色只有 0.790（不达标），灰度 0.955 才稳定命中 (161,407)。
    #   原因：模板取自 testdata 的背包光照，实时背包格子背景更暗，彩色分量被拉低。
    #   → 业务里用灰度 0.90（实测同帧次优仅 0.777，断层干净）。
    "粉色合成旗.jpg": {"threshold": 0.90, "use_color": False},

    # ── 操作栏（战斗右侧指令条：法术/法宝/…/捕捉/逃跑）──
    # 实测：灰度 0.980 / 彩色 0.978，唯一命中 (538,240)，模板 57×307。
    # 用途：判断是否处于"指令阶段"，并据此定位底部的【逃跑】按钮。
    "操作栏.jpg": {"threshold": 0.90, "use_color": False},

    # ── 地图传送（大雁塔旁的传送阵图标，21×11）──
    # 实地图 0.9797 命中；野外无传送阵的图最高仅 0.50，能正确拒绝。灰度足够。
    "地图传送.jpg": {"threshold": 0.80, "use_color": False},


    # ── 商会总管（NPC 头部裁剪，26×39）⚠️ 不可靠 ──
    # 位置正确（278,90），但被玩家/名字文字遮挡，最高只有 0.696，0.8 无法命中。
    # 这里的 0.65 仅为兜底值，实际使用务必配合位置校验，或换无遮挡的模板。
    "商会总管.jpg": {"threshold": 0.65, "use_color": False,
                     "note": "⚠️ 遮挡严重，0.65 仅兜底，需配合位置校验"},
}

# ── 蓝色传送光效检测参数（HSV；OpenCV 色相范围 0~180）──
# 传送光效是动画：截到的帧常常只有半截蓝色弧线，且会被技能栏/文字遮挡，
# 模板匹配在这种帧上最高只有 0.51（与真实位置相关系数≈0），故改用颜色+连通域。
# 实测标定：传送2 蓝环 94×45 / area 1104；传送3 蓝环 110×51 / area 1750。
TELEPORT_BLUE_HSV_LOW = (85, 140, 140)
TELEPORT_BLUE_HSV_HIGH = (130, 255, 255)

# 截图缓存目录（鼠标模型推理需要图片文件路径，临时落盘用）
_CONSOLE_DIR = _ROOT / "console_log"
_MOUSE_INPUT = str(_CONSOLE_DIR / "_mouse_input.png")

# 默认相对移动缩放（interception.dll 实测 ~0.625），换机/DPI 变化时调整
_DEFAULT_SCALE = 0.625

# OCR 命中文字后，目标点击坐标相对 OCR 中心的 Y 方向补偿。
# 用户实测约定：OCR 返回的文字中心点偏下，取 (cx, cy + OCR_Y_OFFSET) 作为点击点更贴合可交互目标，
# 因此默认 -10（即上移 10 像素）。改这里即可全局调整该补偿量，所有走 OCR 的移动统一生效。
OCR_Y_OFFSET = -10


# ═══════════════════════════════════════════════════════════════════
#  1) 截图功能：输入 box 坐标，输出该坐标对应的截图
# ═══════════════════════════════════════════════════════════════════
def screenshot(box, save_path=None):
    """按 box=(left, top, right, bottom) 区域截图，返回 PIL.Image(RGB)。

    box 通常来自 drive.win_capture.find_game_windows() 的返回值。

    实现说明：优先用 PrintWindow 抓"窗口自绘内容"（不受前景遮挡窗口影响，
    之前用 ImageGrab.grab 抓屏幕区域时，一旦代码/终端窗口盖在游戏上就会截到遮挡物），
    再裁剪到 box 区域；仅在窗口句柄不可用或抓空时退回 ImageGrab 兜底。

    :param box:       屏幕物理像素矩形 (left, top, right, bottom)
    :param save_path: 可选，落盘路径（调试用）
    :return:          PIL.Image
    """
    from drive.win_capture import capture_window, get_window_rect, _game_windows_cache

    # 反查包含 box 的窗口 hwnd
    hwnd = None
    for _wid, h in _game_windows_cache.items():
        try:
            r = get_window_rect(h)
        except Exception:
            continue
        if r[0] <= box[0] and r[1] <= box[1] and r[2] >= box[2] and r[3] >= box[3]:
            hwnd = h
            break
    if hwnd is not None:
        try:
            img, rect = capture_window(hwnd)
            if img is not None:
                left = box[0] - rect[0]
                top = box[1] - rect[1]
                img = img.crop((left, top, left + (box[2] - box[0]), top + (box[3] - box[1])))
                if save_path:
                    os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
                    img.save(save_path)
                return img
        except Exception:
            pass
    # 兜底：直接抓屏幕区域
    from PIL import ImageGrab
    img = ImageGrab.grab((box[0], box[1], box[2], box[3]))
    if save_path:
        os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
        img.save(save_path)
    return img


# ═══════════════════════════════════════════════════════════════════
#  2) 鼠标移动功能：闭环修正游戏偏移
# ═══════════════════════════════════════════════════════════════════
def _parse_first_point(dets):
    """从 predict 的扁平列表 ["名称",[cx,cy], "名称",[cx,cy], ...] 取第一个检测中心点。

    :return: (cx, cy) 或 None（无检测）
    """
    if not dets:
        return None
    # 扁平列表按 ["name", [cx, cy]] 成对，取第一对的中心
    for i in range(0, len(dets) - 1, 2):
        point = dets[i + 1]
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            return (int(round(point[0])), int(round(point[1])))
    return None


def mouse_move(x, y, window_id=0, repeat=3, scale=_DEFAULT_SCALE,
               conf=0.5, click=False, interval=0.35, y_offset=0):
    """把鼠标移动到游戏截图坐标 (x, y)，闭环修正游戏偏移。

    流程（每次迭代）:
      1. 按 box 截取游戏窗口画面；
      2. 鼠标模型识别"当前光标"在截图中的位置 (cur_x, cur_y)；
      3. delta = (x - cur_x, y - cur_y)，调用 relative_move 做相对移动
         （relative_move 已对 interception 的 0.625 缩放做补偿）；
      4. 重复 repeat 次，使光标收敛到 (x, y)。

    :param x, y:        目标点（游戏截图坐标系，与 OCR 输出同一体系）
    :param window_id:   find_game_windows() 返回的窗口 id（默认 0）
    :param repeat:      闭环迭代次数（默认 3）
    :param scale:       interception 相对移动缩放补偿（默认 0.625）
    :param conf:        鼠标模型置信度阈值（默认 0.6）
    :param click:       收敛后是否补一次左键点击（默认 False）
    :param interval:    每次迭代后的等待(秒)
    :return:            dict，含最终偏差信息：
                       {"target_screen":(sx,sy), "final_cursor":(ax,ay),
                        "err":float, "converged":bool, "iters":int}
    """
    from drive.win_capture import find_game_windows, get_hwnd_by_id, bring_to_top
    from drive import get_device
    from drive.infer_yolo import predict

    wins = find_game_windows()
    if window_id not in wins:
        raise LookupError(f"窗口 id={window_id} 不存在，当前匹配 {len(wins)} 个窗口")
    box = wins[window_id]                 # (left, top, right, bottom)
    left, top = box[0], box[1]

    # OCR/业务层传入的 (x, y) 通常是识别中心；y_offset 用于把点击点上移/下移若干像素
    # （项目实测约定 OCR_Y_OFFSET=-10：OCR 中心偏下，上移 10px 命中更准）
    if y_offset:
        y = y + y_offset

    # 把窗口带到前台，保证截图抓到的是游戏内容
    hwnd = get_hwnd_by_id(window_id)
    if hwnd is not None:
        try:
            bring_to_top(hwnd, wait=0.2)
        except Exception:
            pass

    dev = get_device()
    if dev is None:
        raise RuntimeError("键鼠设备不可用（请确认 Interception 驱动已安装，并以非沙箱运行）")

    os.makedirs(_CONSOLE_DIR, exist_ok=True)

    # ── 进入闭环前：无条件把系统光标送到窗口中心并等待游戏渲染 ──
    #    （梦幻西游把光标画进帧缓冲，只有系统光标在窗口内且窗口激活，游戏才渲染光标；
    #      从中心出发能保证后续相对移动始终在窗口内、不会把光标推出边界导致游戏光标卡死）
    cx0, cy0 = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    try:
        dev.move_to_screen(cx0, cy0)
        time.sleep(0.5)
    except Exception:
        pass

    final_cursor = None
    final_game_cursor = None
    converged = False
    iters = 0
    margin = 30                      # 安全边距：光标位置 clamp 到窗口内此边距内
    right, bottom = box[2], box[3]
    for it in range(repeat):
        iters = it + 1
        # 出发前确保系统光标仍在窗口内（上一轮大步移动可能推出边界）
        cur_sys = dev.get_position()
        if not (box[0] <= cur_sys[0] <= right and box[1] <= cur_sys[1] <= bottom):
            try:
                dev.move_to_screen(cx0, cy0)
                time.sleep(0.3)
                cur_sys = dev.get_position()
            except Exception:
                pass
        img = screenshot(box, save_path=None)
        img.save(_MOUSE_INPUT)
        try:
            dets = predict(_MOUSE_INPUT, MOUSE_MODEL, conf=conf)
        except Exception as e:
            print(f"    [mouse_move] 鼠标模型推理异常: {e}")
            dets = []
        cur = _parse_first_point(dets)
        if cur is None:
            print(f"    [mouse_move] 第{iters}次：未识别到光标，回中心重试")
            try:
                dev.move_to_screen(cx0, cy0)
                time.sleep(0.3)
            except Exception:
                pass
            continue
        final_game_cursor = cur
        dx = x - cur[0]
        dy = y - cur[1]
        # 预判移动后系统光标位置，clamp 到窗口内安全区，防止推出边界导致游戏光标卡死
        nx = cur_sys[0] + dx
        ny = cur_sys[1] + dy
        nx = max(left + margin, min(right - margin, nx))
        ny = max(top + margin, min(bottom - margin, ny))
        mdx = nx - cur_sys[0]
        mdy = ny - cur_sys[1]
        dev.relative_move(mdx, mdy, scale=scale)
        # 每步停顿随机化（0.6~1.0 倍），避免固定节奏
        _human_sleep((interval * 0.6, interval * 1.0))
        final_cursor = dev.get_position()
        # 收敛判据用"游戏内渲染光标"距目标：系统光标与游戏显示有约 40px 偏移，
        # 用系统光标 err 判收敛会恒 ~40px、永远不收敛、点击永远不触发。
        gerr_cur = ((cur[0] - x) ** 2 + (cur[1] - y) ** 2) ** 0.5
        print(f"    [mouse_move] 第{iters}次 游戏光标({cur[0]},{cur[1]})->目标({x},{y}) "
              f"delta({dx:+d},{dy:+d}) 系统屏幕{final_cursor} 游戏光标距目标{gerr_cur:.1f}px")
        if gerr_cur <= 6:
            converged = True
            break

    target_screen = (int(round(x + left)), int(round(y + top)))
    if final_cursor is not None:
        err = ((final_cursor[0] - target_screen[0]) ** 2 +
               (final_cursor[1] - target_screen[1]) ** 2) ** 0.5
    else:
        err = float("inf")

    # 闭环后再截一帧，用鼠标模型复核"游戏内光标"最终落在哪（相对目标坐标）
    try:
        img = screenshot(box, save_path=None)
        img.save(_MOUSE_INPUT)
        dets = predict(_MOUSE_INPUT, MOUSE_MODEL, conf=conf)
        final_game_cursor = _parse_first_point(dets) or final_game_cursor
    except Exception:
        pass
    if final_game_cursor is not None:
        gerr = ((final_game_cursor[0] - x) ** 2 + (final_game_cursor[1] - y) ** 2) ** 0.5
        print(f"    [mouse_move] 终态游戏光标截图({final_game_cursor[0]},{final_game_cursor[1]}) "
              f"距目标({x},{y}) {gerr:.1f}px")
        # 闭环后复核到位即判收敛（循环内检查的是移动前位置，最后一次移动后可能已到位
        # 但循环已结束，故在此用终态结果兜底）
        if gerr <= 6:
            converged = True

    if click and converged:
        # 关键：interception 的 click 以"系统光标"位置判定落点，而上面的闭环对准的是
        # "游戏渲染光标"，两者实测偏差 (19,6) ~ (-8,8)px。对 12x14 的坐标点、
        # 20x20 的关闭按钮这类小目标，不补偿必然点偏（实测点了 7 次都不传送）。
        sys_cur = dev.get_position()
        dev.relative_move(target_screen[0] - sys_cur[0], target_screen[1] - sys_cur[1])
        time.sleep(0.12)
        dev.click("left")

    return {
        "target_screen": target_screen,
        "final_cursor": final_cursor,
        "final_game_cursor": final_game_cursor,
        "err": err,
        "converged": converged,
        "iters": iters,
    }


def click_at(x, y, button="left", window_id=0, conf=0.5, y_offset=0):
    """移动到游戏截图坐标 (x, y) 并点击（支持左键/右键）。

    与 mouse_move(click=True) 的区别：可指定鼠标键，且**每次点击前都把系统光标
    补偿到目标点**。原因：interception 的 click 按系统光标位置判定落点，
    而 mouse.pt 闭环对准的是游戏渲染光标，两者实测有 10~20px 偏差。

    典型用途：背包里右键使用道具、点击地图上的小坐标点、关闭窗口。

    :param x, y:     目标点（游戏截图坐标系，与 OCR / match_template 输出一致）
    :param button:   "left" 或 "right"
    :param window_id: 窗口 id
    :param conf:    鼠标模型置信度
    :param y_offset: 额外 Y 偏移（OCR 结果可传 -10）
    :return:        mouse_move 的返回 dict，附加 "clicked": True/False
    """
    from drive.win_capture import find_game_windows
    from drive import get_device

    wins = find_game_windows()
    if window_id not in wins:
        raise LookupError(f"窗口 id={window_id} 不存在，当前匹配 {len(wins)} 个窗口")
    box = wins[window_id]

    res = mouse_move(x, y, window_id=window_id, conf=conf, y_offset=y_offset)
    if not res["converged"]:
        print(f"    [click_at] 未收敛（游戏光标距目标 {res['err']:.1f}px），仍尝试点击")
    if button not in ("left", "right"):
        raise ValueError(f"不支持的鼠标键: {button}")

    dev = get_device()
    tx, ty = int(round(x + box[0])), int(round(y + box[1]))
    if y_offset:
        ty += y_offset
    sys_cur = dev.get_position()
    dev.relative_move(tx - sys_cur[0], ty - sys_cur[1])
    _human_sleep()          # 停稳 60~160ms 再按下
    dev.click(button)
    _human_sleep(HUMAN_CLICK_AFTER)
    res["clicked"] = True
    res["click_button"] = button
    return res


def click_here(x, y, button="left", window_id=0):
    """在**当前已定位的位置**单击一次，不重新闭环，只做系统光标补偿。

    用途：同一个目标要连点多次时（如 ALT+G 之后「左键执行捕捉 + 右键取消
    捕捉状态」），每点一次都跑一遍 mouse.pt 闭环会白花 1~2 秒，
    而捕捉窗口只有几秒，必须省掉这部分。

    前提：调用前已经用 mouse_move / click_at 定位到 (x, y)。

    :param x, y:      目标点（游戏截图坐标系）
    :param button:    "left" / "right"
    :param window_id: 窗口 id
    :return:          True
    """
    from drive.win_capture import find_game_windows
    from drive import get_device

    wins = find_game_windows()
    if window_id not in wins:
        raise LookupError(f"窗口 id={window_id} 不存在，当前匹配 {len(wins)} 个窗口")
    if button not in ("left", "right"):
        raise ValueError(f"不支持的鼠标键: {button}")

    box = wins[window_id]
    dev = get_device()
    tx, ty = int(round(x + box[0])), int(round(y + box[1]))
    sys_cur = dev.get_position()
    dev.relative_move(tx - sys_cur[0], ty - sys_cur[1])
    _human_sleep()
    dev.click(button)
    _human_sleep(HUMAN_CLICK_AFTER)
    return True


def hide_obstruction(use_f9=False, window_id=0, wait=0.7):
    """隐藏场景遮挡（实测结论，仅非战斗时使用）。

    - **Alt+H**：隐藏摆摊招牌 / 招牌文字，效果最明显，按一次即可。
    - **F9**   ：切换玩家/召唤兽**名字**显示，是 toggle（按 2 次隐藏、3 次又显示）；
                 只有确实被名字淹没时才 press，否则会把名字重新打开。

    使用时机：
      - 场景类识别（找传送阵 / 找 NPC / 找怪物名）前，或识别失败兜底时；
      - 背包、战斗界面是固定 UI，**不要**调用。

    :param use_f9:  是否先按一次 F9 隐藏玩家名字
    :param window_id: 窗口 id
    :param wait:    按键后等待秒数
    :return:        实际操作描述字符串
    """
    from drive.win_capture import find_game_windows, get_hwnd_by_id, bring_to_top
    from drive import get_device

    wins = find_game_windows()
    if window_id not in wins:
        raise LookupError(f"窗口 id={window_id} 不存在，当前匹配 {len(wins)} 个窗口")
    hwnd = get_hwnd_by_id(window_id)
    if hwnd is not None:
        try:
            bring_to_top(hwnd, wait=0.15)
        except Exception:
            pass

    dev = get_device()
    box = wins[window_id]
    # 光标先归到窗口左侧，避免挡住要识别的目标
    try:
        dev.move_to_screen(box[0] + 20, box[1] + 20)
        time.sleep(0.1)
    except Exception:
        pass

    if use_f9:
        dev.key_press("F9")
        time.sleep(wait * 0.6)
    dev.key_combo("ALT", "H")
    time.sleep(wait)
    return f"Alt+H{' + F9' if use_f9 else ''}"


def match_or_unhide(img, template_img, use_f9=False, window_id=0, **kwargs):
    """先匹配；未命中且不在战斗中时，自动隐藏遮挡再匹配一次。

    :param img:          游戏截图（PIL.Image），可为 None（重新截）
    :param template_img: 模板（路径 / PIL.Image）
    :param use_f9:       兜底时是否同时按 F9
    :param window_id:    窗口 id
    :param kwargs:       透传给 match_template（threshold / max_matches / use_color）
    :return:             match_template 的返回，或 None
    """
    from drive.win_capture import find_game_windows

    img = img if img is not None else screenshot(find_game_windows()[window_id])
    hit = match_template(img, template_img, **kwargs)
    if hit is not None:
        return hit
    if check_fight(img):
        return None                       # 战斗中不按键，避免误触
    hide_obstruction(use_f9=use_f9, window_id=window_id)
    img2 = screenshot(find_game_windows()[window_id])
    return match_template(img2, template_img, **kwargs)


def find_text_center(results, target, fuzzy=True):
    """在 OCR 结果 [["文字",[cx,cy],[w,h]], ...] 中查找目标文字的中心坐标。

    :param results: drive.infer_ocr.ocr() 的返回值
    :param target:  目标文字（可含空格/全角空格，会被规范化后匹配）
    :param fuzzy:   True=包含匹配（目标含于结果或结果含于目标），False=精确匹配
    :return:        (matched_text, (cx, cy)) 或 None
    """
    tgt = target.replace(" ", "").replace("　", "")
    for text, center, _size in results:
        t = text.replace(" ", "").replace("　", "")
        if fuzzy:
            if tgt in t or t in tgt:
                return text, (int(center[0]), int(center[1]))
        else:
            if t == tgt:
                return text, (int(center[0]), int(center[1]))
    return None


def move_to_ocr_text(target, window_id=0, y_offset=OCR_Y_OFFSET, repeat=6,
                     conf=0.5, click=False, interval=0.3, fuzzy=True,
                     save_before=None, save_after=None):
    """OCR 识别目标文字 -> (cx, cy + y_offset) 作为目标 -> 闭环移动（可选点击）。
    用来点击捕捉宝宝或者点击NPC
    封装「截图 -> OCR -> 找文字 -> Y 偏移 -> 移动」整条业务链路，Y-10 是项目实测约定
    （OCR 中心偏下，上移 10px 命中更准）；默认不点击，安全可复用。

    :param target:       目标文字
    :param window_id:    find_game_windows() 返回的窗口 id（默认 0）
    :param y_offset:     OCR 中心到点击点的 Y 补偿，默认 OCR_Y_OFFSET=-10
    :param repeat/conf/click/interval: 透传给 mouse_move
    :param fuzzy:        OCR 文字匹配是否模糊
    :param save_before/save_after: 可选，移动前后截图落盘路径
    :return:             命中信息 + mouse_move 返回，dict：
                        {"found","matched_text","ocr_center","target", **mouse_move结果}
    """
    from drive.win_capture import find_game_windows, bring_to_top, get_hwnd_by_id
    from drive.infer_ocr import ocr

    wins = find_game_windows()
    if window_id not in wins:
        raise LookupError(f"窗口 id={window_id} 不存在，当前匹配 {len(wins)} 个窗口")
    box = wins[window_id]
    hwnd = get_hwnd_by_id(window_id)
    if hwnd is not None:
        try:
            bring_to_top(hwnd, wait=0.2)
        except Exception:
            pass

    img = screenshot(box, save_path=save_before)
    arr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    results = ocr(arr)

    hit = find_text_center(results, target, fuzzy=fuzzy)
    if hit is None:
        print(f"    [move_to_ocr_text] OCR 未找到「{target}」")
        return {"found": False, "matched_text": None, "ocr_center": None,
                "target": None, "target_screen": None, "final_cursor": None,
                "final_game_cursor": None, "err": float("inf"),
                "converged": False, "iters": 0}

    matched_text, (cx, cy) = hit
    tx, ty = cx, cy + y_offset
    print(f"    [move_to_ocr_text] 命中「{matched_text}」OCR中心({cx},{cy}) "
          f"-> 目标(tx,ty)=({tx},{ty}) (y_offset={y_offset})")

    res = mouse_move(tx, ty, window_id=window_id, repeat=repeat, conf=conf,
                     click=click, interval=interval)
    if save_after:
        screenshot(box, save_path=save_after)
    res.update({
        "found": True,
        "matched_text": matched_text,
        "ocr_center": (cx, cy),
        "target": (tx, ty),
    })
    return res


# ═══════════════════════════════════════════════════════════════════
#  3) 图片比对定位（通用模板匹配） + 战斗判断
# ═══════════════════════════════════════════════════════════════════
def _to_gray(img, name="img"):
    """把 PIL.Image / numpy 数组 / 图片路径统一转成灰度 uint8 数组。

    注意：img 与模板图建议用同一种来源（都用 PIL 或都用 cv2 读入的数组），
    否则彩色转灰度的通道顺序（RGB / BGR）不一致会轻微影响匹配度。
    """
    if isinstance(img, (str, os.PathLike)):
        path = str(img)
        if not os.path.exists(path):
            raise FileNotFoundError(f"{name} 不存在: {path}")
        # 注意：Windows 下 cv2.imread 读不了含中文的路径（会静默返回 None），
        # 必须先用 np.fromfile 读字节，再 cv2.imdecode 解码。
        data = np.fromfile(path, dtype=np.uint8)
        arr = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        if arr is None:
            raise FileNotFoundError(f"{name} 无法解码: {path}")
        return arr
    if hasattr(img, "convert") and hasattr(img, "size"):     # PIL.Image
        return np.array(img.convert("L"))
    arr = np.asarray(img)
    if arr.ndim == 3:
        code = cv2.COLOR_BGRA2GRAY if arr.shape[2] == 4 else cv2.COLOR_BGR2GRAY
        arr = cv2.cvtColor(arr, code)
    if arr.dtype != np.uint8:
        arr = arr.astype(np.uint8)
    return arr


def _to_bgr(img, name="img"):
    """把 PIL.Image / numpy 数组 / 图片路径统一转成 BGR uint8 三通道数组。"""
    if isinstance(img, (str, os.PathLike)):
        path = str(img)
        if not os.path.exists(path):
            raise FileNotFoundError(f"{name} 不存在: {path}")
        data = np.fromfile(path, dtype=np.uint8)
        arr = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if arr is None:
            raise FileNotFoundError(f"{name} 无法解码: {path}")
        return arr
    if hasattr(img, "convert") and hasattr(img, "size"):     # PIL.Image
        return cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    arr = np.asarray(img)
    if arr.ndim == 2:
        arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    elif arr.ndim == 3 and arr.shape[2] == 4:
        arr = cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
    if arr.dtype != np.uint8:
        arr = arr.astype(np.uint8)
    return arr


def match_template(img, template_img, threshold=0.8, max_matches=10, use_color=False):
    """在大图 img 中定位模板图 template_img，返回匹配到的**位置**（不只是布尔）。

    从 check_fight 的模板匹配逻辑剥离而来，做成通用「图片比对定位」原语：
    同一张截图 + 多个不同模板（如各 NPC 的名字/头像小图）逐个调用，
    即可得到每个模板在截图中的坐标，用于 NPC 识别与后续点击。

    :param img:          被搜索的大图：PIL.Image / numpy 数组 / 图片路径
    :param template_img: 模板图：PIL.Image / numpy 数组 / 图片路径
    :param threshold:    匹配度阈值（默认 0.8），低于该值视为未命中
    :param max_matches:  最多返回多少处互不重叠的匹配（默认 10；
                         同一模板在画面里出现多次时，可拿到全部位置）
    :param use_color:    False=灰度匹配（默认，快）；True=彩色 BGR 匹配。
                         **同形状不同颜色**的图标（如红/绿/蓝/紫合成旗）必须用 True，
                         否则灰度会把颜色差异抹平、导致不同颜色互相误命中。
    :return: None（无匹配）或 dict：
             {
               "center":        (cx, cy),  # 最佳匹配中心，与 img 同一坐标系
               "score":         float,     # 最佳匹配度
               "matches":       [          # 所有 >= threshold 且互不重叠的匹配，按分数降序
                   {"center": (cx, cy), "score": float},
                   ...
               ],
               "template_size": (w, h),
             }
    """
    reader = _to_bgr if use_color else _to_gray
    live = reader(img, "img")
    templ = reader(template_img, "template_img")

    th, tw = templ.shape[:2]
    gh, gw = live.shape[:2]
    if th == 0 or tw == 0:
        raise ValueError("模板图为空")
    if th > gh or tw > gw:                                   # 模板比截图大，不可能命中
        print(f"    [match_template] 模板({tw}x{th}) 大于截图({gw}x{gh})，跳过")
        return None

    res = cv2.matchTemplate(live, templ, cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(res >= threshold)
    if len(xs) == 0:
        _, max_val, _, _ = cv2.minMaxLoc(res)
        print(f"    [match_template] 未命中：最高匹配度 {max_val:.3f} < 阈值 {threshold}")
        return None

    # 按分数降序贪心去重：中心距离不足模板一半尺寸的视为同一处，抑制掉
    order = np.argsort(res[ys, xs])[::-1]
    kept = []
    for i in order:
        x, y = int(xs[i]), int(ys[i])
        if any(abs(x - kx) < tw * 0.5 and abs(y - ky) < th * 0.5
               for kx, ky, _ in kept):
            continue
        kept.append((x, y, float(res[y, x])))
        if len(kept) >= max_matches:
            break

    matches = [{
        "center": (x + tw // 2, y + th // 2),
        "score": round(score, 4),
    } for x, y, score in kept]

    best = matches[0]
    print(f"    [match_template] 命中 {len(matches)} 处，最佳 匹配度={best['score']:.3f} "
          f"中心={best['center']} 模板={tw}x{th}")
    return {
        "center": best["center"],
        "score": best["score"],
        "matches": matches,
        "template_size": (tw, th),
    }


def match_template_by_name(img, template_path, max_matches=10):
    """按 TEMPLATE_PARAMS 里实测好的参数调用 match_template。

    业务侧推荐用这个：模板文件名会自动查表，拿到该模板验证过的 threshold / use_color。
    找不到对应条目时退回默认（threshold=0.8, use_color=False）。

    :param img:           被搜索的大图（PIL.Image / numpy / 路径）
    :param template_path: 模板图（PIL.Image / numpy / 路径）；查表时取其文件名
    :param max_matches:   最多返回多少处匹配
    :return:              与 match_template 相同（None 或 dict）
    """
    name = os.path.basename(str(template_path))
    params = TEMPLATE_PARAMS.get(name)
    if params is None:
        print(f"    [match_template_by_name] 模板 {name} 未在 TEMPLATE_PARAMS 中登记，"
              f"使用默认 threshold=0.8 / use_color=False")
        params = {"threshold": 0.8, "use_color": False}
    return match_template(img, template_path,
                          threshold=params["threshold"],
                          max_matches=max_matches,
                          use_color=params["use_color"])


def find_blue_effect(img, hsv_low=TELEPORT_BLUE_HSV_LOW, hsv_high=TELEPORT_BLUE_HSV_HIGH,
                     min_area=700, max_area=4000, min_aspect=1.5, max_aspect=4.0,
                     max_results=20):
    """检测蓝色传送光效（动画中的弧线/椭圆环），返回所有命中位置。

    为什么不用模板匹配：传送光效是动画，截到的帧往往只有半截弧线，还会被技能栏/
    名字文字遮挡。实测"完整环"模板在 传送2/传送3 上最高只有 0.51，把模板摆到真实
    蓝环位置的相关系数只有 0.03 / -0.12 —— 模板匹配原理上无解，故改用颜色 + 连通域。

    :param img:         游戏截图：PIL.Image / numpy(BGR) / 图片路径
    :param hsv_low:     蓝色 HSV 下限（OpenCV：H 0~180，S/V 0~255）
    :param hsv_high:    蓝色 HSV 上限
    :param min_area:    最小像素面积（默认 700；实测传送环 1098~1743，
                        而背包里的蓝色旗子只有 ~530，可据此排除）
    :param max_area:    最大像素面积（过滤大片蓝色背景）
    :param min_aspect:  最小宽高比（默认 1.8；传送环实测 ≈2.1，
                        蓝色旗子 ≈1.3，可据此排除）
    :param max_aspect:  最大宽高比
    :param max_results: 最多返回几个，按面积降序
    :return: list[dict]，每项：
             {"center": (cx, cy), "box": (x, y, w, h), "area": int, "aspect": float}
             无命中返回 []
    """
    bgr = _to_bgr(img, "img")
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(hsv_low, np.uint8), np.array(hsv_high, np.uint8))
    # 先闭运算把断开的弧线连起来，再开运算去掉零散噪点
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

    n, _labels, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    results = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if not (min_area <= area <= max_area):
            continue
        aspect = w / float(h) if h else 0.0
        if not (min_aspect <= aspect <= max_aspect):
            continue
        results.append({
            "center": (int(cents[i][0]), int(cents[i][1])),
            "box": (x, y, w, h),
            "area": area,
            "aspect": round(aspect, 2),
        })

    results.sort(key=lambda r: r["area"], reverse=True)
    results = results[:max_results]
    if results:
        print(f"    [find_blue_effect] 命中 {len(results)} 处: "
              + ", ".join(f"{r['center']}({r['box'][2]}x{r['box'][3]})" for r in results))
    else:
        print("    [find_blue_effect] 未发现蓝色传送光效")
    return results


def check_fight(img, threshold=0.8):
    """判断 img（游戏截图）是否处于战斗中。

    内部复用 match_template 匹配战斗确认模板（resource/战斗确认.png），
    命中即认为在战斗中。

    :param img:       游戏截图：PIL.Image / numpy 数组 / 图片路径
    :param threshold: 匹配度阈值（默认 0.8）
    :return:          bool
    """
    if not os.path.exists(TEMPLATE_BATTLE):
        raise FileNotFoundError(f"战斗确认模板不存在: {TEMPLATE_BATTLE}")
    hit = match_template(img, TEMPLATE_BATTLE, threshold=threshold, max_matches=1)
    in_fight = hit is not None
    score = f"{hit['score']:.3f}" if hit else "-"
    print(f"    [check_fight] 战斗模板匹配度={score} (阈值 {threshold}) -> "
          f"{'在战斗中' if in_fight else '非战斗中'}")
    return in_fight


# ═══════════════════════════════════════════════════════════════════
#  自测：python sub_function/tool.py
# ═══════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    wins = __import__("drive.win_capture", fromlist=["find_game_windows"]).find_game_windows()
    print("匹配窗口:", wins)
    if not wins:
        print("未找到梦幻西游窗口，结束自测")
    else:
        wid = 0
        box = wins[wid]
        img = screenshot(box, save_path=str(_CONSOLE_DIR / "tool_selfcheck.png"))
        print(f"截图尺寸: {img.size}  box={box}")
        print("战斗中?", check_fight(img))
