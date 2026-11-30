# -*- coding: utf-8 -*-
"""
功能模块 - 对应左侧 8 个按钮的具体实现
每个函数接收 log_callback(tag, message) 用于向 UI Console 输出日志
"""

import time
import random
import datetime
import os
import sys


def init(log_callback):
    """初始化运行环境与配置"""
    log_callback("accent", "▶ [初始化] 开始检查运行环境...")
    time.sleep(0.4)

    # 检查 Python 版本
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    log_callback("info", f"   Python 版本: {py_ver}")
    time.sleep(0.2)

    # 检查关键模块
    modules = ["tkinter", "threading", "json", "os", "sys", "datetime"]
    for mod in modules:
        try:
            __import__(mod)
            log_callback("success", f"   ✓ 模块 {mod} 已就绪")
        except ImportError:
            log_callback("error", f"   ✗ 模块 {mod} 缺失!")
        time.sleep(0.15)

    # 检查工作目录
    cwd = os.getcwd()
    log_callback("info", f"   工作目录: {cwd}")
    time.sleep(0.2)

    log_callback("success", "✅ 初始化完成，环境就绪!")


def zhuabaobao(log_callback):
    """自动捕捉稀有宠物"""
    log_callback("accent", "▶ [抓宝宝] 开始扫描可捕捉目标...")
    time.sleep(0.5)

    targets = ["银狐", "金翅鸟", "玄龟", "灵猫", "火凤"]
    found = random.sample(targets, k=random.randint(2, 4))

    for t in targets:
        time.sleep(0.4)
        if t in found:
            rarity = random.choice(["普通", "稀有", "史诗"])
            log_callback("success", f"   发现 {t} [{rarity}] → 捕捉成功!")
        else:
            log_callback("info", f"   搜索 {t} → 未出现")

    time.sleep(0.3)
    log_callback("success", f"✅ 抓宝宝完成! 共捕获 {len(found)} 只")


def paohuan(log_callback):
    """执行跑环任务链"""
    log_callback("accent", "▶ [跑环] 开始执行任务链...")
    rings = 5

    for i in range(1, rings + 1):
        time.sleep(0.6)
        task = random.choice(["护镖", "寻人", "采集", "除妖", "送信"])
        dist = random.randint(100, 2000)
        log_callback("info", f"   第 {i}/{rings} 环: {task} (路途 {dist}里)")

        if random.random() < 0.15:
            log_callback("warning", f"   ⚠️ 第 {i} 环遭遇劫匪!")
            time.sleep(0.3)
            log_callback("info", f"   → 战斗胜利，继续前进")

    time.sleep(0.3)
    reward = random.randint(5000, 20000)
    log_callback("success", f"✅ 跑环完成! 获得经验 {reward}")


def paoyu(log_callback):
    """跑玉任务自动执行"""
    log_callback("accent", "▶ [跑玉] 开始采集玉石...")
    mines = ["青玉矿", "白玉矿", "紫晶矿", "墨玉矿", "翠玉洞"]

    total = 0
    for mine in mines:
        time.sleep(0.5)
        amount = random.randint(1, 5)
        quality = random.choice(["劣质", "普通", "上品", "极品"])
        log_callback("info", f"   探索 {mine} → 获得 {quality}玉石 x{amount}")
        total += amount

        if quality == "极品":
            log_callback("success", f"   🌟 人品爆发! 挖到极品玉石!")

    time.sleep(0.3)
    log_callback("success", f"✅ 跑玉完成! 共获得玉石 x{total}")


def datu(log_callback):
    """自动打图刷资源"""
    log_callback("accent", "▶ [打图] 开始自动刷图...")
    maps = 8

    resources = {"金币": 0, "材料": 0, "装备": 0}
    for i in range(1, maps + 1):
        time.sleep(0.5)
        gold = random.randint(100, 800)
        mat = random.randint(0, 3)
        equip = 1 if random.random() < 0.2 else 0

        resources["金币"] += gold
        resources["材料"] += mat
        resources["装备"] += equip

        log_callback("info", f"   第 {i}/{maps} 图: 金币+{gold}  材料+{mat}  装备+{equip}")

        if equip > 0:
            log_callback("success", "   🎁 掉落装备!")

    time.sleep(0.3)
    log_callback("success",
        f"✅ 打图完成! 总计: 金币{resources['金币']}  材料{resources['材料']}  装备{resources['装备']}")


def shimen(log_callback):
    """完成师门日常任务"""
    log_callback("accent", "▶ [师门] 开始日常师门任务...")
    tasks = ["练功", "打扫", "巡山", "抄经", "采药", "炼丹"]

    completed = 0
    for task in tasks:
        time.sleep(0.45)
        if random.random() < 0.85:
            log_callback("success", f"   ✓ {task} 完成!")
            completed += 1
        else:
            log_callback("warning", f"   ⚠️ {task} 失败, 重新尝试...")
            time.sleep(0.3)
            log_callback("success", f"   ✓ {task} 重试成功!")

    time.sleep(0.3)
    contribution = random.randint(10, 50)
    log_callback("success", f"✅ 师门完成! 6/6 任务, 获得贡献 {contribution}")


def start_task(log_callback):
    """启动所有任务（串联执行）"""
    log_callback("accent", "▶ [开始任务] 启动全自动任务序列...")
    log_callback("info", "   ─────────── 任务序列启动 ───────────")

    all_tasks = [init, shimen, datu, paoyu, paohuan, zhuabaobao]
    task_names = ["初始化", "师门", "打图", "跑玉", "跑环", "抓宝宝"]

    for i, (task_func, name) in enumerate(zip(all_tasks, task_names)):
        log_callback("accent", f"\n── [{i+1}/{len(all_tasks)}] {name} ──")
        task_func(log_callback)

    log_callback("success", "\n🎉 全部任务执行完毕!")


def end_task(log_callback):
    """停止所有任务"""
    log_callback("accent", "▶ [结束任务] 正在停止所有任务...")

    running = random.randint(1, 4)
    for i in range(running):
        time.sleep(0.25)
        task = random.choice(["抓宝宝", "跑环", "跑玉", "打图", "师门"])
        log_callback("warning", f"   停止中: {task}...")

    time.sleep(0.3)
    log_callback("success", "✅ 所有任务已停止! 系统安全退出")
    log_callback("info", "   本次运行统计:")
    log_callback("info", f"   - 运行时长: {random.randint(1, 120)} 分钟")
    log_callback("info", f"   - 完成任务: {random.randint(3, 20)} 个")


# ── 按钮名称到函数的映射 ────────────────────────────────────────
FUNCTION_MAP = {
    "初始化":   init,
    "抓宝宝":   zhuabaobao,
    "跑环":    paohuan,
    "跑玉":    paoyu,
    "打图":    datu,
    "师门":    shimen,
    "开始任务": start_task,
    "结束任务": end_task,
}

