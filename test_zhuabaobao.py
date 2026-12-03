# -*- coding: utf-8 -*-
"""
抓宝宝 9 步流程 —— 测试用例（先在真实游戏上分段验证，通过后再合并进 Backend.zhuabaobao）

用法：
    D:/python/python.exe test_zhuabaobao.py --steps 1-5          # 跑到"进入战斗"为止
    D:/python/python.exe test_zhuabaobao.py --steps 1-9          # 全流程
    D:/python/python.exe test_zhuabaobao.py --steps 1-3 --dry-run  # 只识别不点击

每一步都会：
  - 打印日志（含匹配分数/坐标）
  - 保存截图到 console_log/zbb_stepN_*.png
"""
import argparse
import os
import random
import re
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import cv2
import numpy as np
from PIL import Image

RESOURCE = _ROOT / "resource"
OUTDIR = _ROOT / "console_log"

# 游戏窗口内：左上角坐标显示区域（实时截图含游戏自绘标题栏，所以 y 从 ~45 开始）
XY_REGION = (0, 45, 260, 90)
# 地图面板大致范围（TAB 打开后），随机点会落在这里
MAP_ROI = (60, 100, 580, 380)


class ZBBTest:
    def __init__(self, dry_run=False):
        from drive.win_capture import find_game_windows, get_hwnd_by_id
        from drive import get_device

        self.dry_run = dry_run
        wins = find_game_windows()
        if not wins:
            raise RuntimeError("未找到【梦幻西游】窗口")
        self.wid = sorted(wins)[0]
        self.box = wins[self.wid]
        self.hwnd = get_hwnd_by_id(self.wid)
        self.dev = get_device()

        # 业务状态
        self.hash = {"羊头怪": 10}      # 需要捕捉的怪物 -> 剩余数量
        self.backpack = 0

        print(f"[init] 窗口 id={self.wid} box={self.box} dry_run={dry_run}")

    # ── 基础能力 ────────────────────────────────────────────────
    def log(self, msg, tag="info"):
        print(f"  [{tag}] {msg}", flush=True)

    def shot(self, tag=None):
        from sub_function import tool
        img = tool.screenshot(self.box)
        if tag:
            os.makedirs(OUTDIR, exist_ok=True)
            img.save(str(OUTDIR / f"zbb_{tag}.png"))
        return img

    def ocr(self, img, scale=1):
        from drive.infer_ocr import ocr
        arr = cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)
        if scale != 1:
            arr = cv2.resize(arr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        res = ocr(arr)
        if scale != 1:
            res = [[t, [c[0] // scale, c[1] // scale], [s[0] // scale, s[1] // scale]]
                   for t, c, s in res]
        return res

    def match(self, template_name, img=None, max_matches=20, auto_unhide=False):
        """模板匹配；auto_unhide=True 时未命中且非战斗会自动隐藏遮挡后重试。"""
        from sub_function import tool
        img = img if img is not None else self.shot()
        tpl = str(RESOURCE / template_name)
        hit = tool.match_template_by_name(img, tpl, max_matches=max_matches)
        if hit is None and auto_unhide and not self.in_fight(img):
            self.clear_obstruction()
            hit = tool.match_template_by_name(self.shot(), tpl, max_matches=max_matches)
        return hit

    def move_click(self, x, y, button="left"):
        """闭环移动到 (x,y) 后点击。

        必须走 tool.click_at：mouse.pt 的闭环对准的是"游戏渲染光标"，而
        interception 的点击按"系统光标"判定落点，两者实测差 10~20px。
        12×14 的坐标点、20×20 的关闭按钮不补偿必然点偏（实测点 7 次都不传送）。
        """
        from sub_function import tool
        if self.dry_run:
            self.log(f"[dry-run] 本应移动到 ({x},{y}) 并 {button} 键", "warning")
            return
        tool.click_at(x, y, button=button, window_id=self.wid)

    def clear_obstruction(self, use_f9=False):
        """隐藏场景遮挡（已封装进 tool.hide_obstruction，业务侧可直接调用）。

        - Alt+H：隐藏摆摊招牌，效果最明显，按一次即可。
        - F9  ：切换玩家名字显示，是 toggle，只在确实被名字淹没时才按。

        使用时机：步骤3 找传送阵前、步骤9 找商会总管前；背包/战斗界面不用。
        """
        from sub_function import tool
        if self.dry_run:
            self.log(f"[dry-run] 隐藏遮挡 Alt+H{' + F9' if use_f9 else ''}", "warning")
            return
        desc = tool.hide_obstruction(use_f9=use_f9, window_id=self.wid)
        self.log(f"已隐藏遮挡（{desc}）", "info")

    def key(self, *keys):
        if self.dry_run:
            self.log(f"[dry-run] 本应按键 {keys}", "warning")
            return
        self.dev.key_combo(*keys)

    def read_xy(self, img):
        """读左上角 X/Y 坐标，失败返回 None。"""
        arr = cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)
        x0, y0, x1, y1 = XY_REGION
        res = self.ocr(Image.fromarray(cv2.cvtColor(arr[y0:y1, x0:x1], cv2.COLOR_BGR2RGB)))
        norm = re.sub(r"\s+", "", "".join(t for t, _, _ in res)).upper()
        m = re.search(r"X[:：](-?\d+)Y[:：](-?\d+)", norm)
        return (int(m.group(1)), int(m.group(2))) if m else None

    def in_fight(self, img=None):
        from sub_function import tool
        img = img if img is not None else self.shot()
        return tool.check_fight(img)

    def has_action_bar(self, img=None):
        hit = self.match("操作栏.jpg", img, max_matches=1)
        return hit if hit else None

    def norm_name(self, text):
        """OCR 名字 -> hash 里的键（允许 1 个字不同，处理"羊/洋"这类误识别）。"""
        t = re.sub(r"[^\u4e00-\u9fa5]", "", text)
        if t in self.hash:
            return t
        for k in self.hash:
            if len(k) == len(t) and sum(a != b for a, b in zip(k, t)) <= 1:
                return k
        return None

    def ocr_names(self, img, scale=1):
        """识别怪物名。实时战斗帧 1x 就能读；1x 无结果时自动退到 2x。

        战斗只有 30 秒，优先 1x（快一倍）。
        """
        out = []
        for text, center, _size in self.ocr(img, scale=scale):
            key = self.norm_name(text)
            if key:
                out.append((key, text, center))
        if not out and scale == 1:
            return self.ocr_names(img, scale=2)
        return out

    # ══════════════════════════════════════════════════════════
    #  步骤 1：Alt+E 打开背包 -> 找合成旗 -> 右键使用
    # ══════════════════════════════════════════════════════════
    def step1_use_flag(self, color="粉色合成旗.jpg"):
        self.log("步骤1：Alt+E 打开背包，匹配并右键使用合成旗", "accent")
        self.key("ALT", "E")
        time.sleep(1.0)
        img = self.shot("step1_bag")
        hit = self.match(color, img, max_matches=5)
        if not hit:
            self.log(f"未找到 {color}", "error")
            return False
        cx, cy = hit["center"]
        self.log(f"{color} 命中 score={hit['score']:.3f} center={hit['center']}")
        self.move_click(cx, cy, button="right")
        time.sleep(1.5)
        # 道具用完后关闭背包（用户明确要求）；地图窗口仍会保留在最上层
        self.key("ALT", "E")
        time.sleep(0.8)
        return True

    # ══════════════════════════════════════════════════════════
    #  步骤 2：匹配合成旗坐标点 -> 左键
    # ══════════════════════════════════════════════════════════
    def _map_open(self, img):
        """合成旗地图窗口是否还开着。

        注意：地图关闭后，(279,495) 这类底部技能栏图标会以 0.91 误命中坐标点模板，
        所以不能只看"有没有匹配"，要求 score>=0.95 且落在画面上半部。
        """
        hit = self.match("合成旗坐标点.jpg", img, max_matches=5)
        if not hit:
            return False
        return any(m["score"] >= 0.95 and m["center"][1] < 380 for m in hit["matches"])

    def step2_click_coord_point(self, xy_before=None):
        self.log("步骤2：匹配合成旗坐标点并左键", "accent")
        img = self.shot("step2_map")
        hit = self.match("合成旗坐标点.jpg", img)
        if not hit:
            self.log("未找到合成旗坐标点（地图是否已打开？）", "error")
            return False
        # 目前只有一个坐标点；若多个，取分数最高的（matches 已按分数降序）
        cx, cy = hit["center"]
        self.log(f"坐标点 score={hit['score']:.3f} center={hit['center']} 共{len(hit['matches'])}处")
        self.move_click(cx, cy, button="left")
        time.sleep(2.5)

        # 校验：地图关闭 + XY 变化
        img2 = self.shot("step2_after")
        still_map = self._map_open(img2)
        xy_after = self.read_xy(img2)
        self.log(f"点击后 XY={xy_after}  地图={'仍打开' if still_map else '已关闭'}")
        if xy_before and xy_after and xy_after != xy_before:
            self.log(f"传送生效：{xy_before} -> {xy_after}", "success")
            return True
        if still_map:
            self.log("坐标点未生效（地图仍打开）", "error")
            return False
        return True

    # ══════════════════════════════════════════════════════════
    #  步骤 3：匹配当前场景传送阵 -> 左键
    # ══════════════════════════════════════════════════════════
    def step3_click_teleport(self):
        self.log("步骤3：匹配场景传送阵并左键（先清遮挡）", "accent")
        self.clear_obstruction()          # Alt+H 隐藏摊位招牌，避免盖住地面光圈
        img = self.shot("step3_portal")

        # 传送阵在场景里是蓝色旋转光效，优先用颜色检测（模板匹配对动画无效）
        from sub_function.tool import find_blue_effect
        blue = find_blue_effect(img, min_area=400, min_aspect=1.2)
        if blue:
            cx, cy = blue[0]["center"]
            self.log(f"蓝色传送光效 center={blue[0]['center']} area={blue[0]['area']} "
                     f"aspect={blue[0]['aspect']:.2f}")
            self.move_click(cx, cy, button="left")
            time.sleep(2.0)
            return True

        # 兜底：地图上的传送阵图标模板
        hit = self.match("地图传送.jpg", img)
        if not hit:
            self.log("未找到传送阵（当前场景可能没有 / 光效不在画面内）", "error")
            return False
        cx, cy = hit["center"]
        self.log(f"传送阵模板 score={hit['score']:.3f} center={hit['center']}")
        self.move_click(cx, cy, button="left")
        time.sleep(2.0)
        return True

    # ══════════════════════════════════════════════════════════
    #  步骤 4：TAB 打开地图 -> 点击随机坐标点
    # ══════════════════════════════════════════════════════════
    def step4_random_map_click(self):
        self.log("步骤4：TAB 打开地图并点击随机点", "accent")
        self.key("TAB")
        time.sleep(0.8)
        img = self.shot("step4_map")
        x = random.randint(MAP_ROI[0], MAP_ROI[2])
        y = random.randint(MAP_ROI[1], MAP_ROI[3])
        self.log(f"随机点 ({x},{y})  ROI={MAP_ROI}")
        self.move_click(x, y, button="left")
        time.sleep(0.8)
        self.key("TAB")
        time.sleep(0.3)
        return True

    # ══════════════════════════════════════════════════════════
    #  步骤 5：看 XY 是否变化 -> 等战斗
    # ══════════════════════════════════════════════════════════
    def step5_wait_battle(self, xy_before, max_rounds=12):
        self.log("步骤5：检查 XY 变化 / 等待进入战斗", "accent")
        for i in range(1, max_rounds + 1):
            time.sleep(1.0)
            img = self.shot(f"step5_r{i}")
            if self.in_fight(img):
                self.log(f"  第{i}轮 已进入战斗（立刻转入捕捉）", "success")
                return True
            xy = self.read_xy(img)
            self.log(f"  第{i}轮 XY={xy}（之前 {xy_before}）")
            if xy is None:
                self.log("  XY 消失，尝试弹窗模型 ...", "warning")
                self.handle_popup(img)
                continue
            if xy != xy_before:
                # 坐标已变化（角色在移动），继续等
                xy_before = xy
        self.log("  未进入战斗", "warning")
        return False

    def handle_popup(self, img=None):
        """验证码/弹窗模型：code.pt 检测类别 Y 并点击。"""
        from sub_function import tool
        from backend.backend_main import CODE_MODEL
        img = img if img is not None else self.shot()
        tmp = str(OUTDIR / "_zbb_popup.png")
        img.save(tmp)
        from drive.infer_yolo import predict
        flat = predict(tmp, CODE_MODEL, conf=0.4)
        for i in range(0, len(flat) - 1, 2):
            name, (cx, cy) = flat[i], flat[i + 1]
            if str(name).strip().upper() == "Y":
                self.log(f"  弹窗检测到 Y @({cx},{cy})，点击", "warning")
                self.move_click(cx, cy, button="left")
                return True
        return False

    # ══════════════════════════════════════════════════════════
    #  步骤 6：OCR 怪物名 -> 捕捉 -> 复查消失 -> 计数
    # ══════════════════════════════════════════════════════════
    def step6_capture_loop(self, max_loops=10):
        self.log("步骤6：识别怪物并捕捉", "accent")
        for loop in range(1, max_loops + 1):
            img = self.shot(f"step6_l{loop}")
            names = self.ocr_names(img)
            targets = [(k, t, c) for (k, t, c) in names if self.hash.get(k, 0) > 0]
            self.log(f"  第{loop}轮 识别: {[(k, c) for k, t, c in names]}；可选目标={[(k, c) for k, t, c in targets]}")
            if not targets:
                self.log("  已无可捕捉目标", "success")
                return True
            key, raw, (cx, cy) = targets[0]
            tx, ty = cx, cy - 10
            self.log(f"  捕捉「{key}」({raw}) -> 目标点({tx},{ty})")
            # 动作顺序（用户确认的真实机制）：
            #   移动到怪物 -> ALT+G 进入捕捉 -> **左键 = 执行捕捉** -> **右键 = 取消捕捉动作**
            # 右键这一步是为了"兜底"：万一左键没生效/目标不可抓，右键把捕捉状态取消掉，
            # 避免角色一直卡在捕捉模式里点不动，导致后续回合全部失效。
            from sub_function import tool
            if not self.dry_run:
                tool.mouse_move(tx, ty, window_id=self.wid)
            time.sleep(random.uniform(0.18, 0.32))
            self.key("ALT", "G")
            time.sleep(random.uniform(0.28, 0.45))
            if not self.dry_run:
                tool.click_here(tx, ty, button="left", window_id=self.wid)   # 执行捕捉
                time.sleep(random.uniform(0.20, 0.35))
                tool.click_here(tx, ty, button="right", window_id=self.wid)  # 取消捕捉动作，防卡住
            time.sleep(random.uniform(0.6, 1.0))

            # 等操作栏再次出现（下一回合），再复查名字是否消失
            # 战斗总时长只有 30 秒，这里最多等 3 秒
            if self.wait_action_bar(timeout=3):
                gone = self.name_gone(key, (cx, cy))
                self.log(f"  复查「{key}」是否消失: {gone}")
                if gone:
                    self.hash[key] -= 1
                    self.backpack += 1
                    self.log(f"  捕捉成功 -> {key}剩余{self.hash[key]} backpack={self.backpack}", "success")
            if self.backpack >= 8:
                return True
        return False

    def wait_action_bar(self, timeout=3):
        t0 = time.time()
        while time.time() - t0 < timeout:
            img = self.shot()
            if self.has_action_bar(img):
                return True
            time.sleep(0.3)
        return False

    def name_gone(self, key, center, pad=45):
        """复查坐标附近是否还能 OCR 到该怪物名。"""
        img = self.shot()
        x, y = center
        crop = img.crop((max(0, x - pad), max(0, y - 30), x + pad, y + 30))
        names = self.ocr_names(crop)
        return not any(k == key for k, _t, _c in names)

    # ══════════════════════════════════════════════════════════
    #  步骤 7：逃跑（有失败概率，必须循环确认退出战斗）
    # ══════════════════════════════════════════════════════════
    def _flee_button(self, img):
        """返回逃跑按钮坐标：优先 OCR，读不到就用操作栏底部几何位置兜底。

        匹配用「跑」单字（而不是「逃跑」）：OCR 偶尔会把"逃"读错，但只要"跑"
        还在就能命中，比匹配完整词更抗误读 —— 这条沿用旧脚本 CatchBaby 的做法。
        """
        sub = img.crop((500, 300, 600, 500))
        for text, (cx, cy), _s in self.ocr(sub):
            if "跑" in text or "逃" in text:
                return (500 + cx, 300 + cy), f"OCR【{text}】"
        bar = self.has_action_bar(img)
        if bar:
            bx = bar["center"][0]
            by = bar["center"][1] + bar["template_size"][1] // 2 - 12
            return (bx, by), "操作栏底部"
        return None, None

    def step7_flee(self, max_tries=5):
        self.log("步骤7：逃跑（循环直到退出战斗）", "accent")
        for attempt in range(1, max_tries + 1):
            img = self.shot(f"step7_r{attempt}")
            if not self.in_fight(img):
                self.log(f"  第{attempt}次检查：已不在战斗", "success")
                return True
            target, how = self._flee_button(img)
            if not target:
                self.log(f"  第{attempt}次：既无逃跑文字也无操作栏，等待", "warning")
                time.sleep(1.2)
                continue
            self.log(f"  第{attempt}次点击逃跑 {target}（{how}）")
            self.move_click(target[0], target[1], button="left")
            time.sleep(2.2)
            if not self.in_fight(self.shot()):
                self.log(f"  第{attempt}次逃跑成功", "success")
                return True
        self.log("逃跑尝试次数用尽，仍在战斗", "error")
        return False

    # ══════════════════════════════════════════════════════════
    #  步骤 8：背包满 -> 红旗 -> 坐标点(离"当"最近)
    # ══════════════════════════════════════════════════════════
    def step8_red_flag_to_shop(self):
        self.log("步骤8：背包已满，用红色合成旗回城", "accent")
        if not self.step1_use_flag(color="红色合成旗.jpg"):
            return False
        img = self.shot("step8_map")
        hit = self.match("合成旗坐标点.jpg", img)
        if not hit:
            self.log("未找到合成旗坐标点", "error")
            return False
        pts = [m["center"] for m in hit["matches"]]
        # 找离「当」最近的坐标点
        dang = None
        for text, (cx, cy), _s in self.ocr(img, scale=2):
            if "当" in text:
                dang = (cx, cy)
                break
        if dang:
            target = min(pts, key=lambda p: (p[0] - dang[0]) ** 2 + (p[1] - dang[1]) ** 2)
            self.log(f"「当」@({dang})，最近坐标点={target}")
        else:
            target = pts[0]
            self.log(f"未识别到「当」，取第一个坐标点 {target}", "warning")
        self.move_click(target[0], target[1], button="left")
        time.sleep(1.5)
        return True

    # ══════════════════════════════════════════════════════════
    #  步骤 9：商会总管 -> 弹窗
    # ══════════════════════════════════════════════════════════
    def step9_click_shopkeeper(self):
        self.log("步骤9：匹配商会总管并点击（先清遮挡）", "accent")
        self.clear_obstruction()      # NPC 会被玩家名字/招牌挡住，先隐藏
        img = self.shot("step9_npc")
        hit = self.match("商会总管.jpg", img, max_matches=5)
        if not hit:
            self.log("未找到商会总管", "error")
            return False
        cx, cy = hit["center"]
        self.log(f"商会总管 score={hit['score']:.3f} @({cx},{cy})")
        self.move_click(cx, cy, button="left")
        time.sleep(1.2)
        popup = self.handle_popup()
        self.log(f"弹窗处理: {popup}")
        return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", default="1-5", help="执行步骤范围，如 1-5 / 6-9 / 1-9")
    ap.add_argument("--dry-run", action="store_true", help="只识别，不点击/不按键")
    args = ap.parse_args()

    a, _, b = args.steps.partition("-")
    start, end = int(a), int(b or a)

    t = ZBBTest(dry_run=args.dry_run)
    ok = True
    xy0 = None

    if start <= 1 <= end:
        img0 = t.shot("before_step1")
        xy0 = t.read_xy(img0)
        t.log(f"步骤1前 XY={xy0}")
        ok &= t.step1_use_flag()
    if ok and start <= 2 <= end:
        ok &= t.step2_click_coord_point(xy0)
    if ok and start <= 3 <= end:
        ok &= t.step3_click_teleport()
    if ok and start <= 4 <= end:
        img = t.shot("before_step4")
        xy0 = t.read_xy(img)
        t.log(f"步骤4前 XY={xy0}")
        t.step4_random_map_click()
        if start <= 5 <= end:
            t.step5_wait_battle(xy0)
    if ok and start <= 6 <= end:
        t.step6_capture_loop()
    if ok and start <= 7 <= end:
        t.step7_flee()
    if ok and start <= 8 <= end:
        # 双保险：还在战斗就别开背包（战斗中背包是"道具"面板、物品带红圈，
        # 旗帜会匹配失败），先逃出去
        if t.in_fight():
            t.log("步骤8前仍在战斗，先补一次逃跑", "warning")
            t.step7_flee()
        t.step8_red_flag_to_shop()
    if ok and start <= 9 <= end:
        t.step9_click_shopkeeper()

    print(f"\n[done] 步骤 {start}-{end} 执行完毕; backpack={t.backpack} hash={t.hash}")


if __name__ == "__main__":
    main()
