# -*- coding: utf-8 -*-
"""
后台业务主控类 Backend（class 形式重构）

职责
────
1. 实例化 Backend：全局变量集中在 __init__ 里（日志管道 / 命令管道 / 停止事件 /
   模型实例 / 任务状态 ...），并**默认调用 init_model()** 加载三个模型；
2. init_model()：依次实例化 code.pt(验证码模型) / mouse.pt(鼠标模型) / OCR(文字识别)，
   每一个的成功或失败都**通过 log_queue 进程管道送回 UI 的 Console**；
3. main(task)：UI 调用的统一入口，接收 UI 送来的 task，分发到对应业务函数；
4. 业务函数先建好（抓宝宝/跑环/跑玉/打图/师门/结束任务），具体逻辑暂用 pass 占位。

被 UI 调用的方式（子进程入口必须是模块级函数，Windows spawn 下才可 pickle）:
    Process(target=backend_entry, args=(task, log_queue, cmd_queue, stop_event))

单独调试:
    python backend/backend_main.py 抓宝宝
"""
import os
import sys
import time
from pathlib import Path

# ── 把项目根目录加入 sys.path ────────────────────────────────────
# 保证无论从哪个目录启动（直接跑本文件 / 被 UI 用 spawn 拉起），
# `import drive` 与 `import sub_function` 都能解析。
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# 模型权重路径（中文旧名已重构为固定英文名）
CODE_MODEL = str(_ROOT / "model" / "code.pt")     # 验证码模型
MOUSE_MODEL = str(_ROOT / "model" / "mouse.pt")   # 鼠标模型

# 抓宝宝业务的目标宠物名单
# （从已删除的 sub_function/zhuabaobao.py 迁移；原 value 全是占位值 10，
#   此处保留键名作为"要抓哪些宝宝"的清单，具体权重后续业务实现时再定）
BAOBAO_DICT = {
    "老虎": 10, "黑熊": 10, "小龙女": 10, "狼": 10, "黑熊精": 10,
    "虾兵": 10, "蟹将": 10, "牛妖": 10, "野鬼": 10, "僵尸": 10,
    "牛头": 10, "马面": 10, "古代瑞兽": 10, "天兵": 10, "蜘蛛精": 10,
    "兔子怪": 10,
}


