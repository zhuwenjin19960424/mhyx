# 梦幻西游 桌面自动化

基于「窗口截图 + 本地视觉模型 + 驱动级键鼠」的梦幻西游自动化工程。
UI 用 PyQt5，业务跑在独立子进程里，两者通过队列通信。

- **视觉入口**：`win_capture` 抓窗口画面（PrintWindow，不怕被遮挡）
- **鼠标**：`model/mouse.pt`（YOLOv7）识别游戏内自绘光标，闭环移动到目标
- **弹窗**：`model/code.pt`（YOLOv7）检测验证码 / 确认按钮
- **文字**：PaddleOCR（本地模型，在 `model/ocr/`）
- **键鼠注入**：Interception 驱动（`interception_wrapper.py`）

---

## 目录结构

```
E:\codex_result\
├── UI/                          # 界面层（PyQt5）
│   ├── __init__.py
│   └── ui_main.py               # class UI(QMainWindow)：侧边栏任务、Console、状态栏
│
├── backend/                     # 业务层
│   └── backend_main.py          # class Backend + backend_entry()：模型加载、任务分发、六大业务
│
├── drive/                       # 驱动层：窗口 / 键鼠 / 模型推理
│   ├── __init__.py              # 统一出口（get_device / predict / ocr / 窗口函数）
│   ├── win_capture.py           # 找窗口、PrintWindow 截图、坐标换算
│   ├── interception_wrapper.py  # Device：move_to_screen / relative_move / click / key_press / key_combo
│   ├── infer_yolo.py            # YOLOv7 推理（鼠标模型 / 验证码模型）
│   ├── infer_ocr.py             # PaddleOCR 封装
│   ├── debug_ocr_click.py       # OCR 点击调试脚本
│   └── demo_capture.py          # 截图示例
│
├── sub_function/                # 业务通用工具层
│   ├── __init__.py
│   └── tool.py                  # 截图 / 移动点击 / 模板匹配 / 战斗判断 / 遮挡处理
│
├── tool/
│   └── screenshot_loop.py       # 连续截图小工具
│
├── model/                       # 模型权重
│   ├── mouse.pt                 # 游戏光标检测
│   ├── code.pt                  # 验证码 / 弹窗按钮
│   └── ocr/                     # PP-OCR det + rec
│
├── resource/                    # 视觉模板
│   ├── 战斗确认.png              # 判断是否在战斗
│   ├── 操作栏.jpg                # 战斗右侧指令条（57×307）
│   ├── 合成旗坐标点.jpg           # 地图上的红色图钉（12×14）
│   ├── 红/绿/蓝/黄/紫/粉色合成旗.jpg
│   ├── 地图传送.jpg
│   ├── 商会总管.jpg
│   └── testdata/                # 模板验证用的测试图
│
├── yolov7/                      # YOLOv7 源码（infer_yolo 加载用，勿删）
├── console_log/                 # 运行期截图输出
├── src_image/                   # 训练 / 测试图片集
├── train/                       # 训练脚本与配置
├── yolo_marked/                 # 标注可视化结果
│
├── test_match_template.py       # 模板匹配验证报表
├── test_zhuabaobao.py           # 抓宝宝 9 步流程分段验证
├── verify_refactor.py           # 架构回归（class 化 + 日志管道）
├── test_mouse_loop.py           # 鼠标闭环调试
├── test_ocr_*.py                # OCR 相关实验
├── test_yolo*.py                # YOLO 相关实验
├── probe_cursor.py              # 光标探测
└── function.py                  # 早期散函数版业务（仅参考，不参与运行）
```

---

## 分层约定

| 层 | 职责 | 约束 |
|---|---|---|
| **UI** | 界面、任务选择、日志展示 | 不碰键鼠、不加载模型；只发任务名和指令 |
| **backend** | 模型加载、任务分发、业务流程 | 所有业务入口走 `Backend.TASK_MAP` |
| **sub_function** | 可复用的业务动作（点击、识别、判断） | 不自己 new Device、不重复加载模型 |
| **drive** | 窗口、键鼠、推理等重资源 | 全部走单例缓存，供上层调用 |

