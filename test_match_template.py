# -*- coding: utf-8 -*-
"""
模板匹配可行性验证脚本

用 sub_function.tool.match_template 批量验证 resource/ 下的模板能否在
resource/testdata/ 对应截图里定位到目标。

对应规则：模板 `X.jpg` 对应 testdata 下所有以 `X` 开头的图（X.jpg / X2.jpg ...）。

用法：
    D:/python/python.exe test_match_template.py [阈值]
    例：D:/python/python.exe test_match_template.py 0.8
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

RESOURCE = _ROOT / "resource"
TESTDATA = RESOURCE / "testdata"


def _core(name):
    """去掉末尾数字：传送2 -> 传送。"""
    import re
    return re.sub(r"\d+$", "", name)


def _name_matches(tpl_stem, test_stem):
    """模板与测试图的配对规则（双向包含，忽略末尾数字）。

    例：地图传送 ↔ 传送/传送2/传送3；红色合成旗 ↔ 合成旗。
    例外：模板名比测试名更长且以其开头时不算（如 合成旗坐标点 不应配 合成旗）。
    """
    a, b = tpl_stem, _core(test_stem)
    if a != test_stem and a.startswith(test_stem):
        return False
    return b in a or a in b


def main():
    from PIL import Image
    from sub_function.tool import match_template, TEMPLATE_PARAMS

    # 用法: test_match_template.py [阈值] [--color]
    #   不带参数：按 TEMPLATE_PARAMS 里每个模板实测好的参数跑（推荐）
    #   --color ：强制所有模板走彩色 BGR
    #   阈值    ：强制所有模板用该阈值
    force_color = "--color" in sys.argv
    positional = [a for a in sys.argv[1:] if not a.startswith("--")]
    threshold_override = float(positional[0]) if positional else None

    templates = sorted(RESOURCE.glob("*.jpg"))
    if not templates:
        print(f"未在 {RESOURCE} 找到模板图")
        return 1

    print("=" * 78)
    print(f"模板匹配验证  参数来源={'命令行覆盖' if (force_color or threshold_override) else 'TEMPLATE_PARAMS 实测表'}")
    print(f"模板目录={RESOURCE}")
    print("=" * 78)

    total = hit_count = 0
    for tpl_path in templates:
        tests = sorted(p for p in TESTDATA.glob("*.jpg")
                       if _name_matches(tpl_path.stem, p.stem))
        if not tests:
            print(f"\n[{tpl_path.name}] 无对应测试图，跳过")
            continue

        tpl_img = Image.open(tpl_path).convert("RGB")

        # 参数优先级：命令行覆盖 > TEMPLATE_PARAMS 实测表 > 默认
        table = TEMPLATE_PARAMS.get(tpl_path.name)
        if threshold_override is not None or force_color:
            thr = threshold_override if threshold_override is not None else (table or {}).get("threshold", 0.8)
            use_color = force_color or (table or {}).get("use_color", False)
        elif table is not None:
            thr, use_color = table["threshold"], table["use_color"]
        else:
            thr, use_color = 0.8, False

        print(f"\n[{tpl_path.name}]  模板尺寸={tpl_img.size}  测试图={len(tests)} 张  "
              f"阈值={thr}  {'彩色' if use_color else '灰度'}"
              + ("" if table else "  (未登记，用默认)")
              + (f"  {table.get('note')}" if table and table.get("note") else ""))

        for test_path in tests:
            total += 1
            img = Image.open(test_path).convert("RGB")

            # 实际判定：低于阈值返回 None
            hit = match_template(img, tpl_img, threshold=thr, use_color=use_color)
            # 诊断用：阈值 -1 一定返回最佳匹配，用来展示真实最高分
            best = match_template(img, tpl_img, threshold=-1.0, max_matches=1,
                                  use_color=use_color)

            ok = hit is not None
            hit_count += ok
            n = len(hit["matches"]) if ok else 0
            print(f"   {'✅' if ok else '❌'} {test_path.name:<16} 截图={img.size}  "
                  f"最高分={best['score']:.4f}  最佳位置={best['center']}  "
                  f"-> {'命中 ' + str(n) + ' 处 ' + str([m['center'] for m in hit['matches']]) if ok else '未命中'}")

    print("\n" + "=" * 78)
    print(f"汇总：{hit_count}/{total} 张命中（按各自实测参数）")
    print("=" * 78)
    return 0 if hit_count else 2


if __name__ == "__main__":
    sys.exit(main())