class Backend:
    """后台业务主控类：模型加载 + 任务分发。"""

    def __init__(self, log_queue=None, cmd_queue=None, stop_event=None):
        # ══ 全局变量：全部集中放在这里 ══════════════════════════════
        self.log_queue = log_queue      # 进程管道：本进程 -> UI Console
        self.cmd_queue = cmd_queue      # 进程管道：UI -> 本进程（如"结束任务"）
        self.stop_event = stop_event    # 停止事件 multiprocessing.Event

        # 模型实例与加载状态
        self.models = {"code": None, "mouse": None, "ocr": None}
        self.model_ready = {"code": False, "mouse": False, "ocr": False}
        self.device = None                  # 键鼠设备单例（Interception，可能为 None）

        # 业务状态
        self.task = None                # 当前任务名（由 UI 送来）
        self.running = False            # 是否正在跑业务循环
        self.window_id = 0              # 目标游戏窗口 id
        self.game_windows = {}          # 查找结果缓存

        # 默认调用：加载三个模型并把结果经管道回报 UI
        self.init_model()

    # ═══════════════════════════════════════════════════════════════
    #  日志：经进程管道送回 UI Console
    # ═══════════════════════════════════════════════════════════════
    def log(self, message, level="info"):
        """把日志放入 log_queue 管道，UI 侧定时取出打印到 Console。

        管道不可用（例如单独命令行调试）时退化为本地 print。
        """
        if self.log_queue is not None:
            try:
                self.log_queue.put((level, message))
                return
            except Exception:
                pass
        print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)

    # ═══════════════════════════════════════════════════════════════
    #  模型加载：code.pt / mouse.pt / OCR，逐个回报成败
    # ═══════════════════════════════════════════════════════════════
    def _load_yolo_model(self, key, desc, weight):
        """加载一个 YOLOv7 权重（code.pt / mouse.pt）。"""
        cost = time.time()
        try:
            if not os.path.exists(weight):
                raise FileNotFoundError(f"权重文件不存在: {weight}")
            from drive.infer_yolo import get_model
            self.models[key] = get_model(weight)
            self.model_ready[key] = True
            self.log(f"  ✅ {desc} 加载成功 (耗时 {time.time() - cost:.1f}s)", "success")
        except Exception as exc:
            self.models[key] = None
            self.model_ready[key] = False
            self.log(f"  ❌ {desc} 加载失败: {exc}", "error")

    def _load_ocr_model(self):
        """加载 OCR 文字识别模型（drive.infer_ocr）。"""
        cost = time.time()
        try:
            from drive.infer_ocr import get_ocr
            self.models["ocr"] = get_ocr()
            self.model_ready["ocr"] = True
            self.log(f"  ✅ OCR 文字识别 加载成功 (耗时 {time.time() - cost:.1f}s)", "success")
        except Exception as exc:
            self.models["ocr"] = None
            self.model_ready["ocr"] = False
            self.log(f"  ❌ OCR 文字识别 加载失败: {exc}", "error")

    def _init_device(self):
        """预热键鼠设备单例（Interception），逻辑迁移自原 sub_function/init_env.py。

        驱动缺失/无权限时 get_device() 返回 None，此处只记日志不让初始化整体崩溃。
        """
        try:
            from drive import get_device
            self.device = get_device()
            if self.device is None:
                self.log("  ⚠️ 键鼠设备不可用（Interception 驱动未安装/无权限），"
                         "仅影响键鼠操作，不影响模型加载", "warning")
            else:
                sw = getattr(self.device, "_screen_w", None)
                sh = getattr(self.device, "_screen_h", None)
                size = f"{sw}x{sh}" if (sw and sh) else "分辨率未知"
                self.log(f"  ✅ 键鼠设备就绪（屏幕 {size}，全程单例复用）", "success")
        except Exception as exc:
            self.device = None
            self.log(f"  ❌ 键鼠设备初始化失败: {exc}", "error")

    def init_model(self):
        """加载三个模型（+ 预热键鼠设备），每一步的成败信息都经管道送 UI。

        加载顺序遵循 Windows 下 torch/paddle 的 DLL 约束：**YOLO(torch) 必须先于
        PaddleOCR(paddle)**，否则后加载的 torch 会报 shm.dll WinError 127。

        :return: dict，形如 {"code": True, "mouse": True, "ocr": False}
        """
        self.log("=" * 52, "accent")
        self.log("开始加载模型 ...", "accent")
        self._init_device()
        self._load_yolo_model("code", "验证码模型 code.pt", CODE_MODEL)
        self._load_yolo_model("mouse", "鼠标模型 mouse.pt", MOUSE_MODEL)
        self._load_ocr_model()

        ok = sum(1 for v in self.model_ready.values() if v)
        total = len(self.model_ready)
        self.log(
            f"模型加载完成：{ok}/{total} 成功"
            + ("" if ok == total else "（失败项不影响启动，请检查对应权重/依赖）"),
            "success" if ok == total else "warning",
        )
        self.log("=" * 52, "accent")
        return self.model_ready

    # ═══════════════════════════════════════════════════════════════
    #  main：UI 调用的统一入口，按 task 分发到业务函数
    # ═══════════════════════════════════════════════════════════════
    def main(self, task=None):
        """接收 UI 送来的 task，分发到对应业务逻辑函数。

        :param task: 任务名字符串，如 "抓宝宝" / "结束任务"
        :return:     bool，是否成功分发并执行
        """
        if task:
            self.task = task
        if not self.task:
            self.log("未指定任务：main() 需要一个 task", "error")
            return False

        handler = self.TASK_MAP.get(self.task)
        if handler is None:
            self.log(
                f"  ❌ 未知任务: {self.task}（已支持: {', '.join(self.TASK_MAP)}）",
                "error",
            )
            return False

        ready = [k for k, v in self.model_ready.items() if v]
        self.log(f"▶ 开始执行任务【{self.task}】（已就绪模型: {ready or '无'}）", "accent")
        self.running = True
        try:
            handler(self)
            return True
        except Exception as exc:
            self.log(f"  ❌ 任务【{self.task}】执行异常: {exc}", "error")
            return False
        finally:
            self.running = False
            self.log(f"■ 任务结束: {self.task}", "accent")

    # ═══════════════════════════════════════════════════════════════
    #  停止轮询：业务循环里周期性调用，响应 UI 的【结束任务】
    # ═══════════════════════════════════════════════════════════════
    def poll_stop(self):
        """业务 while 循环里调用，检查是否需要停止。返回 True 表示应退出循环。

        同时监听两个渠道：
          1) stop_event —— UI 置位；
          2) cmd_queue  —— UI 下发的 "结束任务" 指令（会调用 end_task 优雅收尾）。
        """
        if self.stop_event is not None and self.stop_event.is_set():
            self.log("收到停止事件，准备退出 ...", "warning")
            self.end_task()
            return True

        if self.cmd_queue is not None:
            try:
                cmd = self.cmd_queue.get_nowait()
            except Exception:
                return False
            if cmd == "结束任务":
                self.log("收到 UI 的【结束任务】指令", "warning")
                self.end_task()
                return True
        return False

    # ═══════════════════════════════════════════════════════════════
    #  业务通用小工具（窗口 / 截图 / OCR / YOLO 检测）
    # ═══════════════════════════════════════════════════════════════
    def _get_window(self):
        """取当前游戏窗口 (wid, box)，并刷新 self.game_windows 缓存。"""
        from drive.win_capture import find_game_windows
        wins = find_game_windows()
        if not wins:
            raise RuntimeError("未找到【梦幻西游】窗口")
        self.game_windows = wins
        if self.window_id not in wins:
            self.window_id = sorted(wins)[0]
        return self.window_id, wins[self.window_id]

    def _screenshot(self):
        """按当前游戏窗口截图，返回 PIL.Image（PrintWindow，不受遮挡）。"""
        from sub_function import tool
        _, box = self._get_window()
        return tool.screenshot(box)

    def _ocr(self, img):
        """OCR 识别，返回 [["文字", [cx, cy], [w, h]], ...]（游戏截图坐标系）。"""
        import cv2
        import numpy as np
        from drive.infer_ocr import ocr
        arr = cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)
        return ocr(arr)

    def _detect(self, img, model_path, conf=0.4):
        """用 YOLO 模型检测，返回 [(类别名, (cx, cy)), ...]（游戏截图坐标系）。"""
        from drive.infer_yolo import predict
        tmp_path = str(_ROOT / "console_log" / "_backend_detect.png")
        os.makedirs(os.path.dirname(tmp_path), exist_ok=True)
        img.save(tmp_path)
        flat = predict(tmp_path, model_path, conf=conf)
        # predict 返回扁平列表 ["名称", [cx,cy], ...]
        return [(flat[i], tuple(flat[i + 1])) for i in range(0, len(flat) - 1, 2)]

    def _handle_popup(self, img=None):
        """用验证码模型(code.pt)检测弹窗确认按钮（类别 Y），命中则点击。

        :return: bool，是否发现并处理了弹窗
        """
        from sub_function import tool
        self._get_window()
        img = img if img is not None else self._screenshot()
        for name, (cx, cy) in self._detect(img, CODE_MODEL, conf=0.4):
            if str(name).strip().upper() == "Y":
                self.log("   检测到弹窗/验证码，点击确认 ...", "warning")
                tool.mouse_move(cx, cy, window_id=self.window_id, click=True)
                return True
        return False

    # ═══════════════════════════════════════════════════════════════
    #  业务逻辑函数
    # ═══════════════════════════════════════════════════════════════
    def zhuabaobao(self, max_rounds=300):
        """抓宝宝：战斗确认 -> 验证码处理 -> OCR 怪物名 -> 循环捕捉。

        流程（对应需求 6 步）:
          1. 用战斗确认模板(resource/战斗确认.png)判断是否在战斗中，不在则直接结束；
          2. 用验证码模型(code.pt)处理可能弹出的验证码/确认框；
          3. OCR 识别战斗场景中的怪物名称；
          4. 进入 while 循环持续处理；
          5. 每轮重新截图 + OCR；
          6. 既没有「宝宝」关键字、也没有 BAOBAO_DICT 里的目标宠物 -> 退出业务并返回 True。

        移植自旧工程 D:\\python_code\\梦幻西游\\main.py 的 CatchBaby 流程。

        :param max_rounds: 最大轮数，防止异常情况下死循环
        :return: True 表示业务正常结束（无论是否抓到）
        """
        from sub_function import tool

        try:
            self._get_window()
        except Exception as exc:
            self.log(f"   ❌ {exc}", "error")
            return False

        self.log("▶ [抓宝宝] 开始", "accent")

        # ── 1) 战斗确认 ──
        img = self._screenshot()
        if not tool.check_fight(img):
            self.log("   当前不在战斗中，抓宝宝结束", "warning")
            return True

        # ── 2) 验证码 / 弹窗处理 ──
        self._handle_popup(img)

        # ── 3) OCR 识别怪物名 + 4) 循环 ──
        for rnd in range(1, max_rounds + 1):
            if self.poll_stop():
                self.log("   收到停止指令，抓宝宝中断", "warning")
                return True

            # ── 5) 每轮重新截图 ──
            img = self._screenshot()
            if not tool.check_fight(img):
                self.log("   战斗已结束，抓宝宝结束", "success")
                return True

            results = self._ocr(img)
            target = None
            for text, center, _size in results:
                t = str(text).replace(" ", "")
                if "宝宝" in t or any(k in t for k in BAOBAO_DICT):
                    target = (t, center)
                    break

            # ── 6) 没有【宝宝】也没有需要的宝宝 -> 退出 ──
            if target is None:
                self.log(f"   第{rnd}轮：未发现【宝宝】/目标宠物，抓宝宝结束", "success")
                return True

            name, (cx, cy) = target
            tx, ty = cx, cy + tool.OCR_Y_OFFSET      # OCR 中心偏下，上移 10px
            self.log(f"   第{rnd}轮：发现「{name}」({cx},{cy}) -> 捕捉点({tx},{ty})", "accent")

            # 移动到目标 -> Alt+G 打开捕捉 -> 左键确认（沿用旧脚本按键顺序）
            tool.mouse_move(tx, ty, window_id=self.window_id)
            if self.device is not None:
                try:
                    self.device.key_combo("ALT", "G")
                except Exception as exc:
                    self.log(f"   Alt+G 失败: {exc}", "warning")
            time.sleep(0.2)
            tool.mouse_move(tx, ty, window_id=self.window_id, click=True)
            time.sleep(0.5)

        self.log(f"   达到最大轮数 {max_rounds}，抓宝宝结束", "warning")
        return True

    def paohuan(self):
        """跑环：执行跑环任务链（逻辑待实现）"""
        pass

    def paoyu(self):
        """跑玉：跑玉任务自动执行（逻辑待实现）"""
        pass

    def datu(self):
        """打图：自动打图刷资源（逻辑待实现）"""
        pass

    def shimen(self):
        """师门：完成师门日常任务（逻辑待实现）"""
        pass

    def end_task(self):
        """结束任务：置停止标志并释放设备 / 模型缓存。"""
        self.running = False
        if self.stop_event is not None:
            try:
                self.stop_event.set()
            except Exception:
                pass

        self.log("■ [结束任务] 正在释放资源 ...", "accent")
        try:
            from drive import release_device, release_models, release_ocr
            release_device()
            release_models()
            release_ocr()
            self.device = None
            self.models = {"code": None, "mouse": None, "ocr": None}
            self.model_ready = {"code": False, "mouse": False, "ocr": False}
            self.log("   设备与模型缓存已释放", "success")
        except Exception as exc:
            self.log(f"   资源释放失败: {exc}", "warning")

    # 任务名 -> 业务函数映射（供 main() 分发）
    TASK_MAP = {
        "抓宝宝": zhuabaobao,
        "跑环": paohuan,
        "跑玉": paoyu,
        "打图": datu,
        "师门": shimen,
        "结束任务": end_task,
    }


# ═══════════════════════════════════════════════════════════════════
#  子进程入口（模块级函数，Windows spawn 下才能被 pickle）
# ═══════════════════════════════════════════════════════════════════
def backend_entry(task, log_queue, cmd_queue=None, stop_event=None):
    """UI 开启的子进程调用的入口。

    流程: 实例化 Backend（内部自动 init_model 加载三模型并经管道回报）
          -> main(task) 按任务名分发执行业务逻辑。

    :param task:        UI 送来的任务名
    :param log_queue:   日志管道（子进程 -> UI）
    :param cmd_queue:   指令管道（UI -> 子进程）
    :param stop_event:  停止事件
    """
    backend = Backend(log_queue=log_queue, cmd_queue=cmd_queue, stop_event=stop_event)
    backend.main(task)
    return backend


# ═══════════════════════════════════════════════════════════════════
#  自测：python backend/backend_main.py 抓宝宝
# ═══════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    task_name = sys.argv[1] if len(sys.argv) > 1 else "抓宝宝"
    backend_entry(task_name, None)