跨进程：UI 用 `multiprocessing`（spawn）建 `log_queue`（后端→UI）、`cmd_queue`（UI→后端）、`stop_event`，起子进程跑 `backend_entry`。
**因此后端继承 `sys.executable`，同一个解释器必须同时具备 PyQt5 与 torch/paddle。**

---

## 快速开始

业务解释器固定为 `D:/python/python.exe`（3.13.14，带 torch / paddle / PyQt5；**没有 tkinter**）。

```bash
# 1) 启动界面
D:/python/python.exe UI/ui_main.py

# 2) 只跑后端（不带界面，便于调试）
D:/python/python.exe backend/backend_main.py 抓宝宝

# 3) 模板匹配验证报表（读 TEMPLATE_PARAMS 里标定好的阈值）
D:/python/python.exe test_match_template.py
D:/python/python.exe test_match_template.py --color 0.9   # 临时覆盖

# 4) 抓宝宝流程分段验证
D:/python/python.exe test_zhuabaobao.py --steps 1-2
D:/python/python.exe test_zhuabaobao.py --steps 1-9
D:/python/python.exe test_zhuabaobao.py --steps 1-9 --dry-run   # 只识别不点击

# 5) 架构回归
D:/python/python.exe verify_refactor.py
```

> 涉及键鼠注入的脚本需**非沙箱**运行（Interception 驱动）。

---

## 核心 API（`sub_function/tool.py`）

### 截图与移动

| 函数 | 说明 |
|---|---|
| `screenshot(box, save_path=None)` | PrintWindow 截窗口，返回 `PIL.Image`（中文路径安全） |
| `mouse_move(x, y, window_id=0, click=False, y_offset=0)` | 用 mouse.pt 闭环把**游戏光标**移到 `(x,y)`；返回 `converged/err/final_game_cursor` |
| `click_at(x, y, button="left", window_id=0)` | 闭环移动 + **系统光标补偿** + 点击，支持左/右键 |
| `click_here(x, y, button="left", window_id=0)` | 在**已定位的位置**连点（不重新闭环），只做系统光标补偿；用于同一目标连点，省 1~2 秒 |
| `move_to_ocr_text(target, ...)` | 移动鼠标到指定文字中心（含 `OCR_Y_OFFSET=-10`） |

> **拟人化节奏**：移动每一步停顿 0.14~0.34s、点击前停 0.06~0.16s、按下时长 0.04~0.09s，
> 全部区间随机（`HUMAN_MOVE_INTERVAL` / `HUMAN_CLICK_BEFORE` / `HUMAN_CLICK_AFTER`），
> 避免固定节拍形成机械特征。

### 识别

| 函数 | 说明 |
|---|---|
| `match_template(img, template_img, threshold=0.8, max_matches=10, use_color=False)` | 通用模板定位，返回 `{"center","score","matches","template_size"}` 或 `None` |
| `match_template_by_name(img, template_path, max_matches=10)` | 按文件名查 `TEMPLATE_PARAMS` 自动取阈值/模式 |
| `find_blue_effect(img, ...)` | 蓝色传送光圈检测（HSV + 连通域），动画特效不能用模板匹配 |
| `check_fight(img, threshold=0.8)` | 是否在战斗中（匹配 `战斗确认.png`） |
| `find_text_center(results, target)` | 在 OCR 结果里找文字中心 |

### 场景处理

| 函数 | 说明 |
|---|---|
| `hide_obstruction(use_f9=False, window_id=0)` | **Alt+H** 隐藏摆摊招牌；`use_f9=True` 先按一次 F9 隐藏玩家名 |
| `match_or_unhide(img, template_img, ...)` | 先匹配，未命中且非战斗 → 自动 `hide_obstruction` 再试一次 |

### 模板参数表

`TEMPLATE_PARAMS`（`tool.py` 顶部）记录每个模板实测好的 `threshold` / `use_color`。
**新增模板必须先标定再登记**，业务侧统一用 `match_template_by_name`。

