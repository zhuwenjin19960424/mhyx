# -*- coding: utf-8 -*-
"""验证 paddleocr 2.x 与 3.x 的原始输出经 _parse_raw 归一化后是否一致。

说明:
- 真实端到端对比在本地无法做: paddle 3.0.0 有 strides 框架 bug 跑不出结果，
  且 model/ocr 下的 PP-OCRv6_tiny 是 3.x 专属格式，2.x 也加载不了。
- 本测试直接验证我们代码层的"输出归一化"对两种原始格式等价，
  即业务层无论底层是 2.0 还是 3.0，拿到的结构/坐标都一样。
"""
from drive.infer_ocr import _parse_raw, _paddleocr_major

# ---- 模拟 paddleocr 2.x 原始输出 ----
# 结构: [ [ [bbox, ('text', score)], ... ] ]
raw_2x = [
    [
        [ [[10, 10], [110, 10], [110, 40], [10, 40]], ("你好世界", 0.98) ],
        [ [[10, 60], [160, 60], [160, 90], [10, 90]], ("TEST123", 0.95) ],
    ]
]

# ---- 模拟 paddleocr 3.x 原始输出 ----
# 结构: [ { 'rec_texts': [...], 'rec_polys': [...], 'rec_scores': [...] } ]
raw_3x = [
    {
        "rec_texts": ["你好世界", "TEST123"],
        "rec_scores": [0.98, 0.95],
        "rec_polys": [
            [[10, 10], [110, 10], [110, 40], [10, 40]],
            [[10, 60], [160, 60], [160, 90], [10, 90]],
        ],
    }
]

out_2x = _parse_raw(raw_2x, major=2)
out_3x = _parse_raw(raw_3x, major=3)

print("已安装 paddleocr 主版本(真实):", _paddleocr_major())
print()
print("2.x 原始 -> 归一化:", out_2x)
print("3.x 原始 -> 归一化:", out_3x)
print()

if out_2x == out_3x:
    print("✅ 结论: 2.x 与 3.x 的归一化输出完全一致 = 业务层无差异")
else:
    print("❌ 结论: 两者归一化输出不同，需检查 _parse_raw")

assert out_2x == out_3x, "归一化不等价"
print("等价性测试通过。")