| 模板 | 阈值 | 彩色 | 备注 |
|---|---|---|---|
| 合成旗坐标点 | 0.90 | ✅ | 灰度会有 UI 误检 |
| 红/绿/蓝/黄/紫/粉合成旗 | 0.90 | 彩旗✅ / 粉色❌ | 同形状不同色必须彩色；粉色实时帧彩色只有 0.79，用灰度 |
| 操作栏 | 0.90 | ❌ | 57×307 @(544,297) |
| 地图传送 | 0.80 | ❌ | 仅地图图标，场景传送阵用 `find_blue_effect` |
| 商会总管 | 0.65 | ❌ | 易被玩家遮挡，仅兜底 |

---

## 业务实现状态

`Backend.TASK_MAP` 共六项：

| 任务 | 状态 |
|---|---|
| 抓宝宝 `zhuabaobao` | ✅ 已实现（9 步流程，捕捉链路已实机验证） |
| 跑环 `paohuan` | ⬜ 占位 |
| 跑玉 `paoyu` | ⬜ 占位 |
| 打图 `datu` | ⬜ 占位 |
| 师门 `shimen` | ⬜ 占位 |
| 结束任务 `end_task` | ✅ 置停止事件 + 释放模型/设备 |

抓宝宝 9 步（详见 `test_zhuabaobao.py` 各 `step*` 方法）：

1. `Alt+E` 开背包 → 匹配合成旗 → **右键使用** → `Alt+E` 关背包
2. 匹配合成旗坐标点 → 左键（点击后校验坐标变化）
3. 匹配场景传送光圈 → 左键进入
4. `TAB` 开大地图 → 随机点坐标 → 关地图
5. 轮询 XY 是否变化 / 是否进入战斗（≤12 轮 × 1s）
6. 战斗中 OCR 怪物名 → 命中 hash 则 `ALT+G` 进入捕捉 → **左键执行捕捉** → **右键取消捕捉动作**（兜底防卡）→ 复查名字消失 → `hash-1 / backpack+1`
7. 无可捕捉目标 → 循环点【逃跑】直到退出战斗（OCR + 操作栏几何兜底）
8. `backpack>=8` → 红色合成旗回城 → 点离「当」最近的坐标
9. 匹配商会总管 → 点击 → 处理弹窗

---

## 关键约定（踩过的坑）

1. **所有点击走 `tool.click_at`**。`mouse_move` 闭环对准的是「游戏渲染光标」，而 interception 的点击按「系统光标」判定落点，两者实测差 10~20px；12×14 的坐标点、20×20 的关闭按钮不补偿必然点偏。
2. **中文路径读图**必须 `np.fromfile` + `cv2.imdecode`，`cv2.imread` 会静默返回 `None`。
3. **模板匹配的边界**：目标被光效/文字遮挡、或尺度不同时无解，改走颜色/边缘/局部特征。
4. **战斗只有 30 秒**：名字 OCR 用 1x 即可，等操作栏 ≤3s，进战斗立刻转入捕捉。
5. **副本战斗不能逃跑**：窗口标题/地图含「副本」时点逃跑无效，只能开自动打完；另注意「自动」开启时手动指令全被接管。
6. **遮挡处理**：`Alt+H` 隐藏摆摊招牌（按一次）；`F9` 切换玩家名字，是 toggle，不能无脑按。仅非战斗场景使用。
7. **torch 必须先于 paddle import**（DLL 冲突），`infer_yolo.py` 顶部已处理。
8. **模型是 YOLOv7 格式**，必须用 `drive.infer_yolo`（加载 `yolov7/` 源码），ultralytics 解析不了。
9. **不要让业务层自己 new Device 或重复加载模型**，统一从 `drive` 包取单例。

---

## 测试脚本速查

| 脚本 | 用途 |
|---|---|
| `test_match_template.py` | 批量跑 `resource/*.jpg` vs `testdata/`，输出命中/分数报表 |
| `test_zhuabaobao.py` | 抓宝宝 9 步分段执行，每步落盘截图到 `console_log/` |
| `verify_refactor.py` | 校验 UI / Backend 均为 class、日志管道可用 |
| `test_mouse_loop.py` | 鼠标闭环收敛性 |
| `test_ocr_debug.py` / `test_ocr_move.py` | OCR 识别与文字定位调试 |
| `test_yolov7_infer.py` / `test_yolo_mark.py` | YOLO 推理与标注可视化 |
