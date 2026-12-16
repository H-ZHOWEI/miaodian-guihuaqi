# -*- coding: utf-8 -*-
"""
秒点规划器 v1.23.0
根据每个账号当前秒点余额，模拟并生成「点赞 / 登录领奖 / 复制转账 / 打包」的执行方案。
用 Python 3.12 + tkinter，可打包为单文件 exe。
"""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext
import json
import csv
import os
import sys
import calendar
import unicodedata
import re
import shutil
import time
import hashlib
import tempfile
import threading
import subprocess
import urllib.request
import urllib.error
import datetime
import calendar

APP_NAME = "秒点规划器"
VERSION = "1.25.16"
APP_VERSION = VERSION   # 版本更新模块使用

# ===== 内置「版本更新」配置 =====
GITHUB_OWNER = "H-ZHOWEI"
GITHUB_REPO = "miaodian-guihuaqi"
UPDATE_MANIFEST_PRIMARY = ("https://raw.githubusercontent.com/%s/%s/main/version.json"
                           % (GITHUB_OWNER, GITHUB_REPO))
# 下载镜像轮换：直链 / ghproxy.net / gh-proxy.com / github.com/raw
_EXE_MIRROR_PREFIX = ["https://ghproxy.net/", "https://gh-proxy.com/"]
_UPDATE_SKIP_NETWORK = False   # 自测可置 True 跳过网络

WEEK_CN = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


# ===== 内置「版本更新」核心（无 GUI，纯函数）=====
def _app_dir():
    """程序所在目录：打包后为 exe 所在目录，源码运行为 py 所在目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def parse_version(v):
    """'1.10' -> (1,10,0)；'v1.9.2' -> (1,9,2)。按数字段比较，1.10 > 1.9。"""
    v = (v or "").strip().lstrip("vV")
    parts = []
    for seg in v.split("."):
        m = re.findall(r"\d+", seg)
        parts.append(int(m[0]) if m else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def cmp_version(a, b):
    pa, pb = parse_version(a), parse_version(b)
    return (pa > pb) - (pa < pb)


def update_config_path():
    return os.path.join(_app_dir(), "update_config.json")


def load_update_config():
    cfg = {"source": None, "skip_version": None}
    p = update_config_path()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


def save_update_config(cfg):
    try:
        with open(update_config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _mirror_urls(primary, nocache=True):
    """清单/下载地址 -> 多镜像列表（直链 + 代理镜像）。不使用 jsDelivr。"""
    def stamp(u):
        if not nocache:
            return u
        sep = "&" if "?" in u else "?"
        return u + sep + "_t=" + str(int(time.time() * 1000))

    urls = [stamp(primary)]
    for p in _EXE_MIRROR_PREFIX:
        urls.append(stamp(p.rstrip("/") + "/" + primary))
    if "raw.githubusercontent.com" in primary:
        alt = primary.replace("raw.githubusercontent.com", "github.com", 1)
        alt = re.sub(r"github\.com/([^/]+)/([^/]+)/main/",
                     r"github.com/\1/\2/raw/main/", alt, count=1)
        if alt != primary:
            urls.append(stamp(alt))
    return urls


def _http_get_bytes(url, start=None, end=None, timeout=30):
    headers = {"User-Agent": "Mozilla/5.0"}
    if start is not None:
        headers["Range"] = "bytes=%d-%s" % (start, end if end is not None else "")
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _fetch_manifest(urls):
    """并发请求多个清单地址，返回 (best_dict, hit_source) 或 (None, None)。"""
    results = {}

    def worker(u):
        try:
            raw = _http_get_bytes(u, timeout=10)
            txt = raw.decode("utf-8", "replace")
            if not txt.lstrip().startswith("{"):
                return
            d = json.loads(txt)
            if isinstance(d, dict) and d.get("version") and d.get("download_url"):
                results[u] = d
        except Exception:
            pass

    ths = [threading.Thread(target=worker, args=(u,), daemon=True) for u in urls]
    for t in ths:
        t.start()
    for t in ths:
        t.join(timeout=12)
    if not results:
        return None, None
    best = max(results, key=lambda u: parse_version(results[u].get("version", "0")))
    return results[best], best


def _probe_size(mirrors):
    for base in mirrors:
        try:
            req = urllib.request.Request(base, headers={"User-Agent": "Mozilla/5.0",
                                                        "Range": "bytes=0-0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                cr = r.headers.get("Content-Range", "")
                m = re.search(r"/\s*(\d+)", cr)
                if m:
                    return int(m.group(1))
                cl = r.headers.get("Content-Length")
                if cl:
                    return int(cl)
        except Exception:
            continue
    return 0


def verify_exe(path, sha256=None, size=None):
    """三重校验：存在 / MZ 头 / 大小 / SHA256。"""
    if not os.path.isfile(path):
        return False, "文件不存在"
    sz = os.path.getsize(path)
    if size and sz != size:
        return False, "文件大小不符（%d != %d）" % (sz, size)
    with open(path, "rb") as f:
        if f.read(2) != b"MZ":
            return False, "文件头不是 MZ（不是有效 exe）"
    if sha256:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        if h.hexdigest().lower() != sha256.lower():
            return False, "SHA256 校验失败"
    return True, "ok"


def download_update(download_url, dest, sha256=None, size=None,
                    on_progress=None, on_stage=None):
    """分段并发下载 + 断点续传 + 镜像轮换 + 校验。返回 (ok, msg)。"""
    mirrors = _mirror_urls(download_url)
    total = size or _probe_size(mirrors)
    if not total:
        return False, "无法获取文件大小（网络或地址错误）"
    if on_stage:
        on_stage("总大小 %.1f MB，开始下载…" % (total / 1024.0 / 1024.0))
    tmpdir = dest + ".parts"
    try:
        os.makedirs(tmpdir, exist_ok=True)
        seg = max(1, min(5, total // (1024 * 1024)))   # 每片 >=1MB，最多 5 片
        seg_size = total // seg
        segs = []
        for i in range(seg):
            s = i * seg_size
            e = total - 1 if i == seg - 1 else s + seg_size - 1
            segs.append((i, s, e))
        done = [0]
        lock = threading.Lock()
        errs = []
        part_paths = [os.path.join(tmpdir, "seg_%d" % i) for i in range(seg)]

        def try_seg(idx, s, e):
            part = part_paths[idx]
            existing = os.path.getsize(part) if os.path.isfile(part) else 0
            cur_s = s + existing
            if cur_s > e:
                return
            for mi, base in enumerate(mirrors):
                for attempt in range(3):
                    try:
                        data = _http_get_bytes(base, cur_s, e)
                        if not data:
                            continue
                        with open(part, "ab") as f:
                            f.write(data)
                        with lock:
                            done[0] += len(data)
                        return
                    except Exception as ex:
                        if mi == len(mirrors) - 1 and attempt == 2:
                            errs.append(str(ex)[:120])

        ths = [threading.Thread(target=try_seg, args=(i, s, e), daemon=True)
               for (i, s, e) in segs]
        for t in ths:
            t.start()
        while any(t.is_alive() for t in ths):
            if on_progress:
                on_progress(done[0], total)
            time.sleep(0.2)
        for t in ths:
            t.join(timeout=1)
        if on_progress:
            on_progress(done[0], total)
        for i in range(seg):
            p = part_paths[i]
            if not os.path.isfile(p) or os.path.getsize(p) == 0:
                return False, "分片 %d 下载失败：%s" % (i, errs[-1] if errs else "未知")
        with open(dest, "wb") as out:
            for i in range(seg):
                with open(part_paths[i], "rb") as pf:
                    shutil.copyfileobj(pf, out)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    ok, msg = verify_exe(dest, sha256, size)
    return (ok, msg) if ok else (False, msg)


def install_update(new_exe):
    """把下载好的 new_exe 就地替换为当前 exe。失败必还原，绝不退出。"""
    current = os.path.abspath(sys.executable)
    bak = current + ".bak"
    try:
        if os.path.isfile(bak):
            os.remove(bak)
    except Exception:
        pass
    try:
        base = os.path.splitext(os.path.basename(current))[0]
        neighbor = os.path.join(os.path.dirname(current), base + "_新版.exe")
        shutil.copy2(new_exe, neighbor)
    except Exception:
        pass
    try:
        os.rename(current, bak)            # Windows 允许重命名运行中的 exe
        shutil.copy2(new_exe, current)
        ok, msg = verify_exe(current)
        if not ok:
            try:
                os.remove(current)
            except Exception:
                pass
            os.rename(bak, current)
            return False, "安装校验失败，已还原原程序：" + msg
        return True, "ok"
    except Exception as ex:
        try:
            if os.path.isfile(bak):
                os.rename(bak, current)
        except Exception:
            pass
        return False, "安装失败，已尽量还原：" + str(ex)[:120]


def restart_app(root=None):
    """PyInstaller 单文件重启：剥离临时环境变量，拉起新实例成功后才退出旧实例。

    新 exe 刚被写入时可能被杀毒软件/Windows 短暂锁定，第一次 Popen 常
    报「拒绝访问」——旧版在这里直接吞掉异常然后退出，表现为「点了立即
    重启、软件关了却没再打开」。现在改为约 4 秒内多次重试；始终拉不起
    来就不退出，弹中文提示让用户手动双击，绝不把软件关掉。
    """
    exe = os.path.abspath(sys.executable)
    env = dict(os.environ)
    for k in ("_MEIPASS2", "_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE"):
        env.pop(k, None)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    proc = None
    last_err = ""
    for _ in range(8):                     # 约 4 秒内重试，等杀软放行新 exe
        try:
            proc = subprocess.Popen([exe], env=env, cwd=os.path.dirname(exe))
            break
        except Exception as ex:
            last_err = str(ex)[:120]
            time.sleep(0.5)
    if proc is None:
        # 拉不起来：保留旧窗口，提示手动打开，绝不退出
        try:
            messagebox.showerror(
                "重启失败",
                "新版本已安装完成，但自动重启没有成功（%s）。\n\n"
                "软件没有关闭——你现在可以继续使用，稍后手动双击桌面/文件夹里的\n"
                "「秒点规划器.exe」即可用上新版（同目录还有一份「秒点规划器_新版.exe」）。"
                % (last_err or "未知原因"))
        except Exception:
            pass
        return False
    # 新实例已成功拉起，旧实例安全退出（延时 2 秒兜底，不阻塞当前回调）
    try:
        if root is not None:
            root.quit()
    except Exception:
        pass
    threading.Timer(2, lambda: os._exit(0)).start()
    try:
        if root is not None:
            root.destroy()
    except Exception:
        pass
    return True


def cleanup_mei():
    """启动时清理历史残留的 _MEI 临时目录（跳过当前进程自己的解压目录）。"""
    try:
        tmp = tempfile.gettempdir()
        me = getattr(sys, "_MEIPASS", None)
        me_abs = os.path.abspath(me).lower() if me else None
        for name in os.listdir(tmp):
            if name.startswith("_MEI") and os.path.isdir(os.path.join(tmp, name)):
                p = os.path.abspath(os.path.join(tmp, name))
                if me_abs and p.lower() == me_abs:
                    continue
                shutil.rmtree(p, ignore_errors=True)
    except Exception:
        pass


def month_context(now=None, today_done=False):
    """返回日期上下文。
    today_done=False → 方案从今天排到月末；
    today_done=True  → 今天已操作过，从明天排到月末（若跨月则顺延到下月整月）。
    所有 day 字段均为「起始日所在月」的日历日。
    """
    now = now or datetime.date.today()
    start = now + datetime.timedelta(days=1) if today_done else now
    days = calendar.monthrange(start.year, start.month)[1]
    plan_days = max(1, days - start.day + 1)
    # 规划区间内的周日（weekday()==6）：这些天零收入、后端照常扣
    rest_days = set()
    for d in range(start.day, start.day + plan_days):
        try:
            if datetime.date(start.year, start.month, d).weekday() == 6:
                rest_days.add(d)
        except ValueError:
            pass
    return {
        "year": start.year,
        "month": start.month,
        "start_day": start.day,
        "days_in_month": days,
        "plan_days": plan_days,
        "weekday": WEEK_CN[start.weekday()],
        "rest_days": rest_days,      # 周日"休息日"：零收入日
        "today": now.day,            # 真实今天（用于日期栏显示）
        "today_year": now.year,
        "today_month": now.month,
        "today_days_in_month": calendar.monthrange(now.year, now.month)[1],
        "today_weekday": WEEK_CN[now.weekday()],
        "today_done": today_done,
        "cross_month": (start.month != now.month or start.year != now.year),
    }

# ---------- 默认参数 ----------
DEFAULTS = {
    "work_count": 4,        # 大号作品数量（轮换用）
    "work_price": 130,      # 每个作品复制定价
    "like_gain": 1,         # 每次点赞获得秒点
    "like_per_day": 20,     # 每天点赞次数上限
    "login_bonus": 100,     # 每日登录奖励
    "login_days_cap": 7,    # 每月可领登录奖励天数
    "expiry_days": 7,       # 免费秒点有效期（天）·按用户确认以7天为准，可在参数里调整
    "copy_fee_pct": 20,     # 复制手续费百分比（作者实得 = 定价 * (1 - fee%)）
    "backend_projects": 3,  # 大号后端项目数
    "backend_per_day": 20,  # 每个后端项目每天扣费
    "pack_cost": 300,       # 打包一次消耗
    "plan_days": 30,        # 规划天数（自动 = 今天到月末，运行时覆盖）
    "copy_limit": 40,       # 单个作品累计复制上限：满40次后下线换新，超过后大号收不到点
    "publish_cost": 20,     # 发布/上架一个新作品消耗的大号秒点
}

PARAM_LABELS = [
    ("work_count", "作品数量"), ("work_price", "作品定价(点)"),
    ("like_gain", "每次点赞(点)"), ("like_per_day", "每日点赞次数"),
    ("login_bonus", "登录奖励(点)"), ("login_days_cap", "登录月上限(天)"),
    ("expiry_days", "有效期(天)"), ("copy_fee_pct", "复制手续费(%)"),
    ("backend_projects", "后端项目数"), ("backend_per_day", "每项目每天扣(点)"),
    ("pack_cost", "打包消耗(点)"), ("plan_days", "规划天数(自动)"),
]


# ---------- 核心算法（纯函数，便于测试）----------
def _consume(queue, need):
    """从最老批次开始扣 need 点，返回剩余队列。"""
    if need <= 0:
        return queue
    rest = need
    out = []
    for s, a in queue:
        if rest > 0:
            take = min(a, rest)
            rest -= take
            if a - take > 0:
                out.append((s, a - take))
        else:
            out.append((s, a))
    return out


def _total(queue):
    return sum(a for _, a in queue)


def _expire(queue, day, expiry):
    return [(s, a) for s, a in queue if day - s < expiry]


def _disp_w(s):
    """字符串显示宽度：中文等全角字符按 2 列算，供纯文本表格对齐。"""
    return sum(2 if unicodedata.east_asian_width(c) in "FWA" else 1 for c in str(s))


def _pad(s, width, align="left"):
    """按显示宽度补空格到 width 列，中文不再歪歪扭扭。"""
    s = str(s)
    gap = width - _disp_w(s)
    if gap <= 0:
        return s
    return (s + " " * gap) if align == "left" else (" " * gap + s)


def _day_text(year, month, day, days_in_month=None):
    """把「当月第 day 天」转成真实日期文本；超过当月天数自动跨到下个月显示。"""
    if days_in_month is None:
        days_in_month = calendar.monthrange(year, month)[1]
    if day <= days_in_month:
        return "%d月%d日" % (month, day)
    y2, m2 = (year + 1, 1) if month == 12 else (year, month + 1)
    return "%d月%d日" % (m2, day - days_in_month)


def _real_date(year, month, day):
    """把「当月第 day 天」换成真实日期：day=1 为当月1号，day<=0 往前跨月、
    超过月末往后跨月，跨年自动进位。供过期批次（获得日可为负）统一换算。"""
    return datetime.date(year, month, 1) + datetime.timedelta(days=int(day) - 1)


def _date_stamp(year, month, day, days_in_month=None):
    """平台口径的日期戳 YYYY-MM-DD；day<=0 往前跨月、超月末往后跨月、跨年自动进位。"""
    t = _real_date(year, month, day)
    return "%04d-%02d-%02d" % (t.year, t.month, t.day)


def _expire_stamp(year, month, day, days_in_month=None):
    """平台口径的到期时间戳：到期日当天 23:59 失效（平台明细：xx/xx 23:59 到期）。"""
    return _date_stamp(year, month, day, days_in_month) + " 23:59"


def _parse_expire_at(value, default_time="23:59"):
    """解析用户手填的到期时间；兼容 YYYY-MM-DD、YYYY-MM-DD HH:MM 和旧版纯日期。

    返回 datetime；无效返回 None。用户没填时间时默认当天 23:59。
    """
    s = str(value or "").strip()
    if not s:
        return None
    try:
        if len(s) >= 16:
            return datetime.datetime.strptime(s[:16], "%Y-%m-%d %H:%M")
        return datetime.datetime.combine(
            datetime.date.fromisoformat(s[:10]),
            datetime.time(int(default_time[:2]), int(default_time[3:5])))
    except Exception:
        return None


def _expire_date(value):
    """从批次 expire 字段取日期部分，兼容旧版「只有日期」与新版「日期 23:59」。"""
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except Exception:
        return None


def _daily_gain(p):
    """每个运营日的固定获得 = 登录奖励 + 每次点赞×每日点赞次数（默认 100+1×20=120）。
    用于推算「七天前那批」的大小：平台每晚过期的是七天前获得的那批，而每天
    获得量固定，所以今晚过期的就是约一份每日获得量，而不是把余额均分7份。
    """
    try:
        return max(1.0, float(p.get("login_bonus", DEFAULTS["login_bonus"]))
                   + float(p.get("like_gain", DEFAULTS["like_gain"]))
                   * float(p.get("like_per_day", DEFAULTS["like_per_day"])))
    except Exception:
        return float(DEFAULTS["login_bonus"]) + float(DEFAULTS["like_gain"]) * float(DEFAULTS["like_per_day"])


def _initial_queue(ac, p, start_day, ctx=None):
    """构造账号初始秒点队列。

    普通情况：当前余额整批视为「起始日获得」，有效期后过期。
    用户在设置页手填「即将过期秒点数 + 到期时间」时：
      把这笔秒点单独作为一批，队列获得日 = 到期日 - 有效期，使它在所选那天
      23:59 到期；剩余余额仍按今天获得、有效期后过期。跨月/跨年按真实日历换算。
    旧配置若只有 expire_today=True（没有手填字段），保留旧口径兜底：
      今晚过期 = 七天前那批，批大小=每日获得量，每晚一批。
    负余额不走队列（记为欠费 debt），保持原逻辑。
    """
    bal = float(ac.get("balance", 0))
    if bal <= 0:
        return []
    expiry = max(1, int(p.get("expiry_days", 7)))
    try:
        manual_amt = max(0.0, float(ac.get("expire_amount", 0) or 0))
    except Exception:
        manual_amt = 0.0
    manual_exp = _parse_expire_at(ac.get("expire_at"))
    if manual_amt > 0.004 and manual_exp is not None and ctx:
        try:
            start_date = datetime.date(int(ctx["year"]), int(ctx["month"]), int(start_day))
            delta = (manual_exp.date() - start_date).days
            qday = int(start_day) + delta - expiry
            first = round(min(manual_amt, bal), 6)
            left = round(bal - first, 6)
            out = [(qday, first)]
            if left > 0.004:
                out.append((int(start_day), left))
            return out
        except Exception:
            pass
    if ac.get("expire_today"):
        gain = _daily_gain(p)
        out = []
        left = bal
        for i in range(expiry + 1):
            if left <= 0.004:
                break
            amt = round(min(gain, left), 6)
            out.append((start_day - expiry + i, amt))
            left = round(left - amt, 6)
        if left > 0.004 and out:  # 余额超过窗口：多余并入最近批（获得日最大、最晚过期）
            out[-1] = (out[-1][0], round(out[-1][1] + left, 6))
        return out
    return [(start_day, bal)]


def _init_work_state(p, works=None):
    """构造可变的作品状态副本：[{name, copies, active}, ...]。

    works 为用户在界面维护的大号作品列表；缺省时按 work_count 生成默认作品。
    copies 是累计被复制次数（用户手填 + 系统自动累计）；满 copy_limit 的作品
    自动视为下线（active=False），不再分派复制，避免超过40次后大号白干。
    """
    limit = int(p.get("copy_limit", DEFAULTS["copy_limit"]))
    if works:
        out = []
        for w in works:
            cp = int(w.get("copies", 0) or 0)
            out.append({"name": str(w.get("name", "作品")),
                        "copies": cp, "start_copies": cp,
                        "active": bool(w.get("active", True)) and cp < limit})
        return out
    return [{"name": "作品%d" % (i + 1), "copies": 0, "start_copies": 0, "active": True}
            for i in range(max(1, int(p["work_count"])))]


def soon_expire_batches(ledger, notes, today=None, within=3):
    """从真实台账算「最近 within 天内（含今天）有秒点到期的账号」。

    ledger: {账号备注: [批次, ...]}，批次含 expire / remaining。
    notes:  账号备注列表（面板顺序），用于聚合后按面板顺序输出。
    返回 [{note, total, soonest, days_left, batches:[{expire, amount, ...}]}, ...]，
    只保留最近 within 天内（0 <= 到期天数 < within）仍有效（remaining>0、未流失）
    的批次；同一号多批合并，按最早到期日排序（今天的排最前）。

    用途：提醒用户「优先用这些号的秒点」，别让快过期的批次白白流失。
    """
    today = today or datetime.date.today()
    out = []
    for note in (notes or []):
        if not note:
            continue
        picked = []
        total = 0.0
        soonest = None
        for b in (ledger.get(note, []) if ledger else []):
            ed = _expire_date(b.get("expire"))
            if ed is None:
                continue
            left = (ed - today).days
            if left < 0 or left >= within:
                continue
            amt = float(b.get("remaining", 0) or 0)
            if amt <= 0.004:
                continue
            picked.append({"expire": b["expire"], "amount": round(amt, 2),
                           "left": left, "src": b.get("src", "")})
            total += amt
            if soonest is None or left < soonest:
                soonest = left
        if picked and total > 0.004:
            out.append({"note": note, "total": round(total, 2),
                        "soonest": soonest, "batches": picked})
    out.sort(key=lambda x: (x["soonest"], x["note"]))
    return out


def priority_start_note(small_notes, soon, within=3):
    """挑出「最近 within 天内最早到期」的小号，作为复制轮换的起点。

    只改起点，不改面板轮换顺序、作品轮换、每天 1 笔、周日不占轮次等设定——
    因此仍是「按设定顺序轮换、不临时换号」。没有快到期小号时返回 None，
    此时方案回退到「按上次真实操作顺延」的口径。
    """
    for s in (soon or []):
        n = s.get("note")
        if (n in (small_notes or []) and s.get("soonest") is not None
                and s["soonest"] < within):
            return n
    return None


def _copy_schedule(p, start_day, rest_days, notes, work_count,
                   work_names=None, start_copy=None, start_note=None):
    """按用户设定生成复制排期（跨小号共享）。

    设定：每天只复制 1 笔；小号按顺序轮换（小号1→小号2→小号3→小号1…）；
    作品按顺序循环（作品1→2→3→4→作品1…）；周日休息，不复制、也不占轮次。
    **起点跟随上一次真实操作**（start_copy=(账号, 作品)）：从上次的下一个号、
    下一个作品接着排；不再用「总次数」分别对小号数和作品数取模——两者数量
    不同时账号与作品会错开（例如上次是 2号→作品1，下一次却还是 2号→作品3）。
    **快到期优先**（start_note）：传入最近三天有秒点到期的号时，把账号起点改为
    这个号（轮换顺序与作品轮换都不变、不临时换号）；缺省则回退到上次操作顺延。
    返回 {日历日: (账号备注, 作品index0基)}。
    某天轮到的号余额不足、或该作品已满 40 次时，这一格按设定作废，
    不会临时换号或换作品，保证「一开始设定的配对」始终不变。
    """
    notes = [n for n in (notes or []) if n]
    out = {}
    wc = int(work_count)
    if not notes or wc <= 0:
        return out
    names = list(work_names or ["作品%d" % (i + 1) for i in range(wc)])
    ni, wi = 0, 0
    if start_copy:
        sn, sw = start_copy
        if sn in notes:
            ni = (notes.index(sn) + 1) % len(notes)
        if sw in names:
            wi = (names.index(sw) + 1) % wc
    # 快到期优先：把账号起点改成这个号；作品起点仍按上次操作顺延，互不影响
    if start_note and start_note in notes:
        ni = notes.index(start_note)
    k = 0
    days = int(p["plan_days"])
    for d in range(int(start_day), int(start_day) + days):
        if d in (rest_days or set()):
            continue
        out[d] = (notes[(ni + k) % len(notes)], (wi + k) % wc)
        k += 1
    return out


def simulate_small(ac, p, start_day=1, rest_days=None, cal=None, work_state=None,
                   today_ops=None, copy_turns=None, ctx=None):
    """模拟一个小号。返回 (copies, daily_events, author_income, end_balance, login_used, queue)
    start_day: 方案起始的真实日历日（今天几号），所有 day 均为日历日。
    rest_days: 周日集合，这些天零收入（不点赞、不登录、不复制），但秒点照常过期。
    cal: {"year","month","days"} 日历信息，供过期标注跨月显示真实日期；缺省按「N日」标注。
    work_state: 大号作品状态（跨小号共享、原地累计复制次数）；缺省按作品数生成。
    today_ops: 今日已手动做过的操作 {"like": bool, "copy": int, "copy_works": list}；
               首日跳过相应安排，避免与用户已经点过的快捷操作重复加/扣秒点。

    复制规则（用户设定，跨号共享）：每天只复制 1 笔；小号按顺序轮换；
    作品按 1→2→3→4 循环；周日休息、不占轮次。
    copy_turns: {日历日: 作品index0基}，只包含「轮到本号复制」的日子（见 _copy_schedule）。
                某天余额不足或作品已满时，这一格作废，不会换号换作品。
    """
    rest_days = rest_days or set()
    today_ops = today_ops or {}
    copy_turns = copy_turns or {}
    like_gain = p["like_gain"] * p["like_per_day"]
    login_left = max(0, p["login_days_cap"] - int(ac.get("login_claimed", 0)))
    login_granted = 0  # 方案窗口内实际领到的登录奖励次数
    # 负余额=欠费：如实记为债务，后续收益须先偿还，不能用「从0开始」抹掉
    debt = max(0.0, -float(ac.get("balance", 0)))
    queue = _initial_queue(ac, p, start_day, ctx)  # 手填即将到期批次 / 旧版勾选兜底
    copies = []       # (day, work_index_1based)
    events = []       # 每日事件 list of (day, action, amount, balance)
    work_count = max(1, p["work_count"])
    work_state = work_state if work_state is not None else _init_work_state(p)
    limit = int(p.get("copy_limit", DEFAULTS["copy_limit"]))
    price = p["work_price"]

    def _bal():
        return round(_total(queue) - debt, 2)

    for d in range(start_day, start_day + p["plan_days"]):
        # 秒点过期是真实发生的余额减少，显式记一笔，保证逐笔账目能跟平台对上
        before_expire = _total(queue) - debt
        queue = _expire(queue, d, p["expiry_days"])
        expired = round(before_expire - (_total(queue) - debt), 2)
        if expired > 0.005:
            events.append((d, "秒点过期", -expired, _bal()))
        if d in rest_days:
            # 周日：不点赞、不领登录奖、不复制；只记录零收入
            events.append((d, "周日休息(无收入)", 0, _bal()))
        else:
            is_first = (d == start_day)
            # 今日已手动点赞 → 首日不再重复安排点赞收益（登录奖仍按规则发）
            gain = 0 if (is_first and today_ops.get("like")) else like_gain
            login_flag = login_left > 0
            if login_flag:
                gain += p["login_bonus"]
                login_left -= 1
                login_granted += 1
            # 有欠费时，收益先冲抵债务，剩余才入队（队列=可用秒点）
            pay = 0
            if debt > 0 and gain > 0:
                pay = min(debt, gain)
                debt -= pay
                gain -= pay
            if gain > 0:
                queue.append((d, float(gain)))
            # 每笔都记录「这笔操作之后」的真实余额，不再全部填成日终值。
            # 还债是收入的内部去向：合并进文案说明，不单列一笔金额对不上的账。
            now = _bal()
            if is_first and today_ops.get("like") and not login_flag:
                label = "今天已点赞(跳过)"
            else:
                label = "登录领奖+点赞" if login_flag else "点赞"
            if p["expiry_days"] > 0:
                if cal:
                    label += "(本批%s到期)" % _expire_stamp(
                        cal["year"], cal["month"], d + p["expiry_days"], cal["days"])
                else:
                    label += "(本批第%d天到期)" % (d + p["expiry_days"])
            if pay > 0:
                label += "(其中%g还欠费)" % round(pay, 2)
            events.append((d, label, round(gain + pay, 2), now))

            # 复制按用户设定：每天 1 笔，小号顺序轮换、作品 1→2→3→4 循环；
            # copy_turns 里只有「轮到本号」的日子，那天该复制哪个作品也已定好。
            # 说明：手动复制时余额已实时扣减，方案从扣后余额出发，不会重复扣点；
            # 今日已复制次数只在方案文本里「体现」，不在这里再减一次（否则重复计算）。
            wi = copy_turns.get(d)
            # 首日若该号今天已手动复制过，则不再给它安排复制（避免一天两次）
            skip_copy = bool(is_first and today_ops.get("copy", 0))
            if (not skip_copy and wi is not None and 0 <= wi < len(work_state)
                    and price > 0 and _total(queue) >= price):
                w = work_state[wi]
                if w["active"] and w["copies"] < limit:
                    queue = _consume(queue, price)
                    copies.append((d, wi + 1))
                    w["copies"] += 1
                    w.setdefault("_log", []).append(int(d))  # 供方案每日推进作品次数
                    if w["copies"] >= limit:
                        w["active"] = False
                    events.append((d, "复制→%s" % w["name"], -price, _bal()))

    author_income = len(copies) * price * (1 - p["copy_fee_pct"] / 100.0)
    # 剩余批次 [(获得日, 剩余点)]：获得日+有效期=过期日，供到期预警
    return copies, events, author_income, _total(queue) - debt, login_granted, queue


def simulate_big(ac, p, income_by_day, start_day=1, rest_days=None, pack_on_start=False,
                 cal=None, today_ops=None, ctx=None):
    """模拟大号。income_by_day: dict day(日历日)->小号转账金额。
    rest_days: 周日集合，这些天零收入，但后端照常扣费。
    pack_on_start: 用户勾选「起始日打包」→ 仅在起始日打包一次并扣点；平时不自动打包。
    today_ops: 今日已手动操作 {"like": bool}；首日跳过已做过的点赞，避免重复安排。
    返回 (packs, events, end_balance, login_used, packable_days)
      packs: 实际打包的日期列表；packable_days: 余额达到打包线、可随时手动打包的日期列表。
    """
    rest_days = rest_days or set()
    today_ops = today_ops or {}
    like_gain = p["like_gain"] * p["like_per_day"]
    login_left = max(0, p["login_days_cap"] - int(ac.get("login_claimed", 0)))
    login_granted = 0  # 方案窗口内实际领到的登录奖励次数
    # 负余额=欠费：后端照扣造成的欠费如实保留，收款先还债
    debt = max(0.0, -float(ac.get("balance", 0)))
    queue = _initial_queue(ac, p, start_day, ctx)  # 手填即将到期批次 / 旧版勾选兜底
    packs = []
    events = []
    packable_days = []
    backend = p["backend_projects"] * p["backend_per_day"]
    pack_cost = p["pack_cost"]

    def _bal():
        return round(_total(queue) - debt, 2)

    for d in range(start_day, start_day + p["plan_days"]):
        # 秒点过期：真实减少，显式记一笔
        before_expire = _total(queue) - debt
        queue = _expire(queue, d, p["expiry_days"])
        expired = round(before_expire - (_total(queue) - debt), 2)
        if expired > 0.005:
            events.append((d, "秒点过期", -expired, _bal()))
        is_rest = d in rest_days
        is_first = (d == start_day)
        inc = 0.0 if is_rest else income_by_day.get(d, 0.0)
        day_gain = 0.0
        if not is_rest:
            # 今日已手动点赞 → 首日不重复安排点赞收益（登录奖仍按规则发）
            day_gain = 0 if (is_first and today_ops.get("like")) else like_gain
            if login_left > 0:
                day_gain += p["login_bonus"]
                login_left -= 1
                login_granted += 1
        # 收款/点赞先冲抵欠费，剩余才成为可用秒点
        income = day_gain + inc
        pay = 0.0
        if debt > 0 and income > 0:
            pay = min(debt, income)
            debt -= pay
            income -= pay
        if income > 0:
            queue.append((d, float(income)))
        # 收入事件记原始金额，余额快照为扣债入队后的真实值
        if is_rest:
            events.append((d, "周日休息(无收款)", 0, _bal()))
        else:
            label = "收款+活跃"
            if p["expiry_days"] > 0:
                if cal:
                    label += "(本批%s到期)" % _expire_stamp(
                        cal["year"], cal["month"], d + p["expiry_days"], cal["days"])
                else:
                    label += "(本批第%d天到期)" % (d + p["expiry_days"])
            if pay > 0:
                label += "(其中%g还欠费)" % round(pay, 2)
            events.append((d, label, round(day_gain + inc, 2), _bal()))

        # 后端扣费：周日照常扣。余额不足时不再停在0，而是形成欠费（负余额）
        avail = _total(queue)
        if backend > avail:
            short = backend - avail
            queue = []
            debt += short
            events.append((d, "后端扣费(含欠费)", -backend, _bal()))
        else:
            queue = _consume(queue, backend)
            events.append((d, "后端扣费", -backend, _bal()))

        # 打包：只按用户勾选在起始日执行一次；之后余额够仅提示、不自动扣
        cur_bal = _total(queue) - debt
        if pack_on_start and is_first and not is_rest and pack_cost > 0 and cur_bal >= pack_cost:
            queue = _consume(queue, pack_cost)
            packs.append(d)
            events.append((d, "打包(按你勾选)", -pack_cost, _bal()))
        elif pack_cost > 0 and cur_bal >= pack_cost:
            packable_days.append(d)

    # 剩余批次 [(获得日, 剩余点)]：获得日+有效期=过期日，供到期预警
    return packs, events, _total(queue) - debt, login_granted, packable_days, queue


def build_plan(accounts, p, ctx=None, pack_on_start=False, works=None,
               today_ops=None, manual_batches=None):
    """生成 (完整文本, csv行列表, 分板块列表, 每日动作表, 每日余额曲线, 每日登录曲线, 到期信息, 作品曲线)。
    每日动作表: {日: {账号备注: [动作, ...]}}，供「确认采用」后主页面每日展示。
    余额/登录曲线: {日: {账号备注: 当天结束值}}，供采用后按日期自动推进当前秒点。
    到期信息: {账号备注: [(获得日, 过期日, 剩余点), ...]}，供到期预警与今日面板提醒。
    works: 大号作品列表 [{name, copies, active}]；缺省按作品数生成默认作品。
    today_ops: {账号备注: {"like": bool, "copy": int}} 今日已手动操作，首日跳过避免重复。
    manual_batches: 手动操作产生的大号收款批次，并入方案到期提醒与说明。
    """
    ctx = ctx or month_context()
    today_ops = today_ops or {}
    manual_batches = manual_batches or []
    start_day = ctx["start_day"]
    rest_days = ctx.get("rest_days", set())
    # 规划天数强制与「今天到月末」一致，避免残留旧值
    p = dict(p)
    p["plan_days"] = ctx["plan_days"]

    bigs = [a for a in accounts if a["role"] == "big"]
    smalls = [a for a in accounts if a["role"] == "small"]
    if not bigs:
        raise ValueError("缺少大号，请保留一个大号账号。")
    big = bigs[0]

    # 先跑小号：作品状态跨所有小号共享、原地累计复制次数（满40次自动下线）
    cal = {"year": ctx["year"], "month": ctx["month"], "days": ctx["days_in_month"]}
    work_state = _init_work_state(p, works)
    copy_limit = int(p.get("copy_limit", DEFAULTS["copy_limit"]))
    # 复制设定（跨号共享）：每天 1 笔，小号顺序轮换、作品 1→2→3→4 循环，周日不占轮次。
    # sched: {日: (账号备注, 作品index0基)}；turns_by_note 供每个小号只挑自己的日子。
    sched = _copy_schedule(p, start_day, rest_days, [a["note"] for a in smalls],
                           len(work_state),
                           work_names=[w["name"] for w in work_state],
                           start_copy=ctx.get("last_copy"),
                           start_note=ctx.get("start_note"))
    turns_by_note = {}
    for _d, (_nt, _wi) in sched.items():
        turns_by_note.setdefault(_nt, {})[_d] = _wi
    small_results = []
    income_by_day = {}
    for ac in smalls:
        copies, ev, author_income, endbal, login_used, q = simulate_small(
            ac, p, start_day, rest_days, cal=cal, work_state=work_state,
            today_ops=today_ops.get(ac["note"], {}),
            copy_turns=turns_by_note.get(ac["note"], {}), ctx=ctx)
        small_results.append((ac, copies, ev, author_income, endbal, login_used, q))
        per = p["work_price"] * (1 - p["copy_fee_pct"] / 100.0)
        for d, wi in copies:
            income_by_day[d] = income_by_day.get(d, 0.0) + per

    packs, bev, bend, big_login_used, packable_days, bqueue = simulate_big(
        big, p, income_by_day, start_day, rest_days, pack_on_start, cal=cal,
        today_ops=today_ops.get(big["note"], {}), ctx=ctx)

    # ---- 到期预警：平台优先消耗「即将到期」的秒点；到期没用掉的批次会自然流失 ----
    # 每个批次记录 (获得日, 过期日=获得日+有效期, 剩余点)。当前余额近似按「起始日获得」
    # 计算有效期，实际到期日以平台【秒点详情】里最近一笔即将到期的秒点为准。
    # 同日获得的批次合并为一行，避免重复显示。
    def _merge_batches(q):
        merged = {}
        for s, a in q:
            if a > 0.005:
                key = (s, s + p["expiry_days"])
                merged[key] = round(merged.get(key, 0.0) + a, 2)
        return [(s, e, a) for (s, e), a in sorted(merged.items())]

    expiry_info = {}   # note -> [(获得日, 过期日, 剩余点)]
    for ac, copies, ev, ai, eb, lu, q in small_results:
        batches = _merge_batches(q)
        if batches:
            expiry_info[ac["note"]] = batches
    bb = _merge_batches(bqueue)
    if bb:
        expiry_info[big["note"]] = bb

    # ---- 文本方案：分板块构建，便于 GUI 分页展示 ----
    sec_overview, sec_today, sec_daily, sec_copy, sec_big = [], [], [], [], []

    # 板块1：总览与规则
    sec_overview.append("%s 方案（%d月%d日 %s 起，至%d月末共 %d 天）" %
                        (APP_NAME, ctx["month"], ctx["start_day"], ctx["weekday"],
                         ctx["month"], ctx["plan_days"]))
    if ctx.get("today_done"):
        sec_overview.append("※ 你已勾选「今天(%d月%d日)全部操作过」，本方案从明天开始排。" %
                            (ctx["today_month"], ctx["today"]))
    per = p["work_price"] * (1 - p["copy_fee_pct"] / 100.0)
    sec_overview.append("规则：作品定价 %d 点，手续费 %d%% → 大号每得 %g 点/次" %
                        (p["work_price"], p["copy_fee_pct"], per))
    sec_overview.append("      点赞 +%d/天（%d次×%d点）；登录前 %d 天 +%d/天；有效期 %d 天" %
                        (p["like_gain"] * p["like_per_day"], p["like_per_day"], p["like_gain"],
                         p["login_days_cap"], p["login_bonus"], p["expiry_days"]))
    sec_overview.append("      后端 %d 项×%d = %d/天；打包 %d 点/次" %
                        (p["backend_projects"], p["backend_per_day"],
                         p["backend_projects"] * p["backend_per_day"], p["pack_cost"]))
    if rest_days:
        rest_txt = "、".join("%d日" % d for d in sorted(rest_days))
        sec_overview.append("★ 周日（%s）为休息日：全天无点赞/登录/复制/打包收入，后端照常扣费。" % rest_txt)

    # 到期提醒：官方规则——平台优先消耗「即将到期」的秒点；到期没用掉就自然流失
    warn_lines = []
    for note in [ac["note"] for ac in smalls] + [big["note"]]:
        for s, e, a in expiry_info.get(note, []):
            if e <= start_day + p["plan_days"]:
                warn_lines.append("  ⚠ %s：%g 点（%s 发生）到期时间 %s，没用掉就流失"
                                  % (note, a,
                                     _date_stamp(ctx["year"], ctx["month"], s, ctx["days_in_month"]),
                                     _expire_stamp(ctx["year"], ctx["month"], e, ctx["days_in_month"])))
    # 最近三天快到期账号：提醒优先用，并说明方案起点已按此调整
    soon_ctx = ctx.get("soon_expire") or []
    if soon_ctx:
        pri_bits = []
        role_by_note = {a["note"]: a.get("role") for a in accounts}
        for s in soon_ctx:
            when = ("今天" if s["soonest"] == 0 else
                    "明天" if s["soonest"] == 1 else "%d天后" % s["soonest"])
            action = "优先打包、升级项目" if role_by_note.get(s["note"]) == "big" else "优先复制"
            pri_bits.append("%s %g点（%s到期，%s）" % (s["note"], s["total"], when, action))
        sec_overview.append("★ 优先用这些号的秒点（最近3天内到期，没用掉会流失）：" +
                            "；".join(pri_bits))
        if ctx.get("start_note"):
            sec_overview.append("  方案已把「%s」作为复制轮换起点优先消耗；"
                                "轮换顺序与作品循环不变，仍按设定走、不临时换号。" %
                                ctx["start_note"])
    if warn_lines:
        sec_overview.append("到期提醒（平台优先消耗快到期的秒点，先到期的先扣）：")
        sec_overview += warn_lines
    elif not soon_ctx:
        sec_overview.append("到期提醒：规划期内没有秒点会到期流失。")

    # 已记录的用户手动操作（永久保留，方案首日已跳过重复安排）
    if today_ops:
        done_bits = []
        for note, op in today_ops.items():
            bits = []
            if op.get("like"):
                bits.append("已点赞")
            if op.get("copy"):
                bits.append("已复制%d次" % int(op["copy"]))
            if op.get("publish"):
                bits.append("已发布应用")
            if bits:
                done_bits.append("%s：%s" % (note, "、".join(bits)))
        if done_bits:
            sec_overview.append("★ 你今天已记录的操作（方案首日不重复安排）：" + "；".join(done_bits))

    # 大号快捷收款批次到期：并入方案，方便一眼核对（如3个小号同日复制共240点7天后到期）
    if manual_batches:
        # 只显示尚未到期的批次（可能落在下月，不能按方案月末过滤掉）
        today_date = datetime.date(ctx.get("today_year", ctx["year"]),
                                   ctx.get("today_month", ctx["month"]),
                                   ctx.get("today", start_day))
        mb_by_exp = {}
        for b in manual_batches:
            try:
                exp = _expire_date(b["expire"])
                if exp is None:
                    continue
                if exp >= today_date:
                    mb_by_exp.setdefault(exp, []).append((b.get("name", "作品"), float(b["amount"])))
            except Exception:
                continue
        if mb_by_exp:
            sec_overview.append("★ 大号手动收款到期（已计入当前余额，到期没用会流失）：")
            for exp in sorted(mb_by_exp)[:4]:
                items = mb_by_exp[exp]
                total = round(sum(a for _, a in items), 2)
                sec_overview.append("  ⚠ %s 23:59：共 %g 点（%s）" %
                                    (exp.strftime("%Y-%m-%d"), total,
                                     "、".join("%s%g" % (n, a) for n, a in items[:3])))

    # 板块2：首日各号该做什么
    day_label = "明天" if ctx.get("today_done") else "今天"
    sec_today.append("【%s（%d月%d日 %s）各号该做什么】" %
                     (day_label, ctx["month"], ctx["start_day"], ctx["weekday"]))
    notes = [ac["note"] for ac in smalls] + [big["note"]]
    if start_day in rest_days:
        sec_today.append("  ★ 起始日是周日：所有号都不登录、不点赞、不复制、不打包，全部静默；")
        sec_today.append("    只有大号后端照扣 %d 点。等周一再恢复操作。" %
                         (p["backend_projects"] * p["backend_per_day"]))
    else:
        today_turn = sched.get(start_day)   # (账号备注, 作品index0基) 或 None
        for ac, copies, ev, ai, eb, lu, _q in small_results:
            login_left = max(0, p["login_days_cap"] - int(ac.get("login_claimed", 0)))
            today_copies = [wi for d, wi in copies if d == start_day]
            login_txt = "登录领奖+点赞" if login_left > 0 else "点赞(已领满登录)"
            if today_turn and today_turn[0] == ac["note"]:
                wname = work_state[today_turn[1]]["name"] if (
                    0 <= today_turn[1] < len(work_state)) else "作品"
                if today_copies:
                    cp = "，复制：「%s」（按设定轮到本号）" % wname
                else:
                    cp = "，本应复制「%s」但余额不够付 %d 点，这一次跳过、先攒点" % (
                        wname, p["work_price"])
            else:
                cp = "，今天不复制（按设定每天 1 笔，今天轮到 %s）" % (
                    today_turn[0] if today_turn else "—")
            sec_today.append("  · %s：%s%d 次%s" %
                             (ac["note"], login_txt, p["like_per_day"], cp))
        big_login_left = max(0, p["login_days_cap"] - int(big.get("login_claimed", 0)))
        big_login_txt = "登录领奖+点赞" if big_login_left > 0 else "点赞(已领满登录)"
        pack_today = "；【按你勾选】今天打包一次 -%d 点" % p["pack_cost"] if (
            pack_on_start and packs) else "；今天不打包"
        sec_today.append("  · %s：%s%d 次（后端今天照扣 %d 点）%s" %
                         (big["note"], big_login_txt, p["like_per_day"],
                          p["backend_projects"] * p["backend_per_day"], pack_today))

    # 板块3：逐日行动预览
    sec_daily.append("每个号每天具体做什么，照着做即可")
    actions_by_day = {}   # day -> {note: [动作文本]}
    def _short_action(a):
        if "登录领奖+点赞" in a:
            return "登录+点赞"
        if a == "点赞":
            return "点赞"
        if "周日休息" in a:
            return "静默(周日)"
        if "复制→" in a:
            return a.replace("复制→", "复制")
        if "打包" in a:
            return "★打包"
        if "后端扣费" in a:
            return "后端照扣"
        if "收款+活跃" in a:
            return "收款"
        return a
    for ac, copies, ev, ai, eb, lu, _q in small_results:
        for d, action, amt, bal in ev:
            acts = actions_by_day.setdefault(d, {}).setdefault(ac["note"], [])
            s = _short_action(action)
            if s not in acts:
                acts.append(s)
    for d, action, amt, bal in bev:
        acts = actions_by_day.setdefault(d, {}).setdefault(big["note"], [])
        s = _short_action(action)
        if s not in acts:
            acts.append(s)
    big_login_left_daily = max(0, p["login_days_cap"] - int(big.get("login_claimed", 0)))
    for d in range(start_day, start_day + p["plan_days"]):
        week = WEEK_CN[datetime.date(ctx["year"], ctx["month"], d).weekday()]
        tag = "  ★周日休息日" if d in rest_days else ""
        sec_daily.append("  ── %d日(%s)%s" % (d, week, tag))
        day_map = actions_by_day.setdefault(d, {})
        # 大号的点赞/登录领奖不单独记事件，这里补上，方便逐日执行时逐号照做
        if d not in rest_days:
            base = "登录+点赞" if big_login_left_daily > 0 else "点赞"
            if big_login_left_daily > 0:
                big_login_left_daily -= 1
            big_acts = day_map.setdefault(big["note"], [])
            if base not in big_acts:
                big_acts.insert(0, base)
        for note in notes:
            acts = day_map.setdefault(note, [])  # 静默号也占位，方便主页面逐号展示
            sec_daily.append("      %s：%s" % (note, "、".join(acts) if acts else "静默"))

    # 作品名安全取用（索引 1-based）
    def _wname(wi):
        idx = int(wi) - 1
        return work_state[idx]["name"] if 0 <= idx < len(work_state) else "作品%d" % wi

    # 板块4：小号复制排期（按用户设定：每天 1 笔，小号顺序轮换、作品循环）
    if smalls:
        order_txt = "→".join(ac["note"] for ac in smalls)
        work_order = "→".join(w["name"] for w in work_state) if work_state else "—"
        sec_copy.append("【复制设定】每天只复制 1 笔；小号按 %s 轮换；作品按 %s 循环；周日休息、不占轮次。" %
                        (order_txt, work_order))
        sec_copy.append("  某天轮到的号余额不足（或作品已满 %d 次）时，这一次按设定作废，"
                        "不会临时换号或换作品。" % copy_limit)
        sec_copy.append("")
    for ac, copies, ev, ai, eb, lu, _q in small_results:
        sec_copy.append("【%s】当前 %g 点｜本月已领登录 %d 天（方案内再领 %d 天）" %
                        (ac["note"], ac["balance"], int(ac.get("login_claimed", 0)), lu))
        sec_copy.append("  复制 %d 次 → 为大号贡献 %g 点；月末余额约 %g 点" %
                        (len(copies), ai, eb))
        my_turns = turns_by_note.get(ac["note"], {})
        done_days = {d for d, _wi in copies}
        if my_turns:
            txt = "  "
            for i, d in enumerate(sorted(my_turns)):
                wi = my_turns[d]
                mark = "" if d in done_days else "(跳过)"
                txt += "%d日→%s%s  " % (d, _wname(wi + 1), mark)
                if (i + 1) % 4 == 0:
                    sec_copy.append(txt)
                    txt = "  "
            if txt.strip():
                sec_copy.append(txt)
            if len(done_days) < len(my_turns):
                sec_copy.append("  标(跳过)的是轮到本号但当天余额不够（或作品已满）的这一次，"
                                "按设定不换号、不换作品。")
        elif not copies:
            sec_copy.append("  按设定本方案内没有轮到本号复制（小号多于可复制天数时会出现）。")
        sec_copy.append("")

    # 作品复制进度：起始次数 + 方案内新增 = 月末累计；满40次的下线需换新
    work_progress = []
    for w in work_state:
        start_cp = int(w.get("start_copies", w["copies"]))
        end_cp = int(w["copies"])
        work_progress.append({"name": w["name"], "start": start_cp,
                              "added": end_cp - start_cp, "end": end_cp,
                              "offline": (not w["active"]) or end_cp >= copy_limit})
    offline_names = [w["name"] for w in work_progress if w["offline"]]
    sec_work = []
    sec_work.append("【大号作品复制进度】（单作品累计 %d 次后须下线换新，超过后大号收不到秒点）" % copy_limit)
    for w in work_progress:
        status = "⚠已满%d次·需下线换新" % copy_limit if w["offline"] else "在售"
        sec_work.append("  · %s：起始 %d 次 + 方案内 %d 次 = 月末 %d 次｜%s" %
                        (w["name"], w["start"], w["added"], w["end"], status))
    if offline_names:
        sec_work.append("  ★ %s 将满 %d 次，请在此之前发布/上架新作品接替（发布扣 %d 点）。" %
                        ("、".join(offline_names), copy_limit,
                         int(p.get("publish_cost", DEFAULTS["publish_cost"]))))
    if work_progress and all(w["offline"] for w in work_progress):
        sec_work.append("  ★ 全部作品已满：方案已停止复制安排，请先发布新作品再重新生成方案。")
    sec_work.append("")

    # 板块5：大号与打包 + 汇总
    total_ai = sum(r[3] for r in small_results)
    total_copies = sum(len(r[1]) for r in small_results)
    sec_big.append("【%s】当前 %g 点｜本月已领登录 %d 天（方案内再领 %d 天）" %
                   (big["note"], big["balance"], int(big.get("login_claimed", 0)), big_login_used))
    sec_big.append("  小号合计复制 %d 次 → 转账收入 %g 点" % (total_copies, total_ai))
    sec_big.append("  后端每天 -%d，%d 天共 -%d" %
                   (p["backend_projects"] * p["backend_per_day"], p["plan_days"],
                    p["backend_projects"] * p["backend_per_day"] * p["plan_days"]))
    if packs:
        sec_big.append("  打包：按你的勾选，在 %s 打包 1 次，扣 %d 点。" %
                       ("、".join("%d日" % d for d in packs), p["pack_cost"]))
    else:
        sec_big.append("  本次未安排打包（平时不打包，余额自然累积/过期）。")
    if packable_days:
        sec_big.append("  可打包时机：%d日 起余额达到 %d 点，届时你可自行决定要不要打包（软件不自动扣）。" %
                       (packable_days[0], p["pack_cost"]))
    else:
        sec_big.append("  规划期内余额未再达到打包线 %d。" % p["pack_cost"])
    sec_big.append("  月末预计余额约 %g 点" % bend)
    sec_big.append("")
    sec_big.append("【汇总】小号复制 %d 次｜大号打包 %d 次｜大号月末余额约 %g 点" %
                   (total_copies, len(packs), bend))
    if p["work_count"] < 2:
        sec_big.append("提示：作品数量建议≥2，否则同一账号可能连续复制同一作品。")
    sec_big.append("说明：方案按真实日历日排布（%d月%d日～%d日）；当前余额按起始日可用计入并从起始日起算有效期；" %
                   (ctx["month"], ctx["start_day"], ctx["days_in_month"]))
    sec_big.append("      平台优先消耗快到期的秒点（先发生的先扣），到期没用掉会自然流失；到期时间按平台口径")
    sec_big.append("      「发生日+%d天 = 到期日当天 23:59 失效」显示。当前余额以起始日发生近似，真实时间以平台明细为准。" % p["expiry_days"])
    sec_big.append("      余额请填「调整好作品之后」的实际数（调整消耗的秒点已含在内，软件不再另扣）。")
    sec_big.append("      打包平时不自动做；要打包就在界面勾选，生成时只扣那一次。改了余额记得重新生成。")

    # 完整文本（兼容导出/外部调用）
    L = []
    L.append("=" * 58); L += sec_overview; L.append(""); L.append("=" * 58)
    L += sec_today; L.append("")
    L.append("【逐日行动预览】"); L += sec_daily; L.append("")
    L += sec_work
    L += sec_copy
    L.append("-" * 58); L += sec_big
    full_text = "\n".join(L)

    sections = [
        ("今日行动", "\n".join(sec_overview) + "\n\n" + "\n".join(sec_today)),
        ("逐日行动", "\n".join(sec_daily)),
        ("作品进度", "\n".join(sec_work)),
        ("复制排期", "\n".join(sec_copy)),
        ("大号与打包", "\n".join(sec_big)),
        ("全部", full_text),
    ]

    # ---- CSV 明细 ----
    rows = [["日期(号)", "账号", "备注", "动作", "变动(点)", "操作后余额"]]
    for ac, copies, ev, ai, eb, lu, _q in small_results:
        for d, action, amt, bal in ev:
            rows.append([d, "小号", ac["note"], action, round(amt, 2), round(bal, 2)])
    for d, action, amt, bal in bev:
        rows.append([d, "大号", big["note"], action, round(amt, 2), round(bal, 2)])

    # ---- 每日余额/登录曲线：按每个号每天「最后一条事件的余额」取整日终值 ----
    balance_curve = {}   # day -> {note: 日终余额}
    login_curve = {}     # day -> {note: 日终已领登录天数}
    for ac, copies, ev, ai, eb, lu, _q in small_results:
        for d, action, amt, bal in ev:
            balance_curve.setdefault(d, {})[ac["note"]] = round(bal, 2)
    for d, action, amt, bal in bev:
        balance_curve.setdefault(d, {})[big["note"]] = round(bal, 2)
    # 登录天数：按方案模拟实际领取（起始日已领 + 方案期内领的天数，封顶 login_days_cap）
    big_login_start = int(big.get("login_claimed", 0))
    for idx, ac in enumerate(small_results):
        start_lc = int(ac[0].get("login_claimed", 0))
        _fill_login_curve(login_curve, ac[0]["note"], start_lc, p, start_day, rest_days)
    _fill_login_curve(login_curve, big["note"], big_login_start, p, start_day, rest_days)

    # 作品复制曲线：{日历日: {作品名: 当日结束的累计复制次数}}，供采用方案后自动累计作品次数
    work_copy_curve = {}
    for w in work_state:
        start_cp = int(w.get("start_copies", w["copies"]))
        running = start_cp
        by_day = {}
        for d in w.get("_log", []):
            by_day[d] = by_day.get(d, 0) + 1
        for d in range(start_day, start_day + int(p["plan_days"])):
            running += by_day.get(d, 0)
            work_copy_curve.setdefault(d, {})[w["name"]] = running

    return (full_text, rows, sections, actions_by_day, balance_curve,
            login_curve, expiry_info, work_copy_curve)


def _fill_login_curve(curve, note, start_claimed, p, start_day, rest_days):
    """按方案规则填充某账号逐日「累计已领登录天数」。"""
    cap = int(p["login_days_cap"])
    left = max(0, cap - start_claimed)
    claimed = start_claimed
    for d in range(start_day, start_day + int(p["plan_days"])):
        if d not in rest_days and left > 0:
            claimed += 1
            left -= 1
        curve.setdefault(d, {})[note] = claimed


def _eval_price(accounts, p, ctx, price, works=None):
    """在给定统一定价下，用现有 simulate_small 评估各小号：返回过期浪费/复制次数/大号实收。"""
    cal = {"year": ctx["year"], "month": ctx["month"], "days": ctx["days_in_month"]}
    rest_days = ctx.get("rest_days", set())
    start_day = ctx["start_day"]
    pp = dict(p)
    pp["work_price"] = price
    waste = 0.0
    copies = 0
    income = 0.0
    smalls = [a for a in accounts if a["role"] == "small"]
    # 与正式方案同一套设定：每天 1 笔、小号顺序轮换、作品循环、周日不占轮次；
    # 作品状态跨号共享（累计次数会真实推进、满 40 次下线），避免每个号各算一遍重复计数。
    ws = _init_work_state(pp, works)
    sched = _copy_schedule(pp, start_day, rest_days, [a["note"] for a in smalls], len(ws),
                           work_names=[w["name"] for w in ws],
                           start_copy=ctx.get("last_copy"),
                           start_note=ctx.get("start_note"))
    turns_by_note = {}
    for _d, (_nt, _wi) in sched.items():
        turns_by_note.setdefault(_nt, {})[_d] = _wi
    for ac in smalls:
        cp, ev, ai, _eb, _lu, _q = simulate_small(
            ac, pp, start_day, rest_days, cal=cal, work_state=ws,
            copy_turns=turns_by_note.get(ac["note"], {}), ctx=ctx)
        copies += len(cp)
        income += ai
        for _d, act, amt, _bal in ev:
            if act == "秒点过期" and amt < 0:
                waste += -amt
    return {"waste": round(waste, 2), "copies": int(copies), "income": round(income, 2)}


def recommend_price(accounts, p, ctx=None, works=None):
    """为大号作品推荐一个统一上架秒点（方案期内固定，不中途改价）。

    综合每个小号当前秒点与即将失效批次：枚举候选定价，复用同一套 simulate_small 模拟，
    按「过期浪费最少 → 复制次数最少（不浪费前提下定价尽量高、操作尽量省）」选价。
    观察窗口覆盖有效期（至少 2 倍有效期），让「攒不够而过期」能被识别。

    返回 dict：price/waste/copies/income/current/candidates/note/ok；无小号时返回 None。
    """
    ctx = ctx or month_context()
    smalls = [a for a in accounts if a["role"] == "small"]
    if not smalls:
        return None
    expiry = max(1, int(p["expiry_days"]))
    observe = max(int(p["plan_days"]), expiry * 2, expiry + 1)
    pp = dict(p)
    pp["plan_days"] = observe

    # 候选价上限：覆盖当前余额、有效期内可得秒点、当前定价的 2 倍
    gain_cap = (p["like_gain"] * p["like_per_day"] + p["login_bonus"]) * expiry
    top = max([float(a["balance"]) for a in smalls] +
              [gain_cap, float(p["work_price"]) * 2, 200.0])
    top = int((top + 9) // 10 * 10)
    candidates = list(range(10, top + 1, 10))

    results = []
    for cand in candidates:
        r = _eval_price(accounts, pp, ctx, cand, works=works)
        r["price"] = cand
        results.append(r)

    best = min(results, key=lambda r: (r["waste"], r["copies"]))
    current_price = int(p["work_price"])
    current = _eval_price(accounts, pp, ctx, current_price, works=works)
    current["price"] = current_price

    if best["waste"] <= 0.005:
        note = ("按 %d 点上架：方案期内各号秒点可在到期前复制消耗完，无过期浪费；"
                "这是不浪费前提下复制次数最少的一档，方案期内保持不变。" % best["price"])
    else:
        note = ("所有候选定价都会有部分秒点过期；%d 点过期最少（约 %g 点），"
                "大号实收约 %g 点。方案期内保持不变。" %
                (best["price"], best["waste"], best["income"]))
    return {
        "ok": True, "price": best["price"], "waste": best["waste"],
        "copies": best["copies"], "income": best["income"],
        "current": current, "candidates": results, "note": note,
    }


# ---------- GUI ----------
# ---------- 视觉规范（仅外观，不影响任何计算）----------
C_BG = "#F4F6FA"          # 页面底色
C_SURFACE = "#FFFFFF"     # 卡片底色
C_BORDER = "#E3E8EF"      # 卡片描边
C_INK = "#172033"         # 主文字
C_MUTED = "#667085"       # 次要文字
C_PRIMARY = "#2F6BED"     # 主操作蓝
C_PRIMARY_DARK = "#2457CC"
C_NAVY = "#1B263B"        # 顶部导航
C_SUCCESS = "#0E9F6E"
C_WARN = "#B54708"
C_DANGER = "#D92D20"
FONT = "Microsoft YaHei"


def _center_window(win, parent=None, width=None, height=None):
    """把窗口居中显示。

    parent=None → 相对屏幕正中（用于主窗口）；
    parent 给定 → 相对父窗口正中（用于软件内弹出的子窗口）。
    width/height 给定则以该尺寸计算位置，否则用窗口当前实际尺寸。
    """
    try:
        win.update_idletasks()
        # 窗口还没真正映射时 winfo_width/height 只有 1，此时改用「内容需要的尺寸」，
        # 避免高 DPI / 大字体下按固定尺寸开窗把底部按钮挤出可视区。
        w = width or (win.winfo_width() if win.winfo_width() > 10 else win.winfo_reqwidth())
        h = height or (win.winfo_height() if win.winfo_height() > 10 else win.winfo_reqheight())
        if w < 10:
            w = 800
        if h < 10:
            h = 600
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        # 高于屏幕可用高度时收一点，保证标题栏和底部按钮都在屏内
        if h > sh - 80:
            h = max(420, sh - 80)
        if parent is not None:
            parent.update_idletasks()
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            x = px + (pw - w) // 2
            y = py + (ph - h) // 2
        else:
            x = (sw - w) // 2
            y = (sh - h) // 2
        x = max(0, x)
        y = max(0, y)
        win.geometry("%dx%d+%d+%d" % (w, h, x, y))
    except Exception:
        pass


class AccountRow:
    def __init__(self, parent, role, idx, note="", balance=0, login_claimed=0,
                 on_delete=None, expire_amount=0, expire_at="",
                 on_expire_change=None, on_pick_expire_date=None):
        self.role = role
        self.frame = tk.Frame(parent, bg=C_SURFACE, highlightthickness=1,
                              highlightbackground=C_BORDER)
        self.role_var = tk.StringVar(value="大号" if role == "big" else "小号%d" % idx)
        self.note_var = tk.StringVar(value=note)
        self.bal_var = tk.StringVar(value=str(balance))
        self.bal_last = float(balance or 0)   # 台账比对的余额基准（手动改余额时算差额用）
        self.login_var = tk.StringVar(value=str(login_claimed))
        # 用户手填的「最近一笔即将过期秒点」：点数 + 到期日期时间（默认 23:59）
        self.expire_amount_var = tk.StringVar(value=str(expire_amount or 0))
        initial_expire = _parse_expire_at(expire_at)
        # 只有真正没填（空/无法解析）时才给默认今天 23:59；
        # 已填的过去日期要原样保留，交给 _purge_expired_expire_fields 统一清理，
        # 否则加载时改成今天会让过期记录永远残留、且被误判成「今晚到期」。
        if initial_expire is None:
            raw = str(expire_at or "").strip()
            if raw:
                # 有值但解析不了：原样保留，purge 会清掉
                self.expire_at_var = tk.StringVar(value=raw)
            else:
                initial_expire = datetime.datetime.combine(
                    datetime.date.today(), datetime.time(23, 59))
                self.expire_at_var = tk.StringVar(
                    value=initial_expire.strftime("%Y-%m-%d %H:%M"))
        else:
            self.expire_at_var = tk.StringVar(
                value=initial_expire.strftime("%Y-%m-%d %H:%M"))
        self._last_valid_expire_at = self.expire_at_var.get()
        self.on_expire_change = on_expire_change
        self.on_pick_expire_date = on_pick_expire_date

        badge_bg, badge_fg = (("#EEF2FF", "#4338CA") if role == "big"
                              else ("#EFF6FF", "#1D4ED8"))
        tk.Label(self.frame, textvariable=self.role_var, width=7, bg=badge_bg, fg=badge_fg,
                 font=(FONT, 10, "bold"), pady=2).grid(row=0, column=0, padx=(10, 8), pady=2)
        tk.Label(self.frame, text="备注", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 9)).grid(row=0, column=1, padx=(0, 4))
        self.bal_entry = None
        ttk.Entry(self.frame, textvariable=self.note_var, width=13).grid(
            row=0, column=2, padx=(0, 14), sticky="w")
        tk.Label(self.frame, text="当前秒点", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 9)).grid(row=0, column=3, padx=(0, 4))
        self.bal_entry = ttk.Entry(self.frame, textvariable=self.bal_var, width=8)
        self.bal_entry.grid(row=0, column=4, padx=(0, 14), sticky="w")
        # 大号和小号都需要「本月已领登录天数」（两者都涉及登录奖励）
        tk.Label(self.frame, text="本月已领登录(天)", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 9)).grid(row=0, column=5, padx=(0, 4))
        ttk.Spinbox(self.frame, from_=0, to=7, textvariable=self.login_var,
                    width=4).grid(row=0, column=6, sticky="w")
        if role == "small":
            ttk.Button(self.frame, text="删除", width=6, style="Ghost.TButton",
                       command=on_delete).grid(row=0, column=7, padx=(12, 10))
        # 手动过期输入：独立子框，不撑乱第一行的列宽
        exp_frame = tk.Frame(self.frame, bg=C_SURFACE)
        exp_frame.grid(row=1, column=0, columnspan=8, padx=(10, 8), pady=(0, 4), sticky="w")
        tk.Label(exp_frame, text="即将过期秒点", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 9)).pack(side="left")
        self.expire_amount_entry = ttk.Entry(exp_frame, textvariable=self.expire_amount_var, width=8)
        self.expire_amount_entry.pack(side="left", padx=(4, 12))
        tk.Label(exp_frame, text="到期时间（默认 23:59）", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 9)).pack(side="left")
        self.expire_at_entry = ttk.Entry(exp_frame, textvariable=self.expire_at_var, width=19)
        self.expire_at_entry.pack(side="left", padx=(4, 0))
        ttk.Button(exp_frame, text="选日期", width=7,
                   command=lambda rr=self: (rr.on_pick_expire_date(rr)
                                             if rr.on_pick_expire_date else None)
                   ).pack(side="left", padx=(6, 0))
        tk.Label(exp_frame, text="例：2026-12-14 23:59", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 8)).pack(side="left", padx=(8, 0))

    def to_dict(self):
        bal = float(self.bal_var.get() or 0)
        lc = int(self.login_var.get() or 0)
        try:
            amt = max(0.0, float(self.expire_amount_var.get() or 0))
        except Exception:
            amt = 0.0
        at = str(self.expire_at_var.get() or "").strip()
        if amt > 0.004 and not at:
            at = datetime.date.today().isoformat() + " 23:59"
        return {"role": self.role, "note": self.note_var.get().strip() or self.role_var.get(),
                "balance": bal, "login_claimed": lc,
                "expire_amount": round(amt, 2), "expire_at": at,
                "expire_today": amt > 0.004}  # 兼容旧版本读取


class WorkRow:
    """大号作品一行：名称 + 累计复制次数（可手改，系统也会自动累计）。"""
    def __init__(self, parent, name="作品", copies=0, idx=1, on_delete=None):
        self.frame = tk.Frame(parent, bg=C_SURFACE, highlightthickness=1,
                              highlightbackground=C_BORDER)
        self.name_var = tk.StringVar(value=name)
        self.copies_var = tk.StringVar(value=str(copies))
        self.idx = idx
        tk.Label(self.frame, text="作品%d" % idx, bg="#EEF2FF", fg="#4338CA",
                 font=(FONT, 10, "bold"), pady=2).grid(row=0, column=0, padx=(10, 8), pady=2)
        tk.Label(self.frame, text="名称", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 9)).grid(row=0, column=1, padx=(0, 4))
        ttk.Entry(self.frame, textvariable=self.name_var, width=16).grid(
            row=0, column=2, padx=(0, 14), sticky="w")
        tk.Label(self.frame, text="累计复制(次)", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 9)).grid(row=0, column=3, padx=(0, 4))
        ttk.Spinbox(self.frame, from_=0, to=9999, textvariable=self.copies_var,
                    width=6).grid(row=0, column=4, sticky="w")
        self.status_var = tk.StringVar(value="")
        tk.Label(self.frame, textvariable=self.status_var, bg=C_SURFACE, fg=C_WARN,
                 font=(FONT, 9)).grid(row=0, column=5, padx=(12, 4), sticky="w")
        self.del_btn = ttk.Button(self.frame, text="删除", width=6, style="Ghost.TButton",
                                  command=on_delete)
        self.del_btn.grid(row=0, column=6, padx=(12, 10))

    def to_dict(self):
        try:
            cp = int(self.copies_var.get() or 0)
        except ValueError:
            cp = 0
        return {"name": self.name_var.get().strip() or "作品",
                "copies": cp, "active": cp < int(DEFAULTS["copy_limit"])}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("%s v%s" % (APP_NAME, VERSION))
        # 默认按接近全屏的大窗口打开（用户常用尺寸），但不超出屏幕可用区域
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            w = min(1300, max(940, sw - 80))
            h = min(930, max(820, sh - 120))
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2 - 20)
            self.geometry("%dx%d+%d+%d" % (w, h, x, y))
        except Exception:
            self.geometry("1300x930")
        self.minsize(940, 820)
        self.rows = []
        self.small_counter = 0
        self.work_rows = []        # 大号作品行 [{name_var, copies_var, frame}]
        self.last_rows = None
        self.pending_plan = None   # 最近生成、尚未确认采用的方案快照
        self.adopted_plan = None   # 已确认采用的方案（持久化，主页面每日展示）
        self.change_log = []       # 实际加减记录（每次推进/回退逐条记，供核对）
        self.manual_batches = []   # 快捷操作产生的大号收款批次 [{date, amount, name, note}]
        self.ledger = {}           # 秒点批次台账 {账号备注: [{id,date,amount,expire,remaining,op_id,src}]}
        self.ledger_settle_date = None  # 台账每日结算水位（到期流失 + 后端扣费，同一天只结算一次）
        self.quick_note_var = tk.StringVar(value="")  # 快捷操作当前选中的账号备注
        self.detail_group_var = tk.StringVar(value="day")   # 逐笔核对：按日期 / 按账号
        self.detail_scope_var = tk.StringVar(value="done")  # 逐笔核对：只看已发生 / 全部
        # 加减明细【四】实际流水：两级筛选（先账号，再该账号下的操作大类）
        self.detail_account_var = tk.StringVar(value="全部账号")
        self.detail_cat_var = tk.StringVar(value="全部操作")
        self.today_done_var = tk.BooleanVar(value=False)  # 今天是否已全部操作过
        self.pack_today_var = tk.BooleanVar(value=False)  # 起始日是否打包
        self.save_status_var = tk.StringVar(value="")
        self.login_settle_date = None  # 上次自动领登录奖励的日期（同一天只结算一次）
        self.login_settle_month = None  # 上次结算所属月份（YYYY-MM，跨月清零已领天数）
        self._save_job = None          # 防抖定时器
        self._binding_saves = False    # 灌数据期间暂不触发 trace 保存
        self.ctx = month_context(today_done=False)
        self._build_style()
        self._build_ui()
        self._auto_load()   # 启动自动恢复上次配置（无则用默认）
        # 按上面自适应的大窗口尺寸居中（不再用旧的固定 1000x880 覆盖）
        try:
            self.update_idletasks()
            _cur = self.geometry()
            _m = re.match(r"(\d+)x(\d+)", _cur)
            _cw = int(_m.group(1)) if _m else 1300
            _ch = int(_m.group(2)) if _m else 930
        except Exception:
            _cw, _ch = 1300, 930
        _center_window(self, parent=None, width=_cw, height=_ch)
        # 今日执行面板：每 30 秒与窗口重新获得焦点时按系统日期自动刷新
        self._today_key = datetime.date.today().isoformat()
        self._refresh_today_panel()
        # 旧版已采用的方案没有全文，启动即按快照起始数据补一份，点「查看当前方案」可立即回看
        ap = getattr(self, "adopted_plan", None)
        if ap and not ap.get("text"):
            self._ensure_plan_text(ap)
        self._void_legacy_small_backend_fees()   # 作废旧版误扣的小号后端费流水（只大号才有后端费）
        self._advance_balances()   # 启动时按方案把当前秒点推进到今天
        self._auto_login_settle(silent=True)   # 每天自动领登录奖励（未满上限的号 +100、已领 +1）
        # 上面两步会改余额（扣后端费/加登录奖励），渲染表格必须在它们之后再来一次，
        # 否则今日页余额会停留在结算前的旧值（与设置页对不上）
        self._refresh_today_panel()
        self.after(30000, self._tick_today)
        self.bind("<FocusIn>", lambda e: self._tick_today(check_only=True))
        # 关闭窗口时自动保存，用户无需手动点
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # 每次启动后台静默检查更新（不打断使用）
        self.after(300, lambda: self._check_update(manual=False))

    def _card(self, parent, title, subtitle=""):
        """统一的白色卡片容器：标题 + 可选副标题，调用方自行 pack。"""
        f = tk.Frame(parent, bg=C_SURFACE, highlightthickness=1,
                     highlightbackground=C_BORDER)
        h = tk.Frame(f, bg=C_SURFACE)
        h.pack(fill="x", padx=16, pady=(8, 4))
        tk.Label(h, text=title, bg=C_SURFACE, fg=C_INK,
                 font=(FONT, 11, "bold")).pack(side="left")
        if subtitle:
            tk.Label(h, text=subtitle, bg=C_SURFACE, fg=C_MUTED,
                     font=(FONT, 9)).pack(side="left", padx=10)
        return f

    def _build_style(self):
        self.configure(bg=C_BG)
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("TFrame", background=C_BG)
        st.configure("Bg.TFrame", background=C_BG)
        st.configure("TLabel", background=C_SURFACE, foreground=C_INK, font=(FONT, 10))
        st.configure("Bg.TLabel", background=C_BG, foreground=C_MUTED, font=(FONT, 9))
        st.configure("Muted.TLabel", background=C_SURFACE, foreground=C_MUTED, font=(FONT, 9))
        st.configure("Section.TLabel", background=C_SURFACE, foreground=C_INK,
                     font=(FONT, 10, "bold"))
        st.configure("Info.TLabel", background=C_SURFACE, foreground=C_PRIMARY,
                     font=(FONT, 10, "bold"))
        st.configure("Ok.TLabel", background=C_SURFACE, foreground=C_SUCCESS, font=(FONT, 9))
        st.configure("Warn.TLabel", background=C_SURFACE, foreground=C_WARN, font=(FONT, 9))
        st.configure("Danger.TLabel", background=C_SURFACE, foreground=C_DANGER, font=(FONT, 9))
        st.configure("TButton", font=(FONT, 10), padding=(10, 5), background=C_SURFACE,
                     foreground=C_INK, bordercolor=C_BORDER, relief="flat")
        st.map("TButton", background=[("active", "#F1F5F9"), ("pressed", "#E2E8F0")])
        st.configure("Primary.TButton", font=(FONT, 10, "bold"), padding=(16, 7),
                     background=C_PRIMARY, foreground="#FFFFFF", bordercolor=C_PRIMARY,
                     relief="flat")
        st.map("Primary.TButton", background=[("active", C_PRIMARY_DARK),
                                              ("pressed", C_PRIMARY_DARK)])
        st.configure("Ghost.TButton", font=(FONT, 9), padding=(6, 3), background="#FFF1F0",
                     foreground=C_DANGER, bordercolor="#FECACA", relief="flat")
        st.map("Ghost.TButton", background=[("active", "#FFE0DE")])
        st.map("Ghost.TButton", background=[("disabled", "#F3F4F6")],
               foreground=[("disabled", "#C0C4CC")])
        st.configure("TEntry", fieldbackground="#FFFFFF", background="#FFFFFF",
                     bordercolor=C_BORDER, foreground=C_INK, padding=(6, 4),
                     font=(FONT, 10), insertcolor=C_INK)
        st.configure("TSpinbox", fieldbackground="#FFFFFF", background="#FFFFFF",
                     bordercolor=C_BORDER, foreground=C_INK, padding=(4, 3),
                     font=(FONT, 10), arrowsize=12)
        st.configure("TCheckbutton", background=C_SURFACE, foreground=C_INK,
                     font=(FONT, 10), indicatorcolor="#FFFFFF", bordercolor=C_BORDER)
        st.map("TCheckbutton", background=[("active", C_SURFACE)])
        st.configure("TRadiobutton", background=C_SURFACE, foreground=C_INK, font=(FONT, 10))
        # Notebook 样式（今日 / 设置 两个标签页）
        st.configure("TNotebook", background=C_BG, borderwidth=0, tabmargins=(8, 6, 8, 0))
        st.configure("TNotebook.Tab", font=(FONT, 10, "bold"), padding=(18, 8),
                     background="#E9EEF6", foreground=C_MUTED)
        st.map("TNotebook.Tab",
               background=[("selected", C_SURFACE)],
               foreground=[("selected", C_INK)])

    def _header_button(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, bg="#334155", fg="#E2E8F0",
                         activebackground="#475569", activeforeground="#FFFFFF",
                         relief="flat", bd=0, padx=10, pady=4, font=(FONT, 9), cursor="hand2")

    def _scrollable(self, parent):
        """在 parent 内建一个可滚动容器，返回内容 Frame。"""
        wrap = tk.Frame(parent, bg=C_BG)
        wrap.pack(fill="both", expand=True)
        canvas = tk.Canvas(wrap, bg=C_BG, highlightthickness=0)
        vbar = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        canvas.pack(side="left", fill="both", expand=True)
        vbar.pack(side="right", fill="y")
        content = tk.Frame(canvas, bg=C_BG)
        win_id = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.configure(yscrollcommand=vbar.set)

        # 拖动窗口边框时 Configure 会高频触发；用 after_idle 合并成每帧一次，
        # 且宽度/区域未变就不重复设置，避免拖动卡顿。
        state = {"pending": False, "last_w": -1, "last_sr": None}

        def _apply():
            state["pending"] = False
            try:
                w = canvas.winfo_width()
                if w != state["last_w"]:
                    state["last_w"] = w
                    canvas.itemconfig(win_id, width=w)
                sr = canvas.bbox("all")
                if sr != state["last_sr"]:
                    state["last_sr"] = sr
                    canvas.configure(scrollregion=sr)
            except Exception:
                pass

        def _schedule(*a):
            if state["pending"]:
                return
            state["pending"] = True
            try:
                canvas.after_idle(_apply)
            except Exception:
                state["pending"] = False
                _apply()

        canvas.bind("<Configure>", _schedule)
        content.bind("<Configure>", _schedule)
        canvas.bind("<Enter>", lambda e: setattr(self, "_active_canvas", canvas))
        _schedule()
        return content

    def _on_mousewheel(self, e):
        c = getattr(self, "_active_canvas", None)
        if c is not None:
            try:
                c.yview_scroll(-1 if e.delta > 0 else 1, "units")
            except Exception:
                pass

    def _fit_wrap(self, label, reserve=6):
        """让标签的自动换行宽度跟随「所在容器」的宽度——窗口再窄文字也完整显示。

        不能只用 label 自身宽度：anchor='w' 且未 fill='x' 的标签，其宽度由换行后的
        内容决定，会陷入「越换行越窄、越窄越换行」的死循环，最后挤成一根窄条。
        这里以父容器宽度为准，并同时监听父容器的 Configure，容器变宽/变窄都跟着调。

        拖动窗口边框时 Configure 会高频触发。这里用 after_idle 合并到每帧一次，
        并且 wraplength 未变化就不重复 configure（configure 会改几何、再触发
        Configure），切断「Configure→configure→Configure」级联，避免拖动卡顿。
        """
        state = {"pending": False, "last": None}

        def _apply():
            state["pending"] = False
            try:
                parent = label.master
                pw = parent.winfo_width() if parent is not None else 0
                own = label.winfo_width()
                base = max(pw, own)   # 父容器宽度优先；自身若已撑满则相同
                if base > 40:
                    want = max(80, int(base - reserve))
                    if want != state["last"]:
                        state["last"] = want
                        label.configure(wraplength=want)
            except Exception:
                pass

        def _schedule(*a):
            if state["pending"]:
                return
            state["pending"] = True
            try:
                label.after_idle(_apply)
            except Exception:
                state["pending"] = False
                _apply()

        label.bind("<Configure>", _schedule)
        try:
            label.master.bind("<Configure>", _schedule)
        except Exception:
            pass
        _schedule()
        return label

    def _fit_grid_wrap(self, label, reserve=4):
        """grid 单元格内的换行：label 用 sticky='ew' 撑满单元格后，
        自身宽度即列宽（列宽由 grid 分配、并有 minsize 兜底，不由内容决定），
        按它设 wraplength 稳定、不会陷入越换越窄的循环。"""
        state = {"pending": False, "last": None}

        def _apply():
            state["pending"] = False
            try:
                w = label.winfo_width()
                if w > 60:
                    want = max(60, int(w - reserve))
                    if want != state["last"]:
                        state["last"] = want
                        label.configure(wraplength=want)
            except Exception:
                pass

        def _schedule(*a):
            if state["pending"]:
                return
            state["pending"] = True
            try:
                label.after_idle(_apply)
            except Exception:
                state["pending"] = False
                _apply()

        label.bind("<Configure>", _schedule)
        _schedule()
        return label

    def _metric_card(self, parent, col, title, var, color, command=None):
        card = tk.Frame(parent, bg=C_SURFACE, highlightthickness=1,
                        highlightbackground=C_BORDER)
        card.grid(row=0, column=col, sticky="nsew",
                  padx=(0 if col == 0 else 8, 0))
        title_label = tk.Label(card, text=title, bg=C_SURFACE, fg=C_MUTED,
                               font=(FONT, 9), anchor="w")
        title_label.pack(fill="x", padx=12, pady=(10, 0))
        value_label = tk.Label(card, textvariable=var, bg=C_SURFACE, fg=color,
                               font=(FONT, 11, "bold"), anchor="w",
                               wraplength=190, justify="left")
        value_label.pack(fill="x", padx=12, pady=(2, 10))
        if command is not None:
            for widget in (card, title_label, value_label):
                widget.bind("<Button-1>", lambda e: command())
            card.configure(cursor="hand2")
            title_label.configure(cursor="hand2")
            value_label.configure(cursor="hand2")
        return card

    def _soon_expire(self, notes=None, today=None, within=3):
        """统一的「最近 within 天内到期」数据源（快到期卡片/方案/提示共用）。

        合并两个来源，按账号去重：
          1) 台账里 within 天内到期、remaining>0 的非 migrate 真实批次
             （登录奖励、快捷操作、手工补记产生，反映真实扣减池）；
          2) 设置页手填的「即将过期秒点 + 到期时间」（用户看得见、能直接改，权威）。

        台账的 migrate 期初批次就是由手填字段生成的，跳过以免与手填字段重复计数。
        这样：用户一填字段，卡片立刻提醒；真实流水批次快到期也不会漏。
        返回结构与 soon_expire_batches 一致。
        """
        today = today or datetime.date.today()
        if notes is None:
            notes = [(r.note_var.get().strip() or r.role_var.get())
                     for r in getattr(self, "rows", [])]
        note_set = set(n for n in (notes or []) if n)
        by_note = {}

        # 当前余额映射（v1.25.13）：即将过期秒点不可能超过账号可用余额。
        # "只扣不加"模式下，登录奖励/点赞只建"到期计划批次"、余额不自动增加，
        # 日积月累台账待过期池会虚高（实测余额260、3天内到期却累计280）。
        # 这里取每个号的实时余额，最后统一把快到期点数裁剪到余额上限。
        bal_map = {}
        for r in getattr(self, "rows", []):
            nk = r.note_var.get().strip() or r.role_var.get()
            if not nk:
                continue
            try:
                bal_map[nk] = float(r.bal_var.get() or 0)
            except (TypeError, ValueError, AttributeError):
                bal_map[nk] = None

        # 来源1：台账里非 migrate 的真实批次
        for note in note_set:
            picked = []
            total = 0.0
            soonest = None
            for b in (getattr(self, "ledger", {}) or {}).get(note, []):
                if b.get("src") == "migrate":
                    continue   # 与手填字段重复，跳过
                ed = _expire_date(b.get("expire"))
                if ed is None:
                    continue
                left = (ed - today).days
                if left < 0 or left >= within:
                    continue
                amt = float(b.get("remaining", 0) or 0)
                if amt <= 0.004:
                    continue
                picked.append({"expire": b["expire"], "amount": round(amt, 2),
                               "left": left, "src": b.get("src", "")})
                total += amt
                if soonest is None or left < soonest:
                    soonest = left
            if picked and total > 0.004:
                by_note[note] = {"note": note, "total": round(total, 2),
                                 "soonest": soonest, "batches": picked}

        # 来源2：设置页手填字段（权威，覆盖同账号 migrate 表示）
        for r in getattr(self, "rows", []):
            note = r.note_var.get().strip() or r.role_var.get()
            if not note or note not in note_set:
                continue
            try:
                amt = max(0.0, float(r.expire_amount_var.get() or 0))
            except (TypeError, ValueError):
                amt = 0.0
            if amt <= 0.004:
                continue
            exp = _parse_expire_at(r.expire_at_var.get())
            if exp is None:
                continue
            left = (exp.date() - today).days
            if left < 0 or left >= within:
                continue
            ent = by_note.setdefault(note, {"note": note, "total": 0.0,
                                            "soonest": left, "batches": []})
            ent["batches"].append({"expire": exp.strftime("%Y-%m-%d %H:%M"),
                                   "amount": round(amt, 2), "left": left,
                                   "src": "manual"})
            ent["total"] = round(ent["total"] + amt, 2)
            if ent["soonest"] is None or left < ent["soonest"]:
                ent["soonest"] = left

        # 关键约束（v1.25.13）：一个号最多只能过期它当前拥有的秒点。
        # 台账待过期池因"只扣不加"会虚高，这里按到期先后裁剪到余额上限，
        # 让卡片/今日提醒/方案的数字与「可用余额」自洽，不再出现
        # 「余额260却显示过期280」这种不可能的情况。
        for note, ent in by_note.items():
            bal = bal_map.get(note)
            if bal is None or ent["total"] <= bal + 0.004:
                continue
            cap = max(0.0, bal)
            kept = []
            acc = 0.0
            for b in sorted(ent["batches"], key=lambda x: (x["left"], x["expire"])):
                if acc >= cap - 0.004:
                    break
                take = round(min(b["amount"], cap - acc), 2)
                if take <= 0.004:
                    continue
                nb = dict(b)
                nb["amount"] = take
                kept.append(nb)
                acc = round(acc + take, 2)
            ent["batches"] = kept
            ent["total"] = round(acc, 2)
            if kept:
                ent["soonest"] = min(b["left"] for b in kept)

        out = [v for v in by_note.values() if v["total"] > 0.004]
        # 最近一天到期点数（v1.25.14）：只统计最早到期那天的批次，
        # 供卡片按「只看一天」口径显示，不再把3天内陆续到期的都加起来。
        for v in out:
            v["day_total"] = round(sum(b["amount"] for b in v["batches"]
                                       if b["left"] == v["soonest"]), 2)
        out.sort(key=lambda x: (x["soonest"], x["note"]))
        return out

    def _refresh_metrics(self):
        """4 个指标卡（真实记账口径）：今日净变动 / 3天内到期优先用 / 打包机会 / 风险。"""
        if not hasattr(self, "metric_delta_var"):
            return
        today = datetime.date.today()
        plan = getattr(self, "adopted_plan", None)

        # 今日净变动：自动扣除 + 手点快捷操作 + 登录奖励（不含手动改余额/一次性修正）
        delta = self._today_real_delta()
        self.metric_delta_var.set("%+g 点" % round(delta, 2) if abs(delta) > 0.004 else "0 点")

        # 3天内到期：显示「最近三天有秒点要过期的账号」，提醒优先用这些号，别浪费
        all_notes = [r.note_var.get().strip() or r.role_var.get()
                     for r in getattr(self, "rows", [])]
        soon = self._soon_expire(all_notes, today=today, within=3)
        # 只显示最近一天到期的一个账号（v1.25.14）：只看「最早到期那天」实际要过期的秒点，
        # 不把3天内陆续到期的加起来。先按到期天数升序（越快越优先），
        # 同一天有多个号时按那天到期秒点数降序取最多的那个。
        pick = min(soon, key=lambda s: (s["soonest"], -s.get("day_total", 0))) if soon else None
        self._metric_soon = [pick] if pick else []
        if pick:
            role_by_note = {r.note_var.get().strip() or r.role_var.get(): r.role
                            for r in getattr(self, "rows", [])}
            when = ("今晚" if pick["soonest"] == 0 else
                    "明天" if pick["soonest"] == 1 else "%d天后" % pick["soonest"])
            action = "大号：优先打包、升级项目" if role_by_note.get(pick["note"]) == "big" else "小号：优先复制"
            day_amt = pick.get("day_total", pick["total"])
            self.metric_expire_var.set("%s %g点(%s到期)\n%s\n点卡片切到该账号" % (
                pick["note"], day_amt, when, action))
        else:
            self.metric_expire_var.set("3天内无到期")

        # 打包机会：有已采用方案时按方案曲线预测可达日；没有方案则按当前余额判断
        big_note = next((r.note_var.get().strip() for r in getattr(self, "rows", [])
                         if getattr(r, "role", "") == "big"), None)
        try:
            pack_cost = float(self.param_vars["pack_cost"].get() or 0)
        except Exception:
            pack_cost = 0.0
        pack_day = None
        bmap = (plan or {}).get("balance_curve") or {}
        curday = None
        try:
            curday = self._current_plan_day(plan)
        except Exception:
            pass
        if plan and big_note and pack_cost > 0 and bmap:
            m = int(plan.get("month", today.month))
            for d in sorted(bmap, key=lambda x: int(x)):
                if curday is not None and int(d) < int(curday):
                    continue
                try:
                    if float((bmap[d] or {})[big_note]) >= pack_cost:
                        pack_day = int(d)
                        break
                except Exception:
                    continue
            if pack_day:
                self.metric_pack_var.set("%d月%d日 可达(预测)" % (m, pack_day))
            else:
                self.metric_pack_var.set("规划期内未达线(预测)")
        elif big_note and pack_cost > 0:
            big_row = next((r for r in getattr(self, "rows", []) if r.role == "big"), None)
            try:
                bal = float(big_row.bal_var.get() or 0)
            except Exception:
                bal = 0.0
            if bal >= pack_cost:
                self.metric_pack_var.set("当前余额已够")
            else:
                self.metric_pack_var.set("还差 %g 点" % round(pack_cost - bal, 2))
        else:
            self.metric_pack_var.set("—")

        # 风险：负余额
        negs = self._negative_notes() if hasattr(self, "_negative_notes") else []
        self.metric_risk_var.set(("⚠ %d 个号负余额" % len(negs)) if negs else "正常")

    def _select_next_priority_account(self):
        """点快到期卡片：按到期先后切到下一个优先账号，并给出对应操作提醒。"""
        soon = list(getattr(self, "_metric_soon", []) or [])
        if not soon:
            return
        current = self.quick_note_var.get()
        notes = [s["note"] for s in soon]
        idx = notes.index(current) + 1 if current in notes else 0
        idx %= len(notes)
        note = notes[idx]
        row = self._find_row_by_note(note)
        self._select_quick_account(note)
        if row is not None and row.role == "big":
            msg = "优先提醒：%s 有秒点即将到期（大号），请优先打包、升级项目。" % note
        else:
            msg = "优先提醒：%s 有秒点即将到期（小号），请优先复制消耗。" % note
        self._refresh_quick_hint(msg)
        self.nb.select(0)

    def _build_ui(self):
        # ===== 顶部导航 =====
        head = tk.Frame(self, bg=C_NAVY, height=58)
        head.pack(fill="x")
        head.pack_propagate(False)
        left = tk.Frame(head, bg=C_NAVY)
        left.pack(side="left", padx=(18, 0))
        tk.Label(left, text="秒点规划器", bg=C_NAVY, fg="#FFFFFF",
                 font=(FONT, 15, "bold")).pack(anchor="w")
        tk.Label(left, text="点赞 · 复制 · 打包，一眼看清每天怎么操作", bg=C_NAVY,
                 fg="#9FB3CC", font=(FONT, 9)).pack(anchor="w")
        right = tk.Frame(head, bg=C_NAVY)
        right.pack(side="right", padx=(0, 14))
        tk.Label(right, text="当前版本 v%s" % APP_VERSION, bg=C_NAVY, fg="#9FB3CC",
                 font=(FONT, 9)).pack(side="left", padx=(0, 10))
        self.update_entry = self._header_button(right, "检查更新", self._open_update_window)
        self.update_entry.pack(side="left", padx=(0, 6))
        self.update_win = None
        self.update_view = {"status": "尚未检查", "color": C_MUTED, "latest": "尚未检查",
                            "source": "—", "notes": "", "check": True,
                            "now": False, "skip": False, "later": False}

        # ===== 固定操作条：主操作永远可见，不用滚动找按钮 =====
        bar = tk.Frame(self, bg=C_SURFACE, highlightthickness=1,
                       highlightbackground=C_BORDER)
        bar.pack(fill="x")
        bar_in = tk.Frame(bar, bg=C_SURFACE)
        bar_in.pack(fill="x", padx=16, pady=10)
        bar_left = tk.Frame(bar_in, bg=C_SURFACE)
        bar_left.pack(side="left", fill="x", expand=True)
        self.date_var = tk.StringVar()
        self.rest_var = tk.StringVar()
        ttk.Label(bar_left, textvariable=self.date_var, style="Section.TLabel",
                  anchor="w").pack(fill="x")
        ttk.Label(bar_left, textvariable=self.rest_var, style="Warn.TLabel",
                  anchor="w").pack(fill="x", pady=(2, 0))
        ttk.Button(bar_in, text="一键生成并采用", style="Primary.TButton",
                   command=self.on_quick_adopt).pack(side="right")
        ttk.Button(bar_in, text="查看加减明细",
                   command=self.on_view_changes).pack(side="right", padx=8)
        ttk.Button(bar_in, text="查看当前方案",
                   command=self.on_view_current).pack(side="right", padx=(0, 8))

        # ===== Notebook：今日 / 设置，分离高频与低频 =====
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=10)
        self.nb = nb
        tab_today = tk.Frame(nb, bg=C_BG)
        tab_setup = tk.Frame(nb, bg=C_BG)
        nb.add(tab_today, text="  今日  ")
        nb.add(tab_setup, text="  设置  ")
        # 切回「今日」页时重绘：设置页改过的余额/备注能立即同步到今日表格
        nb.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self._active_canvas = None
        self.bind_all("<MouseWheel>", self._on_mousewheel)

        # ---------- 今日 tab ----------
        tc = self._scrollable(tab_today)

        # 指标卡：替代原来的一眼速览长文本
        metrics = tk.Frame(tc, bg=C_BG)
        metrics.pack(fill="x", pady=(8, 8))
        for i in range(4):
            metrics.columnconfigure(i, weight=1, uniform="m")
        self.metric_delta_var = tk.StringVar(value="—")
        self.metric_expire_var = tk.StringVar(value="—")
        self.metric_pack_var = tk.StringVar(value="—")
        self.metric_risk_var = tk.StringVar(value="—")
        self._metric_card(metrics, 0, "今日净变动", self.metric_delta_var, C_PRIMARY)
        self._metric_card(metrics, 1, "3天内到期·优先用", self.metric_expire_var, C_WARN,
                          command=self._select_next_priority_account)
        self._metric_card(metrics, 2, "打包机会", self.metric_pack_var, C_SUCCESS)
        self._metric_card(metrics, 3, "风险", self.metric_risk_var, C_DANGER)

        # 今日执行 + 快捷操作 并排
        duo = tk.Frame(tc, bg=C_BG)
        duo.pack(fill="x")
        duo.columnconfigure(0, weight=3)
        duo.columnconfigure(1, weight=2)
        self.today_frame = self._card(duo, "今日执行", "点账号名可切换右侧操作账号")
        self.today_frame.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        self.today_date_var = tk.StringVar()
        inner = tk.Frame(self.today_frame, bg=C_SURFACE)
        inner.pack(fill="x", padx=16, pady=(0, 12))
        self._fit_wrap(ttk.Label(inner, textvariable=self.today_date_var,
                                 style="Section.TLabel")).pack(fill="x")
        self.today_lines = tk.Frame(inner, bg=C_SURFACE)
        self.today_lines.pack(fill="x", pady=(6, 0))
        # 列宽：动作列可换行让位，数字列给足最小宽度，避免「240 点」被裁成「0 点」
        self.today_lines.columnconfigure(1, weight=3)
        self.today_lines.columnconfigure(3, weight=1)
        self.balance_sync_var = tk.StringVar()
        self._fit_wrap(ttk.Label(inner, textvariable=self.balance_sync_var,
                                 style="Ok.TLabel", justify="left")).pack(fill="x",
                                                                         pady=(6, 0))

        # 快捷操作（右侧）：选账号 → 一键记一笔实际发生的操作（带7天过期）
        qbox = self._card(duo, "快捷操作", "实际做了什么就点一下")
        qbox.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=(0, 8))
        qrow = tk.Frame(qbox, bg=C_SURFACE)
        qrow.pack(fill="x", padx=16, pady=(0, 6))
        ttk.Label(qrow, text="账号", style="Muted.TLabel").pack(side="left")
        self.quick_combo = ttk.Combobox(qrow, textvariable=self.quick_note_var,
                                        state="readonly", width=12)
        self.quick_combo.pack(side="left", padx=(4, 0))
        self.quick_combo.bind("<<ComboboxSelected>>", lambda e: self._refresh_work_combo())
        qbtns = tk.Frame(qbox, bg=C_SURFACE)
        qbtns.pack(fill="x", padx=16, pady=(0, 6))
        # 两列网格：每列给足宽度，长文字（如「已打包（-打包消耗）」）完整显示不被裁；
        # 三列均分时列宽不够会把按钮文字尾部截掉。
        qbtns.columnconfigure((0, 1), weight=1, uniform="qb")
        self.publish_btn = ttk.Button(qbtns, text="发布应用（-20）",
                                      command=self.on_publish_app)
        self.publish_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 4))
        self.pack_btn = ttk.Button(qbtns, text="已打包（-打包消耗）",
                                   command=self.on_quick_pack)
        self.pack_btn.grid(row=0, column=1, sticky="ew", pady=(0, 4))
        self.like_btn = ttk.Button(qbtns, text="已点赞20次",
                                   command=self.on_quick_like)
        self.like_btn.grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=(0, 4))
        self.copy_btn = ttk.Button(qbtns, text="已复制作品",
                                   command=self.on_quick_copy)
        self.copy_btn.grid(row=1, column=1, sticky="ew", pady=(0, 4))
        self.undo_btn = ttk.Button(qbtns, text="↩ 撤回今天的记录",
                                   command=self.on_undo_quick)
        self.undo_btn.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.manual_adjust_btn = ttk.Button(
            qbtns, text="手工补记（+/-秒点）", command=self._open_manual_adjust)
        self.manual_adjust_btn.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        qhint = tk.Frame(qbox, bg=C_SURFACE)
        qhint.pack(fill="x", padx=16, pady=(0, 10))
        # 上次复制记一笔：哪个号复制了大号哪个作品（跨天保留、撤回后自动回退）
        self.last_copy_var = tk.StringVar(value="")
        self._fit_wrap(ttk.Label(qhint, textvariable=self.last_copy_var,
                                 style="Info.TLabel", justify="left")).pack(
            fill="x", anchor="w")
        self.per_copy_var = tk.StringVar(value="")
        self._fit_wrap(ttk.Label(qhint, textvariable=self.per_copy_var,
                                 style="Muted.TLabel", justify="left")).pack(
            fill="x", anchor="w", pady=(2, 0))
        # 当前账号的秒点增减明细（逐笔：时间 / 原因 / 增减点数）
        self.acct_flow_var = tk.StringVar(value="")
        self.acct_flow_label = ttk.Label(qhint, textvariable=self.acct_flow_var,
                                         style="Muted.TLabel", justify="left")
        self._fit_wrap(self.acct_flow_label).pack(fill="x", anchor="w", pady=(6, 0))
        self.quick_hint_var = tk.StringVar(value="")
        self._fit_wrap(ttk.Label(qhint, textvariable=self.quick_hint_var,
                                 style="Muted.TLabel", justify="left")).pack(
            fill="x", anchor="w", pady=(6, 0))

        # 次级操作行
        sub = tk.Frame(tc, bg=C_BG)
        sub.pack(fill="x", pady=(4, 4))
        ttk.Button(sub, text="生成方案（先看再采用）",
                   command=self.on_generate).pack(side="left")
        ttk.Button(sub, text="作品上架推荐",
                   command=self.on_price_recommend).pack(side="left", padx=8)
        ttk.Button(sub, text="导出明细CSV",
                   command=self.on_export).pack(side="left")
        ttk.Label(sub, textvariable=self.save_status_var,
                  style="Bg.TLabel").pack(side="right")

        # 方案引导条：生成后使用，采用方案后自动隐藏
        self.plan_tip = tk.Frame(tc, bg="#EEF4FF", highlightthickness=1,
                                 highlightbackground="#D5E3FF")
        self.plan_tip.pack(fill="x")
        self._fit_wrap(tk.Label(self.plan_tip,
                 text="最省事：点「一键生成并采用」。想看细项不用重新生成——点「查看当前方案」回看全文，点「查看加减明细」逐笔核对。",
                 bg="#EEF4FF", fg="#475467", font=(FONT, 9),
                 justify="left")).pack(fill="x", padx=12, pady=6)

        # ---------- 设置 tab ----------
        sc = self._scrollable(tab_setup)

        # 执行状态（生成前确认）
        sw = self._card(sc, "执行状态", "生成前确认")
        sw.pack(fill="x", pady=(8, 8))
        srow = tk.Frame(sw, bg=C_SURFACE)
        srow.pack(fill="x", padx=16, pady=(0, 8))
        tk.Checkbutton(srow, text="今天已全部操作过（方案从明天排起）",
                       variable=self.today_done_var, wraplength=520, justify="left",
                       bg=C_SURFACE, fg=C_INK, activebackground=C_SURFACE,
                       selectcolor="#FFFFFF", font=(FONT, 10), anchor="w",
                       command=self._on_switch_changed).pack(anchor="w", pady=2)
        tk.Checkbutton(srow, text="今天我要打包（仅起始日打包一次）",
                       variable=self.pack_today_var, wraplength=520, justify="left",
                       bg=C_SURFACE, fg=C_INK, activebackground=C_SURFACE,
                       selectcolor="#FFFFFF", font=(FONT, 10), anchor="w",
                       command=self._on_switch_changed).pack(anchor="w", pady=2)

        # 账号
        acc_box = self._card(sc, "账号", "可增删小号、改备注与当前秒点")
        acc_box.pack(fill="x", pady=(0, 8))
        holder = tk.Frame(acc_box, bg=C_SURFACE)
        holder.pack(fill="x", padx=16, pady=(0, 8))
        self.acc_list = tk.Frame(holder, bg=C_SURFACE)
        self.acc_list.pack(fill="x")
        btn_bar = tk.Frame(holder, bg=C_SURFACE)
        btn_bar.pack(fill="x", pady=(8, 0))
        ttk.Button(btn_bar, text="＋ 添加小号", command=self.add_small).pack(side="left")
        ttk.Button(btn_bar, text="重置为 1大3小",
                   command=self._load_defaults).pack(side="left", padx=8)
        # 每日自动领登录奖励：勾选后每天首次打开，未满上限的号自动 +登录奖励、已领天数 +1
        auto_bar = tk.Frame(holder, bg=C_SURFACE)
        auto_bar.pack(fill="x", pady=(6, 0))
        self.auto_login_var = tk.BooleanVar(value=True)
        tk.Checkbutton(auto_bar, text="每天自动领登录奖励（未满上限的号自动 +登录奖励、已领天数 +1）",
                       variable=self.auto_login_var, command=self._on_toggle_auto_login,
                       bg=C_SURFACE, fg=C_MUTED, activebackground=C_SURFACE,
                       selectcolor="#FFFFFF", font=(FONT, 9), anchor="w",
                       justify="left").pack(side="left")
        self.login_auto_var = tk.StringVar(value="")
        tk.Label(auto_bar, textvariable=self.login_auto_var, bg=C_SURFACE, fg=C_SUCCESS,
                 font=(FONT, 9)).pack(side="left", padx=10)

        # 大号作品：名称 + 累计复制次数（满40需下线换新）
        wbox = self._card(sc, "大号作品", "满40次须下线换新；系统按方案自动累计")
        wbox.pack(fill="x", pady=(0, 8))
        wholder = tk.Frame(wbox, bg=C_SURFACE)
        wholder.pack(fill="x", padx=16, pady=(0, 8))
        self.work_list = tk.Frame(wholder, bg=C_SURFACE)
        self.work_list.pack(fill="x")
        self.work_tip_var = tk.StringVar(value="")
        ttk.Label(wholder, textvariable=self.work_tip_var, style="Warn.TLabel",
                  wraplength=920, justify="left").pack(anchor="w", pady=(6, 0))
        wbar = tk.Frame(wholder, bg=C_SURFACE)
        wbar.pack(fill="x", pady=(8, 0))
        ttk.Button(wbar, text="＋ 添加作品", command=self.add_work).pack(side="left")
        self.work_auto_var = tk.StringVar(value="")
        ttk.Label(wbar, textvariable=self.work_auto_var, style="Ok.TLabel",
                  wraplength=680, justify="left").pack(side="left", padx=12)

        # 规则参数
        par_box = self._card(sc, "规则参数", "按实际使用情况调整，改动自动保存")
        par_box.pack(fill="x", pady=(0, 8))
        grid = tk.Frame(par_box, bg=C_SURFACE)
        grid.pack(fill="x", padx=16, pady=(0, 10))
        self.param_vars = {}
        for i, (key, label) in enumerate(PARAM_LABELS):
            r, c = divmod(i, 3)
            cell = tk.Frame(grid, bg=C_SURFACE)
            cell.grid(row=r, column=c, padx=(0, 16), pady=3, sticky="w")
            ttk.Label(cell, text=label, width=16, style="Muted.TLabel").pack(side="left")
            v = tk.StringVar()
            ent = ttk.Entry(cell, textvariable=v, width=7)
            if key == "plan_days":
                ent.configure(state="readonly")  # 规划天数自动取当月，禁止手改
            else:
                v.trace_add("write", self._schedule_save)  # 参数改动也即时保存
            ent.pack(side="left")
            self.param_vars[key] = v
        for c in range(3):
            grid.columnconfigure(c, weight=1)

        # 秒点批次（实时）：每个号的秒点获得日与到期日一目了然
        bcard = self._card(sc, "秒点批次", "收入记一笔就有一批；到期没用掉会自动扣掉")
        bcard.pack(fill="x", pady=(0, 8))
        bcard_row = tk.Frame(bcard, bg=C_SURFACE)
        bcard_row.pack(fill="x", padx=16, pady=(0, 10))
        self.batch_var = tk.StringVar(value="")
        ttk.Label(bcard_row, textvariable=self.batch_var, style="Info.TLabel",
                  wraplength=780, justify="left").pack(anchor="w")

    # ---- 日期栏刷新 ----
    def _refresh_date_bar(self):
        self.ctx = month_context(today_done=self.today_done_var.get())
        c = self.ctx
        start_txt = "明天" if c["today_done"] else "今天"
        self.date_var.set(
            "当前日期：%d年%d月%d日 %s ｜ 本月共 %d 天 ｜ 方案从%s(%d月%d日)排到月末，共 %d 天"
            % (c["today_year"], c["today_month"], c["today"], c["today_weekday"],
               c["today_days_in_month"], start_txt, c["month"], c["start_day"], c["plan_days"]))
        if c["rest_days"]:
            rest_txt = "、".join("%d日" % d for d in sorted(c["rest_days"]))
            self.rest_var.set("★ 周日（%s）零收入、后端照扣；方案已自动扣除这些天" % rest_txt)
        else:
            self.rest_var.set("")
        # 规划天数同步显示
        if hasattr(self, "param_vars") and "plan_days" in self.param_vars:
            self.param_vars["plan_days"].set(str(c["plan_days"]))

    def _refresh_overview(self):
        """一眼速览（真实记账口径）：今日实际净变动、近期到期、打包参考、负余额、批次明细。"""
        if not hasattr(self, "batch_var"):
            return
        self._refresh_metrics()   # 同步刷新顶部 4 个指标卡
        today = datetime.date.today()
        plan = getattr(self, "adopted_plan", None)

        parts = []
        # 方案进度（方案只作每日操作提醒，余额以真实台账为准）
        if plan:
            try:
                y, m = int(plan["year"]), int(plan["month"])
                ps, pe = int(plan["start_day"]), int(plan["end_day"])
                curday = self._current_plan_day(plan)
                if curday is None or curday < ps:
                    parts.append("方案（仅提醒用）：%d月%d日～%d日（尚未开始）" % (m, ps, pe))
                elif curday > pe:
                    parts.append("方案（仅提醒用）：%d月%d日～%d日（已结束，可重新生成）" % (m, ps, pe))
                else:
                    parts.append("方案（仅提醒用）：%d月%d日～%d日，今日第 %d/%d 天"
                                 % (m, ps, pe, curday, pe))
            except Exception:
                pass

        # 今日实际净变动（自动扣除 + 手点快捷操作 + 登录奖励，不含手动改余额）
        delta = self._today_real_delta()
        parts.append("今日实际净变动 %+g 点" % round(delta, 2) if abs(delta) > 0.004
                     else "今日实际净变动 0 点")

        # 3 天内到期：从真实批次台账统计，提醒优先用这些号（没用掉会流失）
        all_notes = [r.note_var.get().strip() or r.role_var.get()
                     for r in getattr(self, "rows", [])]
        soon = self._soon_expire(all_notes, today=today, within=3)
        if soon:
            bits = []
            for s in soon:
                when = ("今天" if s["soonest"] == 0 else
                        "明天" if s["soonest"] == 1 else "%d天后" % s["soonest"])
                bits.append("%s %g点(%s)" % (s["note"], s["total"], when))
            parts.append("★ 优先用这些号（3天内到期）：" + "；".join(bits))
        else:
            parts.append("3天内无秒点到期")

        # 打包参考：当前大号余额 vs 打包线（软件不自动扣，打包后可点快捷操作记一笔）
        big_note = None
        big_row = None
        for r in getattr(self, "rows", []):
            if getattr(r, "role", "") == "big":
                big_note = r.note_var.get().strip() or r.role_var.get()
                big_row = r
                break
        pack_cost = 0.0
        try:
            pack_cost = float(self.param_vars["pack_cost"].get() or 0)
        except Exception:
            pack_cost = 0.0
        if big_row is not None and pack_cost > 0:
            try:
                bal = float(big_row.bal_var.get() or 0)
            except ValueError:
                bal = 0.0
            if bal >= pack_cost:
                parts.append("打包：%s 当前 %g 点，已达打包线 %g（打包后记得记一笔）"
                             % (big_note, bal, pack_cost))
            else:
                parts.append("打包：%s 距打包线 %g 还差 %g 点"
                             % (big_note, pack_cost, round(pack_cost - bal, 2)))

        # 负余额告警
        negs = []
        for r in getattr(self, "rows", []):
            try:
                bal = float(r.bal_var.get() or 0)
            except ValueError:
                bal = 0.0
            if bal < 0:
                negs.append("%s %g" % (r.note_var.get().strip() or r.role_var.get(), bal))
        if negs:
            parts.append("⚠ 负余额（大号后端扣费所致）：" + "、".join(negs))

        # 设置页「秒点批次」明细：每个号仍有效的批次（获得日→到期日→剩余）
        lines = []
        for r in getattr(self, "rows", []):
            note = r.note_var.get().strip()
            if not note:
                continue
            acts = self._ledger_active(note)
            if acts:
                bits = "；".join("%s获得→%s到期 剩%g点"
                                 % (b.get("date", "?")[5:], b.get("expire", "?")[5:],
                                    float(b.get("remaining", 0) or 0))
                                 for b in acts[:6])
                if len(acts) > 6:
                    bits += "（等%d批）" % len(acts)
                lines.append("%s：%s" % (note, bits))
            else:
                lines.append("%s：暂无有效批次（余额可能全部已用掉/过期/为欠费）" % note)
        self.batch_var.set("\n".join(lines) if lines else "还没有账号。")

    # ---- 今日执行面板：按系统日期每天自动更新 ----
    def _tick_today(self, check_only=False):
        key = datetime.date.today().isoformat()
        if key != getattr(self, "_today_key", None):
            self._today_key = key
            self._refresh_date_bar()   # 跨天同步刷新日期栏，避免一直显示昨天
            self._advance_balances()   # 跨天自动推进当前秒点
            self._auto_login_settle()  # 跨天自动领登录奖励（+登录奖励、已领天数 +1）
        self._refresh_overview()   # 参数/余额手改后回到窗口即可看到最新速览
        # 余额列是静态 Label，定时重绘一次，保证今日页与设置页余额始终一致
        # （放在结算之后，跨天时也能拿到扣费/领奖后的最新余额）
        try:
            self._refresh_today_panel()
        except Exception:
            pass
        if not check_only:
            self.after(30000, self._tick_today)

    def _today_panel_fingerprint(self):
        """今日页显示内容的快照；内容没变就不重建控件，避免定时刷新时画面抽搐。"""
        now = datetime.date.today()
        plan = getattr(self, "adopted_plan", None)
        fp = [now.isoformat(), "no-plan"]
        if plan:
            try:
                pstart = datetime.date(int(plan["year"]), int(plan["month"]), int(plan["start_day"]))
                pend = datetime.date(int(plan["year"]), int(plan["month"]), int(plan["end_day"]))
                actions = plan.get("actions", {})
                if now < pstart:
                    fp = [now.isoformat(), "before", pstart.isoformat()]
                elif now > pend:
                    fp = [now.isoformat(), "after", pend.isoformat()]
                else:
                    all_notes = [r.note_var.get().strip() or r.role_var.get()
                                 for r in getattr(self, "rows", [])]
                    soon = self._soon_expire(all_notes, today=now, within=3)
                    exp_sig = tuple((s["note"], s["total"], s["soonest"]) for s in soon)
                    daily = []
                    for r in getattr(self, "rows", []):
                        note = r.note_var.get().strip() or r.role_var.get()
                        try:
                            bal = float(r.bal_var.get() or 0)
                        except ValueError:
                            bal = 0.0
                        daily.append((note, repr(actions.get(str(now.day), {})),
                                      round(self._today_real_delta(note), 2), round(bal, 2),
                                      note == self.quick_note_var.get()))
                    fp = [now.isoformat(), "active", pstart.isoformat(), pend.isoformat(),
                          exp_sig, tuple(daily)]
            except Exception:
                fp = [now.isoformat(), "bad-plan"]
        return tuple(fp)

    def _refresh_today_panel(self):
        self._refresh_overview()
        if not hasattr(self, "today_lines"):
            return
        fp = self._today_panel_fingerprint()
        if getattr(self, "_today_fingerprint", None) == fp:
            return
        self._today_fingerprint = fp
        for c in list(self.today_lines.winfo_children()):
            c.destroy()
        plan = getattr(self, "adopted_plan", None)
        now = datetime.date.today()
        if not plan:
            self.today_date_var.set("尚未采用方案")
            self._fit_wrap(ttk.Label(self.today_lines,
                      text="生成方案后点「确认采用此方案」，这里会每天自动显示各号该做什么。",
                      style="Muted.TLabel")).pack(fill="x")
            return
        try:
            pstart = datetime.date(int(plan["year"]), int(plan["month"]), int(plan["start_day"]))
            pend = datetime.date(int(plan["year"]), int(plan["month"]), int(plan["end_day"]))
            actions = plan.get("actions", {})
        except Exception:
            self.today_date_var.set("采用的方案数据异常")
            self._fit_wrap(ttk.Label(self.today_lines, text="请重新生成方案并点「确认采用此方案」。",
                      style="Warn.TLabel")).pack(fill="x")
            return
        self.today_date_var.set("今天是 %d年%d月%d日 %s ｜ 按已采用方案执行" %
                                (now.year, now.month, now.day, WEEK_CN[now.weekday()]))
        if now < pstart:
            self._fit_wrap(ttk.Label(self.today_lines,
                      text="今天不用操作，采用的方案从 %d月%d日 开始。" % (pstart.month, pstart.day),
                      style="Muted.TLabel")).pack(fill="x")
            return
        if now > pend:
            self._fit_wrap(ttk.Label(self.today_lines,
                      text="方案已到 %d月%d日 结束，请重新生成并采用新方案。" % (pend.month, pend.day),
                      style="Warn.TLabel")).pack(fill="x")
            return
        # 到期预警（真实台账）：优先用最近三天有秒点到期的号，别让快过期的批次流失
        def _expiry_warnings(day_obj):
            lines = []
            all_notes = [r.note_var.get().strip() or r.role_var.get()
                         for r in getattr(self, "rows", [])]
            soon = self._soon_expire(all_notes, today=day_obj, within=3)
            if not soon:
                return lines
            # 醒目总提示：一眼看出该优先用哪些号（只看最近一天要过期的秒点）
            bits = []
            for s in soon:
                when = ("今天" if s["soonest"] == 0 else
                        "明天" if s["soonest"] == 1 else "%d天后" % s["soonest"])
                day_amt = s.get("day_total", s["total"])
                bits.append("%s %g点（%s到期）" % (s["note"], day_amt, when))
            lines.append("★ 优先用这些号的秒点（最近一天到期，没用掉就流失）：" +
                         "；".join(bits))
            # 逐笔明细：每个账号一行，显示「最近一天到期」的合计点数与精确时间，
            # 与总提示/卡片同口径（单日 + 余额裁剪），避免「总提示 40 点、
            # 明细却列今天20+明天20」这种到期时间和数量都对不上的情况。
            for s in soon:
                note = s["note"]
                soonest = s["soonest"]
                when = ("今天" if soonest == 0 else
                        "明天" if soonest == 1 else "%d天后" % soonest)
                day_batches = [b for b in s["batches"] if b.get("left") == soonest]
                if not day_batches:
                    continue
                day_amt = round(sum(b["amount"] for b in day_batches), 2)
                exps = sorted((b.get("expire") or "")[:16] for b in day_batches
                              if b.get("expire"))
                exp = exps[0] if exps else day_obj.strftime("%Y-%m-%d")
                lines.append("  ⚠ %s：%g 点%s到期（%s），没用掉就流失！" %
                             (note, day_amt, when, exp))
            return lines

        day_actions = actions.get(str(now.day), {})
        warns = _expiry_warnings(now)
        rest_day = str(now.day) not in actions
        row = 0
        if rest_day and not warns:
            ttk.Label(self.today_lines, text="今日无安排（休息日）。各号当前余额如下：",
                      style="Muted.TLabel").grid(row=row, column=0, columnspan=4,
                                                 sticky="w", pady=(0, 4))
            row += 1
        # 表头：账号 | 今日动作 | 净变动 | 当前余额（今日页直接看每个号的秒点余额）
        for text, col, anch in (("账号", 0, "w"), ("今日动作", 1, "w"),
                                ("净变动", 2, "e"), ("当前余额", 3, "e")):
            tk.Label(self.today_lines, text=text, bg=C_SURFACE, fg=C_MUTED,
                     font=(FONT, 9), anchor=anch).grid(row=row, column=col,
                                                       sticky="ew", pady=(0, 2))
        # 数字列给足最小宽度：否则长动作文案会把列挤窄，「240 点」被裁成「0 点」
        self.today_lines.columnconfigure(0, minsize=92, pad=4)
        self.today_lines.columnconfigure(1, weight=3, minsize=150, pad=4)
        self.today_lines.columnconfigure(2, minsize=64, pad=4)
        self.today_lines.columnconfigure(3, weight=1, minsize=86, pad=4)
        row += 1
        for w in warns:
            tk.Label(self.today_lines, text=w, bg=C_SURFACE, fg=C_DANGER,
                     font=(FONT, 9), anchor="w", justify="left").grid(
                row=row, column=0, columnspan=4, sticky="ew", pady=2)
            row += 1
        # 按面板账号顺序逐行显示：每个号都有「今日动作 + 净变动 + 当前秒点余额」
        for r in getattr(self, "rows", []):
            note = r.note_var.get().strip() or r.role_var.get()
            if note not in day_actions:
                acts_txt, acts_fg = (("休息日静默" if rest_day else "—（不在方案内）"), C_MUTED)
            else:
                acts = day_actions.get(note)
                acts_txt = "、".join(acts) if acts else "静默（不操作）"
                acts_fg = C_INK
            # 今日净变动按真实台账流水（含自动扣除/登录奖励/手动操作）
            d = round(self._today_real_delta(note), 2)
            delta_txt, dcolor = ("%+g" % d), C_MUTED
            if d > 0.004:
                dcolor = C_SUCCESS
            elif d < -0.004:
                dcolor = C_DANGER
            # 当前秒点余额（实时读界面值；负余额红色示警）
            try:
                bal = float(r.bal_var.get() or 0)
            except ValueError:
                bal = 0.0
            bal_txt = "%g 点" % round(bal, 2)
            bal_color = C_DANGER if bal < -0.004 else C_INK
            # 账号名可点击：点一下就把右侧「快捷操作」的账号切到这个号，
            # 不用再去下拉框里找；当前选中的号用蓝色下划线高亮。
            active = (note == self.quick_note_var.get())
            acc_lbl = tk.Label(self.today_lines, text=note, bg=C_SURFACE,
                     fg=C_PRIMARY if active else C_INK,
                     font=(FONT, 10, "bold"), anchor="w",
                     width=10, cursor="hand2")
            if active:
                acc_lbl.configure(underline=0)
            acc_lbl.grid(row=row, column=0, sticky="w", pady=2)
            acc_lbl.bind("<Button-1>", lambda e, n=note: self._select_quick_account(n))
            acc_lbl.bind("<Enter>", lambda e, w=acc_lbl: w.configure(
                fg=C_PRIMARY, underline=1))
            acc_lbl.bind("<Leave>", lambda e, w=acc_lbl, n=note: w.configure(
                fg=C_PRIMARY if n == self.quick_note_var.get() else C_INK,
                underline=1 if n == self.quick_note_var.get() else -1))
            # 动作列按列宽换行：文案再长也只在该列内折行，不挤占右侧数字列
            acts_lbl = tk.Label(self.today_lines, text=acts_txt,
                                bg=C_SURFACE, fg=acts_fg, font=(FONT, 10),
                                anchor="w", justify="left", wraplength=150)
            self._fit_grid_wrap(acts_lbl).grid(
                row=row, column=1, sticky="ew", padx=(8, 0), pady=2)
            tk.Label(self.today_lines, text=delta_txt, bg=C_SURFACE,
                     fg=dcolor, font=(FONT, 10, "bold"), anchor="e").grid(
                row=row, column=2, sticky="ew", padx=(4, 0), pady=2)
            tk.Label(self.today_lines, text=bal_txt, bg=C_SURFACE,
                     fg=bal_color, font=(FONT, 10, "bold"), anchor="e").grid(
                row=row, column=3, sticky="e", padx=(10, 0), pady=2)
            row += 1

    # ---- 查看当前方案：确保快照里有完整全文（兼容旧方案）----
    def _ensure_plan_text(self, plan):
        """返回方案全文；旧版方案没存 text 时，按快照的起始数据重建一份并回填。

        重建用快照里的 start_bal/start_login（采用那一刻的余额），而不是界面上
        已自动推进过的当前余额，保证回看的是「当初采用的那份方案」。
        """
        if not plan:
            return None
        if plan.get("text"):
            return plan["text"]
        try:
            accounts, p = self.collect()   # 参数、账号结构取当前界面
            # 用采用时的起始余额/登录天数覆盖，还原当初生成方案的输入
            start_bal = plan.get("start_bal", {})
            start_login = plan.get("start_login", {})
            start_exp = plan.get("expire_today", {})
            start_exp_amt = plan.get("expire_amount", {})
            start_exp_at = plan.get("expire_at", {})
            restored = []
            for a in accounts:
                if a["note"] in start_bal:
                    b = dict(a)
                    b["balance"] = start_bal[a["note"]]
                    b["login_claimed"] = int(start_login.get(a["note"], 0))
                    try:
                        amt = float(start_exp_amt.get(a["note"], a.get("expire_amount", 0)) or 0)
                    except Exception:
                        amt = 0.0
                    b["expire_amount"] = amt
                    b["expire_at"] = start_exp_at.get(a["note"], a.get("expire_at", ""))
                    b["expire_today"] = (amt > 0.004) or bool(start_exp.get(a["note"], False))
                    restored.append(b)
            py, pm = int(plan["year"]), int(plan["month"])
            ps, pe = int(plan["start_day"]), int(plan["end_day"])
            rest = set()
            for d in range(ps, pe + 1):
                if datetime.date(py, pm, d).weekday() == 6:
                    rest.add(d)
            ctx = {
                "year": py, "month": pm, "start_day": ps, "days_in_month": pe,
                "plan_days": max(1, pe - ps + 1), "rest_days": rest,
                "weekday": WEEK_CN[datetime.date(py, pm, ps).weekday()],
                "today_done": False,
            }
            text, rows, _secs, _acts, _bal, _login, _exp, _wcc = build_plan(
                restored, p, ctx, pack_on_start=bool(plan.get("packed_on_start", False)),
                works=plan.get("works") or getattr(self, "works", None),
                today_ops=plan.get("today_ops") or {},
                manual_batches=plan.get("manual_batches") or [])
            plan["text"] = text
            plan["rows"] = rows
            self._auto_save()
            return text
        except Exception as e:
            messagebox.showerror("无法还原旧方案", "这份方案是旧版生成的，重建失败：%s\n请重新生成并采用一次。" % e)
            return None

    # ---- 当前秒点按方案自动推进 ----
    def _rebuild_plan_curves(self, plan):
        """兼容旧版方案：只有 actions 没有余额曲线时，用当前账号/参数重算一份。
        仅在用户没有手改余额时结果准确；给出提示让用户知情。
        """
        try:
            accounts, p = self.collect()   # 会重建 self.ctx，但方案日期用 plan 里的
            py, pm = int(plan["year"]), int(plan["month"])
            ps, pe = int(plan["start_day"]), int(plan["end_day"])
            plan_start = datetime.date(py, pm, ps)
            rest = set()
            for d in range(ps, pe + 1):
                if datetime.date(py, pm, d).weekday() == 6:
                    rest.add(d)
            ctx = {
                "year": py, "month": pm, "start_day": ps, "days_in_month": pe,
                "plan_days": max(1, pe - ps + 1), "rest_days": rest,
                "weekday": WEEK_CN[plan_start.weekday()], "today_done": False,
            }
            _text, _rows, _secs, _acts, bal_curve, login_curve, _exp, _wcc = build_plan(
                accounts, p, ctx, pack_on_start=bool(plan.get("packed_on_start", False)),
                works=plan.get("works") or getattr(self, "works", None),
                today_ops=plan.get("today_ops") or {},
                manual_batches=plan.get("manual_batches") or [])
            plan["balance_curve"] = {str(d): dict(v) for d, v in bal_curve.items()}
            plan["login_curve"] = {str(d): dict(v) for d, v in login_curve.items()}
            plan["start_bal"] = {a["note"]: float(a["balance"]) for a in accounts}
            plan["start_login"] = {a["note"]: int(a.get("login_claimed", 0)) for a in accounts}
            plan["login_cap"] = int(p["login_days_cap"])
            plan.pop("last_advance_day", None)
            self._auto_save()
            self.balance_sync_var.set(
                "✓ 已按当前填写的余额/参数为方案补出每日曲线；从现在起当前秒点会自动推进。")
            return True
        except Exception:
            self.balance_sync_var.set("当前方案缺少余额曲线，请重新生成并采用一次以启用自动扣点。")
            return False

    def _curve_value(self, curve, day, note, fallback):
        """取某账号某日的日终值。
        方案起始日之前 → 返回起始余额（fallback）；
        方案结束之后 → 取最后一天；缺失 → 回退起始值。
        """
        if not curve:
            return fallback
        keys = sorted(int(k) for k in curve.keys())
        if not keys:
            return fallback
        if day < keys[0]:
            return fallback
        d = min(day, keys[-1])
        v = curve.get(str(d), {}).get(note)
        return fallback if v is None else v

    # ---- 每天自动领登录奖励（登录 100/天、月上限 7 天、周日不领）----
    def _login_rule(self):
        """取当前的登录奖励与月上限（参数非法时回退默认值）。"""
        try:
            cap = int(float(self.param_vars["login_days_cap"].get() or DEFAULTS["login_days_cap"]))
        except Exception:
            cap = int(DEFAULTS["login_days_cap"])
        try:
            bonus = float(self.param_vars["login_bonus"].get() or DEFAULTS["login_bonus"])
        except Exception:
            bonus = float(DEFAULTS["login_bonus"])
        return max(0, cap), bonus

    def _on_toggle_auto_login(self):
        """勾选/取消「每天自动领登录奖励」。重新打开时从今天开始计，不补历史。"""
        if bool(self.auto_login_var.get()):
            yesterday = datetime.date.today() - datetime.timedelta(days=1)
            self.login_settle_date = yesterday.isoformat()
            self._auto_login_settle()
        else:
            self.login_settle_date = datetime.date.today().isoformat()
            self._refresh_login_hint()
            self._auto_save()

    def _refresh_login_hint(self, msg=None):
        if not hasattr(self, "login_auto_var"):
            return
        if msg:
            self.login_auto_var.set(msg)
            return
        if not bool(self.auto_login_var.get()):
            self.login_auto_var.set("已关闭：需要时手动改「本月已领登录」与当前秒点")
            return
        cap, bonus = self._login_rule()
        today = datetime.date.today().isoformat()
        if self.login_settle_date == today:
            self.login_auto_var.set("今天已自动领取（+%g 点 / +1 天，周日不领，满 %d 天停）"
                                    % (bonus, cap))
        else:
            self.login_auto_var.set("每天自动 +%g 点 / +1 天，周日不领，满 %d 天停"
                                    % (bonus, cap))

    # ===== 真实记账（只扣不加）模式：秒点批次台账 =====
    def _ledger_expiry_days(self):
        return max(1, int(self._read_param("expiry_days", DEFAULTS["expiry_days"])))

    def _daily_gain(self):
        """每日固定获得 = 登录奖励 + 每次点赞×每日点赞次数（默认 120）。"""
        return _daily_gain({
            "login_bonus": self._read_param("login_bonus", DEFAULTS["login_bonus"]),
            "like_gain": self._read_param("like_gain", DEFAULTS["like_gain"]),
            "like_per_day": self._read_param("like_per_day", DEFAULTS["like_per_day"]),
        })

    def _ledger_add(self, note, amount, date=None, op_id=None, src=""):
        """新增一笔秒点批次：获得日=date（默认今天），到期=date+有效期 当天 23:59。"""
        try:
            amount = float(amount)
        except Exception:
            return
        if amount <= 0.004 or not note:
            return
        d = date or datetime.date.today()
        batches = self.ledger.setdefault(note, [])
        batches.append({
            "id": "b%012x" % time.time_ns(),
            "date": d.isoformat(), "amount": round(amount, 2),
            "expire": (d + datetime.timedelta(days=self._ledger_expiry_days())).isoformat() + " 23:59",
            "remaining": round(amount, 2),
            "op_id": op_id or "", "src": src,
        })

    def _ledger_consume(self, note, need, consumer=""):
        """从最快到期的批次开始扣 need 点（模拟平台优先消耗快过期秒点）。
        返回 [{id, amt}]，撤回时按它精确补回原批次；台账不够扣的部分视为欠费。"""
        try:
            need = round(float(need or 0), 2)
        except Exception:
            return []
        if need <= 0.004 or not note:
            return []
        batches = sorted(self.ledger.get(note, []),
                         key=lambda b: (b.get("expire", ""), b.get("date", "")))
        rest = need
        used = []
        for b in batches:
            if rest <= 0.004:
                break
            rem = float(b.get("remaining", 0) or 0)
            if rem <= 0.004:
                continue
            take = min(rem, rest)
            b["remaining"] = round(rem - take, 2)
            rest = round(rest - take, 2)
            used.append({"id": b["id"], "amt": round(take, 2)})
        return used

    def _consume_expire_field(self, note, need):
        """用户主动消耗秒点时，先从该号手填的「即将过期秒点」池扣（平台先扣快过期的）。

        返回 (实际从这个池扣掉的点数, 该池原到期时间字符串)；剩余部分再由台账 FIFO
        承担。这样用户一操作，「3天内到期·优先用」卡片 / 设置页手填值 / 方案提醒就
        同步反映真实剩余，不会出现「已经用掉了却还显示即将过期」的过时数据。
        用 _binding_saves 保护，避免改字段时触发重建/保存回调的循环。
        """
        try:
            need = round(float(need or 0), 2)
        except (TypeError, ValueError):
            return (0.0, "")
        if need <= 0.004 or not note:
            return (0.0, "")
        r = self._find_row_by_note(note)
        if r is None:
            return (0.0, "")
        try:
            amt = float(r.expire_amount_var.get() or 0)
        except (TypeError, ValueError):
            amt = 0.0
        if amt <= 0.004:
            return (0.0, "")
        old_at = str(r.expire_at_var.get() or "").strip()
        exp = _parse_expire_at(old_at)
        if exp is None or exp.date() < datetime.date.today():
            return (0.0, "")   # 无有效未来到期日，不视为快过期池
        take = round(min(amt, need), 2)
        left = round(amt - take, 2)
        self._binding_saves = True
        try:
            r.expire_amount_var.set("%g" % left)
            if left <= 0.004:
                r.expire_at_var.set("")
                r._last_valid_expire_at = ""
        finally:
            self._binding_saves = False
        # 同步重建 migrate 期初批次，使台账与手填字段保持一致
        try:
            self._rebuild_manual_expire_batches(r)
        except Exception:
            pass
        return (take, old_at)

    def _restore_expire_field(self, note, amount, expire_at):
        """撤回操作时，把此前从「即将过期秒点」池扣掉的量按原到期日加回。"""
        try:
            amount = round(float(amount or 0), 2)
        except (TypeError, ValueError):
            return
        if amount <= 0.004 or not note:
            return
        r = self._find_row_by_note(note)
        if r is None:
            return
        try:
            amt = float(r.expire_amount_var.get() or 0)
        except (TypeError, ValueError):
            amt = 0.0
        self._binding_saves = True
        try:
            r.expire_amount_var.set("%g" % round(amt + amount, 2))
            if expire_at:
                r.expire_at_var.set(expire_at)
                r._last_valid_expire_at = expire_at
        finally:
            self._binding_saves = False
        try:
            self._rebuild_manual_expire_batches(r)
        except Exception:
            pass

    def _ledger_restore(self, used):
        """撤回时把当初扣掉的量补回原批次（同日内精确还原）。"""
        if not used:
            return
        index = {}
        for batches in self.ledger.values():
            for b in batches:
                index[b.get("id")] = b
        for u in used:
            b = index.get(u.get("id"))
            if b is not None:
                b["remaining"] = round(float(b.get("remaining", 0) or 0)
                                       + float(u.get("amt", 0) or 0), 2)

    def _ledger_remove_op(self, op_id):
        """撤回时删掉该操作新增的批次（整批作废）。"""
        if not op_id:
            return
        for note in list(self.ledger.keys()):
            keep = [b for b in self.ledger[note] if b.get("op_id") != op_id]
            if keep:
                self.ledger[note] = keep
            else:
                self.ledger.pop(note, None)

    def _ledger_active(self, note):
        """某账号当前仍有效的批次（剩余>0 且未到流失时间），按到期日排序。"""
        today = datetime.date.today().isoformat()
        out = [b for b in self.ledger.get(note, [])
               if float(b.get("remaining", 0) or 0) > 0.004
               and b.get("expire", "") >= today]
        out.sort(key=lambda b: (b.get("expire", ""), b.get("date", "")))
        return out

    def _set_bal(self, row, newv):
        """统一改账号余额显示，并同步台账比对的基准值（避免误判为手动调整）。"""
        self._binding_saves = True
        try:
            row.bal_var.set("%g" % newv)
        finally:
            self._binding_saves = False
        try:
            row.bal_last = round(float(newv), 2)
        except Exception:
            pass

    def _on_balance_edit(self, row):
        """用户手动改「当前秒点」（失焦时结算差额）：台账同步加减并记一笔调整流水。"""
        if getattr(self, "_binding_saves", False):
            return
        try:
            newv = round(float(row.bal_var.get() or 0), 2)
        except ValueError:
            return
        old = round(float(getattr(row, "bal_last", newv) or 0), 2)
        delta = round(newv - old, 2)
        row.bal_last = newv
        note = row.note_var.get().strip()
        if not note or abs(delta) <= 0.004:
            return
        entry = {
            "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "day": datetime.date.today().day, "note": note, "delta": delta,
            "before": old, "after": newv, "login_delta": 0,
            "reason": "手动调整余额%+g" % delta, "direction": "手动调整",
            "source": "adjust",
        }
        if delta > 0:
            self._ledger_add(note, delta, src="adjust")
        else:
            entry["consumed"] = self._ledger_consume(note, -delta, consumer="手动调整")
        self._append_change_log([entry])
        self._auto_save()
        try:
            self._refresh_overview()
        except Exception:
            pass

    def _migrate_ledger(self, data):
        """旧配置迁移（只做一次）：当前余额 → 期初批次，未过期的大号收款批次并入台账。

        旧数据无法知道每笔秒点的真实获得日，统一以迁移日为准；勾选了「今天有今晚
        12点过期的秒点」的号，按当前余额均分7份、从今晚起每天到期一份。
        注意：大号收款批次（manual_batches）的金额已含在当前余额里，期初批次要
        先把这部分扣掉再建，避免重复计数。
        """
        self.ledger = {}
        today = datetime.date.today()
        ed = self._ledger_expiry_days()
        big_note = None
        for r in getattr(self, "rows", []):
            if r.role == "big":
                big_note = r.note_var.get().strip()
                break
        # 先并入未过期的大号收款批次，并统计其总额（从期初余额中剔除）
        mb_total = 0.0
        if big_note:
            for b in data.get("manual_batches", []) or []:
                if b.get("revoked"):
                    continue
                try:
                    amt = float(b["amount"])
                except Exception:
                    continue
                exp = _expire_date(b.get("expire"))
                if exp is None:
                    continue
                if amt <= 0.004 or exp < today:
                    continue
                self.ledger.setdefault(big_note, []).append({
                    "id": "b%012x" % time.time_ns(),
                    "date": str(b.get("date") or today.isoformat()),
                    "amount": round(amt, 2), "expire": b["expire"],
                    "remaining": round(amt, 2),
                    "op_id": str(b.get("op_id") or ""), "src": "migrate"})
                mb_total += amt
        for a in data.get("accounts", []) or []:
            note = str(a.get("note") or "").strip()
            try:
                bal = float(a.get("balance") or 0)
            except Exception:
                bal = 0.0
            if note == big_note:
                bal -= mb_total   # 收款批次已单独建账，期初剔除避免重复
            if not note or bal <= 0.004:
                continue
            try:
                manual_amt = max(0.0, float(a.get("expire_amount", 0) or 0))
            except Exception:
                manual_amt = 0.0
            manual_exp = _parse_expire_at(a.get("expire_at"))
            if manual_amt > 0.004 and manual_exp is not None:
                # 用户手动指定「最近一笔即将过期」：单独建一批，其余按今天获得推算。
                amt = round(min(manual_amt, bal), 2)
                self.ledger.setdefault(note, []).append({
                    "id": "b%012x" % time.time_ns(),
                    "date": (manual_exp.date() - datetime.timedelta(days=ed)).isoformat(),
                    "amount": amt, "expire": manual_exp.strftime("%Y-%m-%d %H:%M"),
                    "remaining": amt, "op_id": "", "src": "migrate"})
                left = round(bal - amt, 2)
                if left > 0.004:
                    rest_expire = max(today + datetime.timedelta(days=ed),
                                      manual_exp.date() + datetime.timedelta(days=1))
                    self.ledger.setdefault(note, []).append({
                        "id": "b%012x" % (time.time_ns() + 1),
                        "date": today.isoformat(), "amount": left,
                        "expire": rest_expire.isoformat() + " 23:59",
                        "remaining": left, "op_id": "", "src": "migrate"})
            elif a.get("expire_today"):
                # 旧配置兜底：每晚过期「七天前那批」，批大小=每日获得量（默认120）。
                gain = self._daily_gain()
                left = bal
                for i in range(ed + 1):
                    if left <= 0.004:
                        break
                    amt = round(min(gain, left), 2)
                    expire_d = today + datetime.timedelta(days=i)
                    self.ledger.setdefault(note, []).append({
                        "id": "b%012x" % time.time_ns(),
                        "date": (expire_d - datetime.timedelta(days=ed)).isoformat(),
                        "amount": amt, "expire": expire_d.isoformat() + " 23:59",
                        "remaining": amt, "op_id": "", "src": "migrate"})
                    left = round(left - amt, 2)
                if left > 0.004:  # 余额超窗口：并入最近批（最后一批）
                    arr = self.ledger.get(note, [])
                    if arr:
                        arr[-1]["amount"] = round(arr[-1]["amount"] + left, 2)
                        arr[-1]["remaining"] = round(arr[-1]["remaining"] + left, 2)
            else:
                self.ledger.setdefault(note, []).append({
                    "id": "b%012x" % time.time_ns(),
                    "date": today.isoformat(), "amount": round(bal, 2),
                    "expire": (today + datetime.timedelta(days=ed)).isoformat() + " 23:59",
                    "remaining": round(bal, 2), "op_id": "", "src": "migrate"})

    def _today_real_delta(self, note=None):
        """今日净变动（真实业务口径）：只算三类——
        ① 自动扣除（到期流失 + 大号后端扣费）；② 手点快捷操作（点赞/复制/收款/打包/发布及其撤回）；
        ③ 每日登录奖励（每月7次签到）。
        不算：手动改余额（source=adjust，那只是对账修正，不是当天真实收支）、
        一次性存量修正（direction=修正），也不算补算到前几天的登录奖励（按 biz 归到对应日）。
        """
        today = datetime.date.today().isoformat()
        total = 0.0
        for e in getattr(self, "change_log", []) or []:
            try:
                if e.get("void"):                    # 旧版误扣、已作废的流水，不算
                    continue
                if e.get("source") == "adjust":      # 用户手动改余额，不算今日净变动
                    continue
                if e.get("direction") == "修正":      # 旧版误扣的一次性修正，不算
                    continue
                day = str(e.get("biz") or str(e.get("ts", ""))[:10])
                if day != today:
                    continue
                if note and e.get("note") != note:
                    continue
                total += float(e.get("delta", 0))
            except Exception:
                continue
        return total

    def _auto_login_settle(self, silent=False):
        """每天自动领登录奖励：未满上限的号 +登录奖励、本月已领天数 +1。

        规则：登录 100/天、月上限 7 天、周日不领（平台休息日）。
        - 同一天只结算一次（水位记在 login_settle_date）；
        - 关软件多天后重新打开按天补算，但跨月的不补（上月额度不挪到本月）；
        - 跨月自动把「本月已领登录」清零重新计。
        """
        today = datetime.date.today()
        month_key = "%04d-%02d" % (today.year, today.month)
        cap, bonus = self._login_rule()

        # 跨月：本月已领天数从上个月的口径清零（无论是否开启自动领取）
        if self.login_settle_month and self.login_settle_month != month_key:
            self._binding_saves = True
            try:
                for r in self.rows:
                    r.login_var.set("0")
            finally:
                self._binding_saves = False
        self.login_settle_month = month_key

        if not bool(self.auto_login_var.get()):
            self.login_settle_date = today.isoformat()
            self._auto_save()
            self._refresh_login_hint()
            return False

        last = None
        if self.login_settle_date:
            try:
                last = datetime.date.fromisoformat(self.login_settle_date)
            except Exception:
                last = None
        if last is None:
            days = [today]          # 首次使用/首次升级：只结算今天，不补历史
        elif last >= today:
            self._refresh_login_hint()
            return False            # 今天已经结算过
        else:
            days = []
            d = last + datetime.timedelta(days=1)
            while d <= today:
                days.append(d)
                d += datetime.timedelta(days=1)

        entries = []
        total = 0.0
        affected = []
        for d in days:
            if (d.year, d.month) != (today.year, today.month):
                continue            # 跨月不补：上月额度不挪到本月
            if d.weekday() == 6:
                continue            # 周日：平台休息日，不领登录奖
            for r in self.rows:
                note = r.note_var.get().strip()
                if not note:
                    continue
                try:
                    lc = int(r.login_var.get() or 0)
                except ValueError:
                    lc = 0
                if lc >= cap:
                    continue        # 本月已领满，停止加
                try:
                    cur = float(r.bal_var.get() or 0)
                except ValueError:
                    cur = 0.0
                newv = round(cur + bonus, 2)
                self._binding_saves = True
                try:
                    r.bal_var.set("%g" % newv)
                    r.login_var.set(str(lc + 1))
                finally:
                    self._binding_saves = False
                r.bal_last = newv
                # 台账记一笔登录奖励批次（获得日=补算日 d，过期日=d+有效期）
                self._ledger_add(note, bonus, date=d, src="login")
                entries.append({
                    "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "biz": d.isoformat(),   # 业务日=补算日，避免补算前几天时算进「今天净变动」
                    "day": d.day, "note": note, "delta": round(bonus, 2),
                    "before": round(cur, 2), "after": newv, "login_delta": 1,
                    "reason": "每日登录+%g（本月第%d/%d天）" % (bonus, lc + 1, cap),
                    "direction": "自动登录", "source": "auto",
                })
                total += bonus
                if note not in affected:
                    affected.append(note)

        self.login_settle_date = today.isoformat()
        if entries:
            self._append_change_log(entries)
        self._auto_save()
        self._refresh_login_hint()
        try:
            self._refresh_overview()
        except Exception:
            pass
        if not silent:
            try:
                if entries:
                    self.balance_sync_var.set(
                        "✓ 已自动领登录奖励：%s 共 +%g 点（每天 %g 点，周日不领，满 %d 天停）。"
                        % ("、".join(affected), total, bonus, cap))
                else:
                    self.balance_sync_var.set(
                        "今天没有可自动领取的登录奖励（周日休息 / 本月已领满 %d 天）。" % cap)
            except Exception:
                pass
        return bool(entries)

    def _fix_small_negatives(self):
        """存量修正：旧版本误对小号扣了后端费，可能留下负数。
        小号只登录/点赞/复制，没有后端项目，不会欠费——归零并记一笔修正流水。
        无条件执行（即使当天已结算过），归零后自然不再重复触发。"""
        fixed = []
        today = datetime.date.today()
        for r in getattr(self, "rows", []):
            if r.role == "big":
                continue
            try:
                cur = float(r.bal_var.get() or 0)
            except ValueError:
                continue
            if cur < -0.004:
                note = r.note_var.get().strip()
                self._set_bal(r, 0.0)
                fixed.append({
                    "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "biz": today.isoformat(), "day": today.day, "note": note,
                    "delta": round(-cur, 2), "before": round(cur, 2),
                    "after": 0.0, "login_delta": 0,
                    "reason": "修正：小号不产生负数（旧版误扣后端费已撤销）",
                    "direction": "修正", "source": "auto",
                })
        if fixed:
            self._append_change_log(fixed)
            self._auto_save()
            self._refresh_today_panel()
        return bool(fixed)

    def _void_legacy_small_backend_fees(self):
        """存量修正：v1.24.3 及以前对所有账号都扣了后端费，但后端项目只挂在大号名下，
        小号（只登录/点赞/复制）不该产生后端扣费。把历史误扣的小号「每日后端扣费」流水
        标记为作废，不再计入今日净变动、账号明细与加减明细。

        不动余额：用户已通过「手动调整余额」自行校准过（再返还会导致重复补偿）。
        """
        big_notes = {str(r.note_var.get()).strip() for r in getattr(self, "rows", [])
                     if getattr(r, "role", "") == "big"}
        changed = False
        for e in getattr(self, "change_log", []) or []:
            try:
                if e.get("void"):
                    continue
                if e.get("direction") != "自动扣除" or e.get("source") != "auto":
                    continue
                if "后端扣费" not in str(e.get("reason", "")):
                    continue
                if str(e.get("note", "")).strip() in big_notes:
                    continue   # 大号的后端扣费是真实的，保留
                e["void"] = True
                changed = True
            except Exception:
                continue
        if changed:
            self._auto_save()
        return changed

    def _purge_expired_expire_fields(self):
        """启动/跨天时清理设置页里「到期日已过」的手填即将过期记录。

        场景：用户填了「80点 / 2026-12-09 23:59」，到了 12-10 这条记录已失效，
        自动把该账号行的「即将过期秒点」清零、「到期时间」清空，并同步把台账里
        对应的、已过期的 migrate 期初批次 remaining 归零（结算通常已清，这里兜底）。
        这样过期记录不会一直残留，快到期提醒也不会把已过期的数据算进去。
        只清提醒字段、不动账号真实余额。返回是否有改动。
        """
        today = datetime.date.today()
        changed = False
        for r in getattr(self, "rows", []):
            raw_at = str(r.expire_at_var.get() or "").strip()
            if not raw_at:
                continue
            exp = _parse_expire_at(raw_at)
            # 解析失败（残留脏数据）或到期日已过：都清掉；只有有效的未来日期保留
            if exp is not None and exp.date() >= today:
                continue
            # 到期日已过：清空手填字段（不触发保存回调，最后统一落盘）
            self._binding_saves = True
            try:
                try:
                    amt = float(r.expire_amount_var.get() or 0)
                except (TypeError, ValueError):
                    amt = 0.0
                if abs(amt) > 0.004:
                    r.expire_amount_var.set("0")
                r.expire_at_var.set("")
                r._last_valid_expire_at = ""
            finally:
                self._binding_saves = False
            note = r.note_var.get().strip() or r.role_var.get()
            for b in (getattr(self, "ledger", {}) or {}).get(note, []):
                if b.get("src") != "migrate":
                    continue
                ed = _expire_date(b.get("expire"))
                if (ed is not None and ed < today
                        and float(b.get("remaining", 0) or 0) > 0.004):
                    b["remaining"] = 0.0
            changed = True
        if changed:
            self._auto_save()
        return changed

    def _advance_balances(self):
        """真实记账模式（只扣不加）：把各号余额按「真实台账」推进到今天。

        软件只会自动扣，绝不会自动加：
        1) 到期流失：过期日已过的批次，剩余点数清零（平台先扣快过期的，剩下没用掉的流失）；
        2) 每日后端扣费：仅大号 后端项目数×每项目每天扣（周日也照扣），从最快到期的批次扣起；小号无后端费。
        收入只来自：快捷操作手动记录 + 每日登录奖励（自动领的那笔也是真实批次）。
        同一天只结算一次（水位 ledger_settle_date）；关软件多天再打开按天补算。
        """
        today = datetime.date.today()
        # 先清掉设置页里到期日已过的手填记录（如填了12-09、今天12-10），
        # 必须放在水位判断 return 之前，保证今天已结算过时也能清理
        self._purge_expired_expire_fields()
        fee = float(self._read_param("backend_projects", DEFAULTS["backend_projects"])) * \
            float(self._read_param("backend_per_day", DEFAULTS["backend_per_day"]))
        self._fix_small_negatives()   # 无条件修正存量小号负数（旧版误扣后端费）

        last = None
        if getattr(self, "ledger_settle_date", None):
            try:
                last = datetime.date.fromisoformat(self.ledger_settle_date)
            except Exception:
                last = None
        if last is None:
            days = [today]          # 首次使用/首次升级：只结算今天，不补历史
        elif last >= today:
            try:
                self.balance_sync_var.set(
                    "✓ 今日已结算：收入只在快捷操作/登录奖励时增加；到期与后端扣费自动扣。")
            except Exception:
                pass
            return False
        else:
            days = []
            d = last + datetime.timedelta(days=1)
            while d <= today:
                days.append(d)
                d += datetime.timedelta(days=1)
        self.ledger_settle_date = today.isoformat()

        entries = []
        loss_total = 0.0
        fee_total = 0.0
        for d in days:
            day_key = d.isoformat()
            # 1) 到期流失：过期日早于 d 的批次（过期日当天结束的午夜清零）
            for r in self.rows:
                note = r.note_var.get().strip()
                if not note:
                    continue
                loss = 0.0
                lost_bits = []
                for b in self.ledger.get(note, []):
                    rem = float(b.get("remaining", 0) or 0)
                    if rem > 0.004 and b.get("expire", "") < day_key:
                        loss += rem
                        b["remaining"] = 0.0
                        lost_bits.append("%s获得的%g点" % (b.get("date", "?")[5:], rem))
                if loss > 0.004:
                    try:
                        cur = float(r.bal_var.get() or 0)
                    except ValueError:
                        cur = 0.0
                    # 到期流失只流失「实际还在账上的秒点」：扣到 0 为止，绝不产生负数。
                    # 过期是秒点作废，不是欠费；只有大号后端扣费才可能欠费为负。
                    newv = round(max(0.0, cur - loss), 2)
                    real_loss = round(cur - newv, 2)
                    self._set_bal(r, newv)
                    entries.append({
                        "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "biz": day_key, "day": d.day, "note": note,
                        "delta": -real_loss, "before": round(cur, 2),
                        "after": newv, "login_delta": 0,
                        "reason": "到期流失（%s）" % "、".join(lost_bits[:3])
                        + ("等%d批" % len(lost_bits) if len(lost_bits) > 3 else ""),
                        "direction": "自动扣除", "source": "auto",
                    })
                    loss_total += real_loss
            # 2) 每日后端扣费（仅大号：作品挂在大号名下才产生后端费；
            #    小号只登录/点赞/复制，没有后端项目，不扣、也不可能为负）
            if fee > 0.004:
                for r in self.rows:
                    note = r.note_var.get().strip()
                    if not note or r.role != "big":
                        continue
                    self._ledger_consume(note, fee, consumer="后端扣费")
                    try:
                        cur = float(r.bal_var.get() or 0)
                    except ValueError:
                        cur = 0.0
                    newv = round(cur - fee, 2)
                    self._set_bal(r, newv)
                    entries.append({
                        "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "biz": day_key, "day": d.day, "note": note,
                        "delta": -round(fee, 2), "before": round(cur, 2),
                        "after": newv, "login_delta": 0,
                        "reason": "每日后端扣费 %g" % fee,
                        "direction": "自动扣除", "source": "auto",
                    })
                    fee_total += fee

        if entries:
            self._append_change_log(entries)
        self._auto_save()   # 结算必须落盘，避免重启后重复扣同一天
        try:
            if loss_total > 0.004 or fee_total > 0.004:
                bits = []
                if loss_total > 0.004:
                    bits.append("到期流失 %g 点" % round(loss_total, 2))
                if fee_total > 0.004:
                    bits.append("后端扣费 %g 点" % round(fee_total, 2))
                self.balance_sync_var.set(
                    "✓ 已自动扣除：%s（收入不会自动加，只在快捷操作/登录奖励时增加）。"
                    % "、".join(bits))
            else:
                self.balance_sync_var.set(
                    "✓ 今日无到期流失；后端扣费已按天扣完。收入只在快捷操作/登录奖励时增加。")
        except Exception:
            pass
        return bool(entries)

    def _ensure_log_seq(self):
        """给每一笔记录分配稳定编号（含旧配置），撤回按编号关联，不删原记录。"""
        log = getattr(self, "change_log", None)
        if not isinstance(log, list):
            log = []
        top = 0
        for e in log:
            try:
                top = max(top, int(e.get("seq", 0) or 0))
            except Exception:
                pass
        for e in log:
            if not e.get("seq"):
                top += 1
                e["seq"] = top
        self.change_log = log

    def _append_change_log(self, entries):
        """追加实际加减记录；用户操作永久保留，撤回也另记一笔而不覆盖原记录。"""
        log = getattr(self, "change_log", None)
        if not isinstance(log, list):
            log = []
        self.change_log = log
        self._ensure_log_seq()
        top = max([int(e.get("seq", 0) or 0) for e in self.change_log] or [0])
        for e in entries:
            d = dict(e)
            top += 1
            d["seq"] = top
            self.change_log.append(d)

    def _negative_notes(self):
        """返回当前余额为负的账号备注列表。"""
        out = []
        for r in getattr(self, "rows", []):
            try:
                if float(r.bal_var.get() or 0) < 0:
                    out.append(r.note_var.get().strip())
            except ValueError:
                pass
        return out

    def _set_balance_sync_note(self, plan, target, unchanged=False, rolled_back=False):
        try:
            py, pm = int(plan["year"]), int(plan["month"])
            if target < int(plan["start_day"]):
                self.balance_sync_var.set("当前秒点：方案尚未开始，保持你填写的起始余额。")
            elif target > int(plan["end_day"]):
                self.balance_sync_var.set("✓ 当前秒点已按方案推进到 %d月%d日（月末）；本月方案已结束。" % (pm, int(plan["end_day"])))
            else:
                if rolled_back:
                    word = "已回退"
                elif unchanged:
                    word = "已同步"
                else:
                    word = "已自动推进"
                msg = ("✓ 当前秒点%s %d月%d日收盘（含该日操作后的余额）：按方案扣/加"
                       "（点赞、复制、后端等）；手改过的余额会保留并继续叠加。")
                today = datetime.date.today()
                if (not bool(self.today_done_var.get())
                        and (today.year, today.month) == (py, pm)
                        and today.day == target + 1):
                    msg += "今天(%d月%d日)还没勾「今天各号已全部操作过」，操作完勾上即推进到今天。"
                    text = msg % (word, pm, target, pm, today.day)
                else:
                    text = msg % (word, pm, target)
                neg = self._negative_notes()
                if neg:
                    text += " ⚠ %s 已为负数（后端照扣所致），负数会如实显示；点「查看加减明细」核对每笔。" % "、".join(neg)
                self.balance_sync_var.set(text)
        except Exception:
            pass

    # ---- 字段改动即时保存（防抖）----
    def _schedule_save(self, *args):
        """任一输入变化后 0.6 秒自动保存；灌配置期间跳过。"""
        if getattr(self, "_binding_saves", False):
            return
        if self._save_job:
            try:
                self.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.after(600, self._do_scheduled_save)

    def _do_scheduled_save(self):
        self._save_job = None
        self._auto_save()
        try:
            self.save_status_var.set("✓ 已自动保存（下次打开自动恢复）")
        except Exception:
            pass
        # 设置页改了余额/备注/登录天数/参数后，同步重绘「今日」页表格
        # （余额列是静态 Label，不重绘就会停留在旧值）
        try:
            self._refresh_today_panel()
        except Exception:
            pass

    def _on_tab_changed(self, event=None):
        """切回「今日」页时重绘一次，保证显示的是设置页改过的最新余额。"""
        if not hasattr(self, "today_lines") or not hasattr(self, "nb"):
            return
        try:
            if self.nb.index("current") == 0:   # 0 = 今日页
                self._refresh_today_panel()
        except Exception:
            pass

    def _rebuild_manual_expire_batches(self, row):
        """按用户手填的「即将过期秒点 + 到期时间」重建该号期初批次。

        只重建 src=migrate 的期初批次，不动 login/quick/adjust 等真实流水。
        总余额保持不变：到期批次取用户填的点数，剩余部分按今天获得、有效期后过期。
        """
        note = row.note_var.get().strip()
        if not note:
            return
        ed = self._ledger_expiry_days()
        today = datetime.date.today()
        all_b = self.ledger.get(note, [])
        kept = [b for b in all_b if b.get("src") != "migrate"]
        bal = round(sum(float(b.get("remaining", 0) or 0)
                        for b in all_b if b.get("src") == "migrate"), 2)
        if bal <= 0.004:
            self.ledger[note] = kept
            self._auto_save()
            return
        try:
            amt = max(0.0, float(row.expire_amount_var.get() or 0))
        except Exception:
            amt = 0.0
        exp = _parse_expire_at(row.expire_at_var.get())
        fresh = []
        left = bal
        if amt > 0.004 and exp is not None:
            amt = round(min(amt, bal), 2)
            fresh.append({
                "id": "b%012x" % time.time_ns(),
                "date": (exp.date() - datetime.timedelta(days=ed)).isoformat(),
                "amount": amt, "expire": exp.strftime("%Y-%m-%d %H:%M"),
                "remaining": amt, "op_id": "", "src": "migrate"})
            left = round(bal - amt, 2)
        if left > 0.004:
            # 剩余部分不能比用户填的那批更早到期，至少留到次日之后
            rest_expire = today + datetime.timedelta(days=ed)
            if exp is not None:
                rest_expire = max(rest_expire, exp.date() + datetime.timedelta(days=1))
            fresh.append({
                "id": "b%012x" % (time.time_ns() + 1),
                "date": today.isoformat(), "amount": round(left, 2),
                "expire": rest_expire.isoformat() + " 23:59",
                "remaining": round(left, 2), "op_id": "", "src": "migrate"})
        self.ledger[note] = kept + fresh
        self._auto_save()
        try:
            self._refresh_overview()
        except Exception:
            pass
        try:
            self._refresh_today_panel()
        except Exception:
            pass

    def _on_manual_expire_edit(self, row):
        """手填点数/日期失焦或选中日期后：规范化显示并重建台账。"""
        if getattr(self, "_binding_saves", False):
            return
        try:
            amt = max(0.0, float(row.expire_amount_var.get() or 0))
        except Exception:
            amt = 0.0
        raw_at = str(row.expire_at_var.get() or "").strip()
        exp = _parse_expire_at(raw_at)
        if exp is not None and exp.date() < datetime.date.today():
            self._binding_saves = True
            try:
                row.expire_at_var.set(getattr(row, "_last_valid_expire_at", "") or
                                      (datetime.date.today().isoformat() + " 23:59"))
            finally:
                self._binding_saves = False
            try:
                self.save_status_var.set("⚠ 到期日期不能早于今天，已恢复原日期；请选择今天或以后的日期")
            except Exception:
                pass
            return
        if amt > 0.004 and exp is None:
            try:
                self.save_status_var.set("⚠ 到期时间格式应为 2026-12-14 23:59，已按今天 23:59 处理")
            except Exception:
                pass
            exp = datetime.datetime.combine(datetime.date.today(), datetime.time(23, 59))
        self._binding_saves = True
        try:
            row.expire_amount_var.set("%g" % amt)
            if exp is not None:
                normalized = exp.strftime("%Y-%m-%d %H:%M")
                row.expire_at_var.set(normalized)
                row._last_valid_expire_at = normalized
        finally:
            self._binding_saves = False
        self._rebuild_manual_expire_batches(row)

    def _open_expire_calendar(self, row):
        """轻量日期选择器：选日期后自动补 23:59，不依赖第三方日历控件。"""
        today = datetime.date.today()
        initial = _parse_expire_at(row.expire_at_var.get()) or datetime.datetime.now()
        if initial.date() < today:
            initial = datetime.datetime.combine(today, datetime.time(23, 59))
        win = tk.Toplevel(self)
        win.title("选择到期日期")
        win.configure(bg=C_SURFACE)
        win.resizable(False, False)
        state = {"y": initial.year, "m": initial.month}

        head = tk.Frame(win, bg=C_SURFACE)
        head.pack(fill="x", padx=10, pady=(10, 4))
        title = tk.Label(head, text="", bg=C_SURFACE, fg=C_PRIMARY,
                         font=(FONT, 10, "bold"), width=18)
        title.pack(side="left", expand=True)
        state["prev_button"] = ttk.Button(
            head, text="‹", width=3, style="Ghost.TButton",
            command=lambda: self._shift_expire_month(state, title, grid, -1))
        state["prev_button"].pack(side="left")
        ttk.Button(head, text="›", width=3, style="Ghost.TButton",
                   command=lambda: self._shift_expire_month(state, title, grid, 1)
                   ).pack(side="left")
        grid = tk.Frame(win, bg=C_SURFACE)
        grid.pack(padx=10, pady=(0, 10))

        def pick(day):
            picked = datetime.date(state["y"], state["m"], day)
            if picked < today:
                return
            val = picked.isoformat() + " 23:59"
            row.expire_at_var.set(val)
            win.destroy()
            self._on_manual_expire_edit(row)

        self._render_expire_calendar(state, title, grid, pick)
        _center_window(win, parent=self)

    def _shift_expire_month(self, state, title, grid, step):
        m = state["m"] + step
        y = state["y"]
        if m < 1:
            m, y = 12, y - 1
        elif m > 12:
            m, y = 1, y + 1
        state["y"], state["m"] = y, m
        self._render_expire_calendar(state, title, grid, getattr(self, "_expire_day_pick", None))

    def _render_expire_calendar(self, state, title, grid, pick):
        # 保存当前回调，供上/下月按钮重绘时继续用
        if pick is not None:
            self._expire_day_pick = pick
        pick = getattr(self, "_expire_day_pick", None)
        for w in grid.winfo_children():
            w.destroy()
        title.configure(text="%d年%d月" % (state["y"], state["m"]))
        today = datetime.date.today()
        prev_button = state.get("prev_button")
        if prev_button is not None:
            if (state["y"], state["m"]) <= (today.year, today.month):
                prev_button.state(["disabled"])
            else:
                prev_button.state(["!disabled"])
        for i, wd in enumerate(("一", "二", "三", "四", "五", "六", "日")):
            tk.Label(grid, text=wd, bg=C_SURFACE, fg=C_MUTED,
                     font=(FONT, 9), width=3).grid(row=0, column=i, pady=(0, 2))
        for ri, week in enumerate(calendar.monthcalendar(state["y"], state["m"]), start=1):
            for ci, day in enumerate(week):
                if day == 0:
                    continue
                past = datetime.date(state["y"], state["m"], day) < today
                btn = ttk.Button(grid, text=str(day), width=3, style="Ghost.TButton",
                                 command=lambda d=day: pick(d) if pick else None)
                if past:
                    btn.state(["disabled"])
                btn.grid(row=ri, column=ci, padx=1, pady=1)

    def _bind_row_saves(self, row):
        for var in (row.note_var, row.bal_var, row.login_var,
                    row.expire_amount_var, row.expire_at_var):
            if var is not None:
                var.trace_add("write", self._schedule_save)
        # 手填过期点数/日期：失焦或回车后重建该号期初批次
        for entry in (getattr(row, "expire_amount_entry", None),
                      getattr(row, "expire_at_entry", None)):
            if entry is not None:
                entry.bind("<FocusOut>", lambda e, rr=row: self._on_manual_expire_edit(rr))
                entry.bind("<Return>", lambda e, rr=row: (self._on_manual_expire_edit(rr), "break")[1])
        # 手动改「当前秒点」失焦时：差额记一笔调整、台账同步加减
        if getattr(row, "bal_entry", None) is not None:
            row.bal_entry.bind("<FocusOut>", lambda e, rr=row: self._on_balance_edit(rr))
            row.bal_entry.bind("<Return>", lambda e, rr=row: (self._on_balance_edit(rr), "break")[1])

    def _on_switch_changed(self):
        self._refresh_date_bar()
        self._advance_balances()   # 勾选今天已操作 → 推进到今天的余额
        self._auto_save()
        try:
            self.save_status_var.set("✓ 已自动保存")
        except Exception:
            pass

    # ---- 大号作品管理 ----
    def _collect_works(self):
        return [w.to_dict() for w in getattr(self, "work_rows", [])]

    def add_work(self, name=None, copies=0):
        idx = len(self.work_rows) + 1
        name = name or ("作品%d" % idx)
        w = WorkRow(self.work_list, name=name, copies=copies, idx=idx,
                    on_delete=lambda rr=None: None)
        w.frame.pack(fill="x", pady=3)
        for _w in self.work_rows:
            _w.del_btn.configure(command=lambda rr=_w: self.delete_work(rr))
        w.del_btn.configure(command=lambda rr=w: self.delete_work(rr))
        for var in (w.name_var, w.copies_var):
            var.trace_add("write", self._on_work_changed)
        self.work_rows.append(w)
        self._refresh_work_status()
        self._schedule_save()
        return w

    def delete_work(self, w):
        if w in self.work_rows:
            self.work_rows.remove(w)
            w.frame.destroy()
            for i, rw in enumerate(self.work_rows):
                rw.idx = i + 1
                lbl = rw.frame.grid_slaves(row=0, column=0)
                if lbl:
                    lbl[0].configure(text="作品%d" % (i + 1))
                rw.del_btn.configure(command=lambda rr=rw: self.delete_work(rr))
        self._refresh_work_status()
        self._schedule_save()

    def _on_work_changed(self, *args):
        if getattr(self, "_binding_saves", False):
            return
        self._refresh_work_status()
        self._schedule_save()

    def _refresh_work_status(self):
        """作品行状态与顶部提示：满40次标红并提示换新。"""
        limit = int(DEFAULTS["copy_limit"])
        full = []
        try:
            for w in self.work_rows:
                try:
                    cp = int(w.copies_var.get() or 0)
                except ValueError:
                    cp = 0
                if cp >= limit:
                    w.status_var.set("⚠已满%d次·需换新" % limit)
                    full.append(w.name_var.get().strip() or "作品")
                else:
                    w.status_var.set("剩余 %d 次" % (limit - cp))
        except Exception:
            pass
        if hasattr(self, "work_tip_var"):
            if full:
                self.work_tip_var.set("⚠ %s 累计已达 %d 次，继续复制大号收不到秒点；请点「发布应用」上新作品接替。"
                                      % ("、".join(full), limit))
            else:
                self.work_tip_var.set("规则：单作品累计复制满 %d 次须下线换新（超过后大号收不到秒点）；"
                                      "生成方案时会自动跳过已满的作品。" % limit)

    def _refresh_account_combo(self):
        """刷新快捷操作的账号下拉（备注 + 角色）。"""
        if not hasattr(self, "quick_combo"):
            return
        vals = []
        for r in getattr(self, "rows", []):
            note = r.note_var.get().strip() or r.role_var.get()
            vals.append(note)
        old = self.quick_note_var.get()
        self.quick_combo["values"] = vals
        if vals:
            # 优先保留原选择，否则默认选第一个小号，没有小号则选大号
            if old in vals:
                self.quick_note_var.set(old)
            else:
                small = next((r.note_var.get().strip() or r.role_var.get()
                              for r in self.rows if r.role == "small"), None)
                self.quick_note_var.set(small or vals[0])
        else:
            self.quick_note_var.set("")
        self._refresh_quick_hint()

    def _select_quick_account(self, note):
        """点今日执行表里的账号名 → 右侧快捷操作切到这个账号。

        只改「当前操作账号」，不动余额、不记任何流水；切换后同步刷新
        按钮可用状态、作品列表提示和表格里的高亮。
        """
        if not note or not hasattr(self, "quick_combo"):
            return
        vals = list(self.quick_combo["values"] or ())
        if note not in vals:
            return
        changed = (self.quick_note_var.get() != note)
        self.quick_note_var.set(note)
        self._refresh_work_combo()   # 按钮状态 + 大号/小号规则提示同步
        if changed:
            self._refresh_today_panel()   # 重绘表格，高亮新的当前操作账号

    def _find_row_by_note(self, note):
        for r in getattr(self, "rows", []):
            if (r.note_var.get().strip() or r.role_var.get()) == note:
                return r
        return None

    def _copy_turn_seq(self):
        """按面板顺序取「小号列表」和「作品列表」，作为复制设定的轮换顺序。"""
        smalls = []
        for r in getattr(self, "rows", []) or []:
            if r.role == "small":
                smalls.append(r.note_var.get().strip() or r.role_var.get())
        works = []
        for w in getattr(self, "work_rows", []) or []:
            works.append(w.name_var.get().strip() or "作品")
        return smalls, works

    def _last_copy_pair(self):
        """最后一条有效复制记录的 (账号备注, 作品名)；没记过返回 (None, None)。

        只认手动记的复制，大号收款不算；撤回的记录自动排除。供快捷提示与
        方案排期共用，保证「下一次轮到谁」跟着最后一次真实操作走。
        """
        recs = self._copy_records()
        if not recs:
            return (None, None)
        last = recs[0]
        return (last.get("note", ""), last.get("work_name", ""))

    def _next_copy_turn(self):
        """按用户设定推算「下一次该哪个号复制哪个作品」。

        设定：每天 1 笔，小号按面板顺序轮换、作品按面板顺序循环（4 个作品用完回到第 1 个），
        周日休息、不占轮次。**起点实时跟随上一次真实操作**：上次是某号复制了某作品，
        下一次就是面板里的下一个号 + 下一个作品；不再用「总次数」分别取模——
        小号数和作品数不同时会错开（如上次 2号→作品1，下一次却还显示 2号→作品3）。
        若上次那个号/作品已被删或改名，则从列表第一个重新起算。
        **快到期优先**：若最近三天有小号秒点要过期，账号起点改为最早到期的号，
        作品起点仍按上次顺延；轮换顺序本身不变、不临时换号。
        返回 (小号备注, 作品名, 今天是否已复制过) ；没有小号或作品时返回 None。
        """
        smalls, works = self._copy_turn_seq()
        if not smalls or not works:
            return None
        last_note, last_work = self._last_copy_pair()
        si = (smalls.index(last_note) + 1) % len(smalls) if last_note in smalls else 0
        wi = (works.index(last_work) + 1) % len(works) if last_work in works else 0
        # 快到期优先：账号起点换成最早到期的号（作品仍按上次顺延）
        all_notes = [r.note_var.get().strip() or r.role_var.get()
                     for r in getattr(self, "rows", [])]
        soon = self._soon_expire(all_notes, within=3)
        start = priority_start_note(smalls, soon, within=3)
        if start in smalls:
            si = smalls.index(start)
        return (smalls[si], works[wi],
                bool(self._active_manual_entries(kind="copy")))

    def _flow_stamp(self, e):
        """流水时间戳：补算到过去的记录按业务日显示，否则按记录时间显示。"""
        biz = str(e.get("biz") or "")
        ts = str(e.get("ts") or "")
        if biz and biz != ts[:10]:
            return biz[5:] if len(biz) >= 10 else biz
        return self._short_ts(ts)

    def _account_flow_text(self, note):
        """快捷操作卡片：显示当前账号最近的秒点增减明细（与「查看加减明细」同一份流水）。"""
        if not hasattr(self, "acct_flow_var"):
            return
        if not note:
            self.acct_flow_var.set("")
            return
        r = self._find_row_by_note(note)
        try:
            bal = float(r.bal_var.get() or 0) if r is not None else 0.0
        except ValueError:
            bal = 0.0
        today_delta = self._today_real_delta(note)
        head = "【%s】当前 %g 点 · 今日 %+g 点" % (
            note, round(bal, 2), round(today_delta, 2))
        undone = self._undone_op_ids()
        entries = []
        for e in reversed(getattr(self, "change_log", []) or []):
            if e.get("note") != note:
                continue
            try:
                d = float(e.get("delta", 0))
            except Exception:
                d = 0.0
            entries.append((e, d))
        if not entries:
            self.acct_flow_var.set(head + "\n  还没有逐笔流水；采用方案跨天或点快捷操作后会记录。")
            return
        lines = [head]
        # 这块区域给足空间：完整显示最近 16 笔（原来只显示 6 笔且原因截断），
        # 让面板下方的空间真正用来展示流水，不再大块留白。
        shown = entries[:16]
        for e, d in shown:
            oid = str(e.get("op_id") or "")
            seqmark = "seq%s" % e.get("seq")
            source = str(e.get("source") or "")
            if e.get("void"):
                mark = "（旧版误扣·已作废）"
            elif source == "undo":
                mark = " ↩"
            elif oid in undone or seqmark in undone:
                mark = "（已撤回）"
            else:
                mark = ""
            reason = str(e.get("reason", "") or str(e.get("direction", "")))
            # 原因完整显示，不再截断成 12 字；靠标签的 wraplength 自动换行铺满宽度。
            lines.append("  %s %s %+g%s" % (
                self._flow_stamp(e), reason, d, mark))
        if len(entries) > len(shown):
            lines.append("  ……共 %d 笔，完整流水点「查看加减明细」" % len(entries))
        self.acct_flow_var.set("\n".join(lines))

    def _refresh_quick_hint(self, msg=None):
        if not hasattr(self, "quick_hint_var"):
            return
        self._refresh_last_copy()
        note = self.quick_note_var.get()
        self._account_flow_text(note)
        r = self._find_row_by_note(note) if note else None
        is_big = bool(r and r.role == "big")
        priority_txt = ""
        if note:
            soon = self._soon_expire([note], within=3)
            if soon:
                priority_txt = ("★ 优先提醒：%s 有秒点即将到期（大号），请优先打包、升级项目。" % note
                                if is_big else
                                "★ 优先提醒：%s 有秒点即将到期（小号），请优先复制消耗。" % note)
        liked = bool(note and self._has_today_op(note, "like"))
        copied = bool(note and self._has_today_op(note, "copy"))
        can_undo = bool(note and self._active_manual_entries(note=note))
        # 发布仅大号；点赞/复制每个账号一天各一次；大号不能复制；有记录才允许撤回
        for btn, enabled in ((getattr(self, "publish_btn", None), is_big),
                             (getattr(self, "like_btn", None), bool(note) and not liked),
                             (getattr(self, "copy_btn", None), bool(note) and not is_big and not copied),
                             (getattr(self, "undo_btn", None), can_undo)):
            if btn is not None:
                btn.configure(state="normal" if enabled else "disabled")
        # 按设定：今天该谁复制哪个作品（每天 1 笔、小号轮换、作品循环、周日不占轮次）
        turn = self._next_copy_turn()
        turn_txt = ""
        if turn:
            t_note, t_work, copied_today = turn
            rest_today = datetime.date.today().weekday() == 6
            if rest_today:
                turn_txt = "按设定：今天周日休息不复制；下一次轮到 %s 复制「%s」。" % (t_note, t_work)
            elif copied_today:
                turn_txt = "按设定：今天已复制过，下一次轮到 %s 复制「%s」。" % (t_note, t_work)
            else:
                turn_txt = "按设定：今天轮到 %s 复制「%s」。" % (t_note, t_work)
        if msg:
            self.quick_hint_var.set(msg + (("\n" + turn_txt) if turn_txt else ""))
            return
        if not note or not r:
            self.quick_hint_var.set("先在上方下拉选择账号；实际在平台做了操作，就点对应按钮记一笔，"
                                    "秒点增减与7天到期自动记录。"
                                    + (("\n" + turn_txt) if turn_txt else ""))
        elif r.role == "big":
            head = "当前：%s（大号）｜「发布应用」扣 %d 点；记点赞、复制收款（收款7天到期）；" \
                   "「已复制大号作品」仅小号可点。" % (note, int(DEFAULTS["publish_cost"]))
            if priority_txt:
                head = priority_txt + "\n" + head
            if liked:
                head += "今天已记过点赞（可撤回）。"
            self.quick_hint_var.set(head + (("\n" + turn_txt) if turn_txt else ""))
        else:
            head = "当前：%s（小号）｜点赞 +%d 点、复制 -%g 点（大号实收 %g 点，7天到期）。" % (
                note, int(DEFAULTS["like_gain"]) * int(DEFAULTS["like_per_day"]),
                self._read_param("work_price", DEFAULTS["work_price"]),
                self._read_param("work_price", DEFAULTS["work_price"])
                * (1 - self._read_param("copy_fee_pct", DEFAULTS["copy_fee_pct"]) / 100.0))
            if priority_txt:
                head = priority_txt + "\n" + head
            if liked or copied:
                head += " 今天已记过%s（可撤回）。" % (
                    "、".join(x for x, y in (("点赞", liked), ("复制", copied)) if y))
            self.quick_hint_var.set(head + (("\n" + turn_txt) if turn_txt else ""))

    def _read_param(self, key, default):
        try:
            v = float(self.param_vars[key].get())
            return int(v) if v == int(v) else v
        except Exception:
            return default

    @staticmethod
    def _op_kind(e):
        """把一条快捷操作记录归类：like / publish / copy / income。"""
        reason = str(e.get("reason", ""))
        try:
            delta = float(e.get("delta", 0))
        except Exception:
            delta = 0.0
        if reason.startswith("已点赞"):
            return "like"
        if reason.startswith("手工补记"):
            return "manual"
        if reason.startswith("发布应用"):
            return "publish"
        if reason.startswith("打包-"):
            return "pack"
        if reason.startswith("收款:"):
            return "income"
        if reason.startswith("复制") and delta < 0:
            return "copy"
        return ""

    def _undone_op_ids(self):
        """已被撤回的操作标记（操作组编号 / 旧记录的流水号）；原记录保留不动。"""
        return {str(e.get("undo_of")) for e in (getattr(self, "change_log", []) or [])
                if e.get("undo_of")}

    def _active_manual_entries(self, kind=None, note=None, include_income=False):
        """取今天仍然有效的快捷操作记录（已撤回的自动排除）。"""
        today = datetime.date.today().isoformat()
        undone = self._undone_op_ids()
        out = []
        for e in getattr(self, "change_log", []) or []:
            try:
                if e.get("source") != "manual" or not str(e.get("ts", "")).startswith(today):
                    continue
                if str(e.get("op_id") or "") in undone or ("seq%s" % e.get("seq")) in undone:
                    continue
                k = self._op_kind(e)
                if not k or (k == "income" and not include_income):
                    continue
                if kind and k != kind:
                    continue
                if note and e.get("note") != note:
                    continue
                out.append(e)
            except Exception:
                continue
        return out

    def _has_today_op(self, note, kind):
        return bool(self._active_manual_entries(kind=kind, note=note))

    def _today_manual_ops(self):
        """从操作记录提取「今天已手动做过什么」，供生成方案首日跳过、避免重复安排。
        返回 {账号备注: {"like": bool, "copy": int, "publish": bool, "copy_works": [作品名]}}；
        撤回的不算。记录永久保留在 change_log，本方法只读不改。"""
        out = {}
        for e in self._active_manual_entries():
            note = e.get("note", "")
            slot = out.setdefault(note, {"like": False, "copy": 0, "publish": False,
                                         "copy_works": []})
            k = self._op_kind(e)
            if k == "like":
                slot["like"] = True
            elif k == "publish":
                slot["publish"] = True
            elif k == "copy":
                slot["copy"] += 1
                wn = e.get("work_name", "")
                if wn and wn not in slot["copy_works"]:
                    slot["copy_works"].append(wn)
        return out

    def _today_copied_works(self):
        """今天已经被某个号复制过的作品名集合（撤回的不算）。
        按设定每天只复制 1 笔，所以有记录就说明今天已复制过。"""
        out = set()
        for e in self._active_manual_entries(kind="copy"):
            wn = e.get("work_name", "")
            if wn:
                out.add(wn)
        return out

    def _copy_records(self):
        """取所有仍然有效的「复制」记录，按时间倒序（最新在前）。
        来源是永久保存的操作记录 change_log，跨天/跨月都保留；撤回过的自动排除。"""
        undone = self._undone_op_ids()
        out = []
        for e in reversed(getattr(self, "change_log", []) or []):
            try:
                if e.get("source") != "manual":
                    continue
                if str(e.get("op_id") or "") in undone or ("seq%s" % e.get("seq")) in undone:
                    continue
                if self._op_kind(e) != "copy" or not e.get("work_name"):
                    continue
                out.append(e)
            except Exception:
                continue
        return out

    @staticmethod
    def _short_ts(ts):
        """2026-12-03 09:12:33 → 今天 09:12 / 昨天 21:05 / 3天前 08:30 / 12-01 08:30。"""
        try:
            dt = datetime.datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S")
        except Exception:
            return str(ts)[:16]
        days = (datetime.date.today() - dt.date()).days
        if days <= 0:
            return "今天 " + dt.strftime("%H:%M")
        if days == 1:
            return "昨天 " + dt.strftime("%H:%M")
        if days < 7:
            return "%d天前 %s" % (days, dt.strftime("%H:%M"))
        return dt.strftime("%m-%d %H:%M")

    def _work_copies_now(self, name):
        """该作品当前的累计复制次数；找不到返回 None。"""
        for w in getattr(self, "work_rows", []) or []:
            if (w.name_var.get().strip() or "作品") == name:
                try:
                    return int(w.copies_var.get() or 0)
                except ValueError:
                    return None
        return None

    def _refresh_last_copy(self):
        """刷新「上次复制 / 各号上次复制」两行，帮助换号换作品、避免重复。"""
        if not hasattr(self, "last_copy_var"):
            return
        recs = self._copy_records()
        if not recs:
            self.last_copy_var.set("上次复制：还没有记录（点过「已复制大号作品」后会显示是哪个号复制的哪个作品）")
            self.per_copy_var.set("")
            return
        last = recs[0]
        wn = last.get("work_name", "")
        cp = self._work_copies_now(wn)
        extra = "，累计 %d 次" % cp if cp is not None else ""
        self.last_copy_var.set("上次复制：%s → 「%s」（%s%s）" % (
            last.get("note", ""), wn, self._short_ts(last.get("ts", "")), extra))
        # 每个号各自最近一次复制的作品（按最近一条优先）
        seen, parts = set(), []
        for e in recs:
            n = e.get("note", "")
            if n in seen:
                continue
            seen.add(n)
            parts.append("%s→%s（%s）" % (n, e.get("work_name", ""), self._short_ts(e.get("ts", ""))))
        self.per_copy_var.set(("各号上次复制：" + "　".join(parts)) if parts else "")

    def _log_manual(self, note, delta, reason, big_gain=0.0, work_name="",
                    from_note="", op_id=None, created_work=""):
        """记一笔快捷操作：改账号余额 + change_log + （大号收款）手动批次。
        返回操作组编号 op_id：同一笔复制的小号扣款与大号收款共用一个编号，撤回时一起回退。"""
        r = self._find_row_by_note(note)
        if r is None:
            return None
        op_id = op_id or ("op%012x" % time.time_ns())
        try:
            cur = float(r.bal_var.get() or 0)
        except ValueError:
            cur = 0.0
        newv = round(cur + delta, 2)
        # 小号只登录/点赞/复制、没有后端项目，不存在欠费：扣减以 0 为下限。
        # 只有大号后端扣费才可能为真负数，保持如实显示。
        if r.role != "big" and newv < 0:
            newv = 0.0
        real_delta = round(newv - cur, 2)   # 实际记到账的变动（小号不足时少于名义扣减）
        self._set_bal(r, newv)
        today = datetime.date.today()
        self._append_change_log([{
            "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "day": today.day, "note": note, "delta": real_delta,
            "before": round(cur, 2), "after": newv, "login_delta": 0,
            "reason": reason, "direction": "快捷操作", "source": "manual",
            "op_id": op_id,
        }])
        if created_work:
            self.change_log[-1]["created_work"] = created_work
        if work_name:
            self.change_log[-1]["work_name"] = work_name
        # 台账：加秒点记新批次；扣秒点从最快到期的批次扣（撤回可精确回补）
        # 用 real_delta：小号扣减不足时按实际扣的数记账，避免台账多扣
        # 用户主动消耗时先从「即将过期秒点」池扣（先扣快过期的），剩余再走台账 FIFO
        if real_delta > 0.004:
            self._ledger_add(note, real_delta, op_id=op_id, src="quick")
        elif real_delta < -0.004:
            taken, taken_at = self._consume_expire_field(note, -real_delta)
            if taken > 0.004:
                self.change_log[-1]["expire_field_taken"] = round(taken, 2)
                self.change_log[-1]["expire_field_at"] = taken_at
            rest = round(-real_delta - taken, 2)
            self.change_log[-1]["consumed"] = self._ledger_consume(
                note, rest, consumer=reason)
        if big_gain > 0:
            expire_days = int(self._read_param("expiry_days", DEFAULTS["expiry_days"]))
            self.manual_batches.append({
                "date": today.isoformat(),
                "amount": round(big_gain, 2),
                "name": work_name, "from": from_note or note,
                "expire": (today + datetime.timedelta(days=expire_days)).isoformat(),
                "op_id": op_id, "revoked": False,
            })
        # 记完一笔就立刻重绘今日页：余额列是静态 Label，不重绘就得切页才看到变化
        self._refresh_today_panel()
        # 同步刷新顶部指标卡（含「3天内到期·优先用」），让即将过期秒点随操作即时更新
        try:
            self._refresh_overview()
        except Exception:
            pass
        return op_id

    def on_publish_app(self):
        """发布/上架新作品：仅大号可点，扣 publish_cost 点并新增一个空作品。"""
        note = self.quick_note_var.get()
        r = self._find_row_by_note(note) if note else None
        if r is None:
            messagebox.showwarning("提示", "请先在下拉框选择账号。", parent=self)
            return
        if r.role != "big":
            messagebox.showwarning("仅大号可用", "「发布应用」只有大号可以操作，请切换到大号。", parent=self)
            return
        cost = int(DEFAULTS["publish_cost"])
        try:
            cur = float(r.bal_var.get() or 0)
        except ValueError:
            cur = 0.0
        if cur < cost:
            if not messagebox.askyesno("余额不足",
                                       "大号当前 %g 点，发布需 %d 点，发布后会变成负数（欠费）。仍要记录吗？"
                                       % (cur, cost), parent=self):
                return
        name = "新作品%d" % (len(self.work_rows) + 1)
        self._log_manual(note, -cost, "发布应用-%d" % cost, created_work=name)
        self.add_work(name=name, copies=0)
        self._auto_save()
        self._refresh_quick_hint("已在平台发布「%s」并记录：%s -%d 点；新作品累计复制从 0 开始。"
                                 % (name, note, cost))

    def on_quick_pack(self):
        """已打包：仅大号可点，扣打包消耗点并记流水（真实记账：扣了才准）。"""
        note = self.quick_note_var.get()
        r = self._find_row_by_note(note) if note else None
        if r is None:
            messagebox.showwarning("提示", "请先在下拉框选择账号。", parent=self)
            return
        if r.role != "big":
            messagebox.showwarning("仅大号可用", "「已打包」只有大号可以操作，请切换到大号。", parent=self)
            return
        cost = float(self._read_param("pack_cost", DEFAULTS["pack_cost"]))
        try:
            cur = float(r.bal_var.get() or 0)
        except ValueError:
            cur = 0.0
        if cur < cost:
            if not messagebox.askyesno("余额不足",
                                       "大号当前 %g 点，打包需 %g 点，扣完会变成负数（欠费）。仍要记录吗？"
                                       % (cur, cost), parent=self):
                return
        self._log_manual(note, -cost, "打包-%g" % cost)
        self._auto_save()
        self._refresh_quick_hint("已记录：%s 打包 -%g 点；如实际没打包成功，请点「↩ 撤回」。" % (note, cost))

    def _open_manual_adjust(self):
        """手工补记一笔真实发生的加/减秒点（用于记错天数、漏记后端费等意外情况）。"""
        notes = [r.note_var.get().strip() or r.role_var.get()
                 for r in getattr(self, "rows", [])]
        if not notes:
            messagebox.showwarning("没有账号", "请先在「设置」里添加账号。", parent=self)
            return
        win = tk.Toplevel(self)
        win.title("手工补记秒点")
        win.configure(bg=C_SURFACE)
        win.transient(self)
        win.grab_set()
        win.resizable(False, False)
        body = tk.Frame(win, bg=C_SURFACE)
        body.pack(fill="both", expand=True, padx=18, pady=14)

        tk.Label(body, text="补记一笔真实发生的秒点变动", bg=C_SURFACE, fg=C_INK,
                 font=(FONT, 11, "bold")).grid(row=0, column=0, columnspan=2,
                                               sticky="w", pady=(0, 2))
        tk.Label(body, text="用于记错每日奖励天数、漏记复制后的后端扣费等；会正常计入余额、流水和方案统计。",
                 bg=C_SURFACE, fg=C_MUTED, font=(FONT, 9),
                 wraplength=360, justify="left").grid(row=1, column=0, columnspan=2,
                                                      sticky="w", pady=(0, 10))

        note_var = tk.StringVar(value=self.quick_note_var.get() or notes[0])
        dir_var = tk.StringVar(value="增加秒点（+）")
        amt_var = tk.StringVar(value="100")
        reason_var = tk.StringVar(value="补记每日登录奖励")

        def field(row, label, widget):
            tk.Label(body, text=label, bg=C_SURFACE, fg=C_MUTED,
                     font=(FONT, 9)).grid(row=row, column=0, sticky="w", pady=4)
            widget.grid(row=row, column=1, sticky="ew", pady=4)

        field(2, "账号", ttk.Combobox(body, textvariable=note_var, values=notes,
                                     state="readonly", width=26))
        field(3, "方向", ttk.Combobox(body, textvariable=dir_var,
                                     values=["增加秒点（+）", "扣减秒点（-）"],
                                     state="readonly", width=26))
        amount_entry = ttk.Entry(body, textvariable=amt_var, width=28)
        field(4, "点数", amount_entry)
        reason_box = ttk.Combobox(
            body, textvariable=reason_var, width=26,
            values=["补记每日登录奖励", "补扣复制产生的后端费", "补记点赞收益",
                    "补扣打包消耗", "其他（请填写原因）"])
        field(5, "原因", reason_box)
        tk.Label(body, text="增加：生成一批新秒点，按有效期到期；扣减：从最早到期的批次先扣。",
                 bg=C_SURFACE, fg=C_MUTED, font=(FONT, 8),
                 wraplength=360, justify="left").grid(row=6, column=0, columnspan=2,
                                                      sticky="w", pady=(8, 2))
        body.columnconfigure(1, weight=1)

        bfr = tk.Frame(win, bg=C_SURFACE)
        bfr.pack(fill="x", padx=18, pady=(0, 14))

        def submit():
            note = note_var.get().strip()
            r = self._find_row_by_note(note)
            if r is None:
                messagebox.showwarning("账号无效", "请选择一个有效账号。", parent=win)
                return
            try:
                amt = round(float(amt_var.get().strip()), 2)
            except Exception:
                messagebox.showwarning("点数无效", "请填写有效的点数，例如 100 或 20。", parent=win)
                return
            if amt <= 0:
                messagebox.showwarning("点数无效", "点数必须大于 0；增减方向请用上面的「方向」选择。", parent=win)
                return
            reason = reason_var.get().strip()
            if not reason or reason.startswith("其他"):
                messagebox.showwarning("请填写原因", "请填写这笔补记的原因，方便以后核对。", parent=win)
                return
            delta = amt if dir_var.get().startswith("增加") else -amt
            try:
                cur = float(r.bal_var.get() or 0)
            except ValueError:
                cur = 0.0
            real = delta
            if r.role != "big" and cur + delta < 0:
                real = round(-cur, 2)
            if cur + real < 0 and not messagebox.askyesno(
                    "会变成负数",
                    "补记后余额会变成 %g 点（负数）。仍要记录吗？" % round(cur + real, 2),
                    parent=win):
                return
            op = self._log_manual(note, real, "手工补记%+g（%s）" % (real, reason))
            if op is None:
                messagebox.showerror("记录失败", "没有找到对应账号，记录未保存。", parent=win)
                return
            self._auto_save()
            self._refresh_quick_hint(
                "已手工补记：%s %+g 点（%s）；已计入流水，如记错可点「↩ 撤回今天的记录」。"
                % (note, real, reason))
            win.destroy()

        ttk.Button(bfr, text="取消", command=win.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(bfr, text="记入流水", style="Primary.TButton",
                   command=submit).pack(side="right")
        amount_entry.focus_set()
        _center_window(win, parent=self)

    def on_quick_like(self):
        """已点赞20次：选中账号按 like_gain×like_per_day 加秒点，记7天到期。每号每天一次。"""
        note = self.quick_note_var.get()
        r = self._find_row_by_note(note) if note else None
        if r is None:
            messagebox.showwarning("提示", "请先在下拉框选择账号。", parent=self)
            return
        if self._has_today_op(note, "like"):
            self._refresh_quick_hint("⚠ %s 今天已记过点赞，一个号一天只能记一次；"
                                     "如记错了请点「撤回今天的记录」后再重新记录。" % note)
            return
        per = self._read_param("like_gain", DEFAULTS["like_gain"])
        cnt = int(self._read_param("like_per_day", DEFAULTS["like_per_day"]))
        gain = per * cnt
        if gain <= 0:
            messagebox.showwarning("参数异常", "每次点赞与每日点赞次数需为正数。", parent=self)
            return
        self._log_manual(note, gain, "已点赞%d次+%g" % (cnt, gain))
        self._auto_save()
        expire_days = int(self._read_param("expiry_days", DEFAULTS["expiry_days"]))
        self._refresh_quick_hint("已记录：%s 点赞 %d 次 +%g 点，这批秒点将于 %s 到期（%d天）。"
                                 % (note, cnt, gain,
                                    (datetime.date.today() + datetime.timedelta(days=expire_days)).isoformat(),
                                    expire_days))

    def on_quick_copy(self):
        """已复制大号作品：仅小号可点，每号每天一次；小号扣定价，大号加实收并记7天到期。"""
        note = self.quick_note_var.get()
        r = self._find_row_by_note(note) if note else None
        if r is None:
            messagebox.showwarning("提示", "请先在下拉框选择账号。", parent=self)
            return
        if r.role == "big":
            self._refresh_quick_hint("⚠「已复制大号作品」只有小号能操作；请切换到对应的小号再记录。")
            return
        if self._has_today_op(note, "copy"):
            messagebox.showwarning(
                "今天已经复制过",
                "%s 今天已经记过复制，一个号一天只能记一次。\n\n"
                "如果记错了，请点「↩ 撤回今天的记录」后再重新记录；\n"
                "如果只是想看今天复制了什么，可查看下方「上次复制」或「查看加减明细」。"
                % note, parent=self)
            return
        works = self._collect_works()
        if not works:
            messagebox.showwarning("没有作品", "请先在「大号作品」里添加作品。", parent=self)
            return
        limit = int(DEFAULTS["copy_limit"])
        copied_today = self._today_copied_works()
        # 按设定：每天只复制 1 笔；今天已经复制过（不管哪个号记的）就先别再加一笔
        if copied_today:
            turn = self._next_copy_turn()
            nxt = ("\n\n下一次轮到：%s 复制「%s」" % (turn[0], turn[1])) if turn else ""
            copy_entries = self._active_manual_entries(kind="copy")
            who = copy_entries[-1].get("note") if copy_entries else ""
            by = ("（由 %s 记录）" % who) if who else ""
            messagebox.showwarning(
                "今天已经复制过",
                "今天已经记过 1 笔复制：%s%s。\n\n"
                "按设定每天只复制 1 笔，明天再继续；如记错了，请点「↩ 撤回今天的记录」后再重新记录。%s"
                % ("、".join(sorted(copied_today)), by, nxt), parent=self)
            return
        avail = [w for w in works if w["copies"] < limit]
        if not avail:
            messagebox.showwarning("作品已满",
                                   "全部作品累计复制已达 %d 次，继续复制大号收不到秒点；请先点「发布应用」上新作品。"
                                   % limit, parent=self)
            return
        # 弹出选择作品
        choice = self._ask_copy_work(avail, limit, copied_today)
        if not choice:
            return
        work = choice
        price = self._read_param("work_price", DEFAULTS["work_price"])
        fee = self._read_param("copy_fee_pct", DEFAULTS["copy_fee_pct"])
        gain = round(price * (1 - fee / 100.0), 2)
        # 小号复制：小号扣定价；大号加实收并记收款批次（同一 op_id 便于整笔撤回）
        op_id = self._log_manual(note, -price, "复制%s-%g" % (work["name"], price),
                                 work_name=work["name"])
        big_note = None
        for rr in self.rows:
            if rr.role == "big":
                big_note = rr.note_var.get().strip() or rr.role_var.get()
                break
        if big_note:
            self._log_manual(big_note, gain, "收款:%s(来自%s)" % (work["name"], note),
                             big_gain=gain, work_name=work["name"], from_note=note,
                             op_id=op_id)
        # 作品累计次数+1
        for w in self.work_rows:
            if (w.name_var.get().strip() or "作品") == work["name"]:
                try:
                    cp = int(w.copies_var.get() or 0)
                except ValueError:
                    cp = 0
                self._binding_saves = True
                try:
                    w.copies_var.set(str(cp + 1))
                finally:
                    self._binding_saves = False
                break
        self._refresh_work_status()
        self._auto_save()
        expire_days = int(self._read_param("expiry_days", DEFAULTS["expiry_days"]))
        self._refresh_quick_hint("已记录：%s 复制「%s」-%g 点；大号 +%g 点，将于 %s 到期（%d天）；"
                                 "作品累计 %d 次。"
                                 % (note, work["name"], price, gain,
                                    (datetime.date.today() + datetime.timedelta(days=expire_days)).isoformat(),
                                    expire_days, work["copies"] + 1))

    def on_undo_quick(self):
        """撤回当前账号今天记错的一笔快捷操作（点赞 / 复制 / 发布应用）。"""
        note = self.quick_note_var.get()
        if not note:
            messagebox.showwarning("提示", "请先在下拉框选择账号。", parent=self)
            return
        entries = self._active_manual_entries(note=note)
        groups = {}
        for e in entries:
            k = self._op_kind(e)
            if k == "income":  # 大号收款跟随复制那笔一起撤回，不单独列出
                continue
            key = str(e.get("op_id") or ("seq%s" % e.get("seq")))
            groups.setdefault(key, []).append(e)
        if not groups:
            self._refresh_quick_hint("当前账号今天没有可撤回的记录；只有点过快捷操作后才能撤回。")
            return
        picked = self._ask_undo_group(groups, note)
        if not picked:
            return
        title = str(picked[0].get("reason", ""))[:28]
        if not messagebox.askyesno(
                "确认撤回",
                "确定撤回「%s」这笔记录吗？\n\n"
                "对应账号的秒点会反向调整；复制会退回大号收款与作品累计次数；"
                "发布应用会删除尚未使用的新作品。原操作记录不会删除，明细里会保留两笔供核对。"
                % title, parent=self):
            return
        self._apply_undo_group(picked)

    def _ask_undo_group(self, groups, note):
        """列出当前账号今天可撤回的操作，返回用户选中的那一组记录。"""
        win = tk.Toplevel(self)
        win.title("撤回今天的快捷操作")
        win.transient(self)
        win.grab_set()
        win.resizable(False, False)
        tk.Label(win, text="%s 今天已记录的操作（选一笔撤回）" % note,
                 font=(FONT, 11, "bold"), bg=C_SURFACE, fg=C_INK).pack(padx=18, pady=(14, 6))
        tk.Label(win, text="撤回后原记录保留，另记一笔反向流水；已过期的秒点不会回来。",
                 font=(FONT, 9), bg=C_SURFACE, fg=C_MUTED).pack(padx=18, pady=(0, 8))
        lb = tk.Listbox(win, width=58, height=min(8, max(3, len(groups) + 1)),
                        font=(FONT, 10), bg="#FFFFFF", fg=C_INK,
                        highlightbackground=C_BORDER)
        labels = []
        for key, es in groups.items():
            head = es[0]
            ts = str(head.get("ts", ""))[11:16] or "—"
            kind = self._op_kind(head)
            kind_cn = {"like": "点赞", "copy": "复制", "publish": "发布",
                       "pack": "打包", "manual": "补记"}.get(kind, kind)
            total = 0.0
            for e in es:
                try:
                    total += float(e.get("delta", 0))
                except Exception:
                    pass
            labels.append("%s  %-4s  %s  %+g 点" % (
                ts, kind_cn, str(head.get("reason", ""))[:26], total))
            lb.insert("end", labels[-1])
        lb.pack(padx=18, pady=4)
        if labels:
            lb.selection_set(0)
        bfr = tk.Frame(win)
        bfr.pack(pady=(8, 14))
        result = {"picked": None}

        def _ok():
            sel = lb.curselection()
            if not sel:
                return
            result["picked"] = groups[list(groups.keys())[int(sel[0])]]
            win.destroy()

        ttk.Button(bfr, text="撤回选中这笔", style="Primary.TButton", command=_ok).pack(side="left", padx=6)
        ttk.Button(bfr, text="取消", command=win.destroy).pack(side="left")
        _center_window(win, parent=self)
        self.wait_window(win)
        return result["picked"]

    @staticmethod
    def _undo_work_name(e):
        name = str(e.get("work_name") or "")
        if name:
            return name
        reason = str(e.get("reason", ""))
        if reason.startswith("复制"):
            return reason[2:].rsplit("-", 1)[0].replace("（大号自复制不计收款）", "")
        return ""

    def _apply_undo_group(self, picked):
        """按组反向改余额 / 批次 / 作品次数，逐笔追加撤回流水（不覆盖原记录）。"""
        op_ids = {str(e.get("op_id") or "") for e in picked if e.get("op_id")}
        related = []
        for e in list(getattr(self, "change_log", []) or []):
            if e in picked:
                related.append(e)
            elif str(e.get("op_id") or "") in op_ids and e.get("source") == "manual":
                related.append(e)  # 大号收款跟随复制那笔一起回退
        mark = str(picked[0].get("op_id") or ("seq%s" % picked[0].get("seq")))
        today = datetime.date.today()
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        totals = {}
        for e in related:
            try:
                totals[e.get("note", "")] = totals.get(e.get("note", ""), 0.0) + float(e.get("delta", 0))
            except Exception:
                pass
        news = {}
        self._binding_saves = True
        try:
            for n, total in totals.items():
                r = self._find_row_by_note(n)
                if r is None:
                    continue
                try:
                    cur = float(r.bal_var.get() or 0)
                except ValueError:
                    cur = 0.0
                newv = round(cur - total, 2)
                self._set_bal(r, newv)
                news[n] = (cur, newv)
        finally:
            self._binding_saves = False
        undo_entries = []
        for e in related:
            n = e.get("note", "")
            before, after = news.get(n, (0.0, 0.0))
            try:
                delta = -float(e.get("delta", 0))
            except Exception:
                delta = 0.0
            undo_entries.append({
                "ts": now, "day": today.day, "note": n, "delta": round(delta, 2),
                "before": round(before, 2), "after": after, "login_delta": 0,
                "reason": "撤回：%s" % e.get("reason", ""), "direction": "撤回",
                "source": "undo", "undo_of": mark,
                "work_name": e.get("work_name", ""),
            })
        self._append_change_log(undo_entries)
        # 台账回滚：该操作新增的批次整批作废；当初扣掉的量精确补回原批次
        for e in related:
            self._ledger_remove_op(e.get("op_id"))
        for e in related:
            self._ledger_restore(e.get("consumed"))
        # 从「即将过期秒点」池扣掉的量按原到期日加回，保持手填字段与台账一致
        for e in related:
            took = float(e.get("expire_field_taken", 0) or 0)
            if took > 0.004:
                self._restore_expire_field(e.get("note", ""), took,
                                           e.get("expire_field_at", ""))
        # 大号收款批次作废（明细里仍可见，标注已撤回）
        for b in getattr(self, "manual_batches", []):
            if str(b.get("op_id") or "") in op_ids:
                b["revoked"] = True
        # 作品累计次数 / 发布的新作品回退
        tips = []
        for w in list(getattr(self, "work_rows", [])):
            wname = w.name_var.get().strip()
            if not wname:
                continue
            if any(str(e.get("created_work") or "") == wname for e in picked):
                try:
                    cp = int(w.copies_var.get() or 0)
                except ValueError:
                    cp = 0
                if cp == 0:
                    w.frame.destroy()
                    self.work_rows.remove(w)
                    tips.append("已删除新作品「%s」" % wname)
                else:
                    tips.append("「%s」已产生复制记录，保留作品、仅回退秒点" % wname)
                continue
            minus = sum(1 for e in picked
                        if self._op_kind(e) == "copy" and self._undo_work_name(e) == wname)
            if minus:
                try:
                    cp = int(w.copies_var.get() or 0)
                except ValueError:
                    cp = 0
                w.copies_var.set(str(max(0, cp - minus)))
                tips.append("「%s」累计次数 -%d" % (wname, minus))
        self._refresh_work_status()
        self._refresh_account_combo()
        self._auto_save()
        extra = ("；" + "，".join(tips)) if tips else ""
        self._refresh_today_panel()   # 撤回改了余额，立即重绘今日页（与快捷操作一致）
        try:
            self._refresh_overview()   # 同步刷新顶部指标卡（即将过期秒点随撤回还原）
        except Exception:
            pass
        self._refresh_quick_hint("已撤回：%s（原记录保留，明细中可核对反向流水）%s。"
                                 % (str(picked[0].get("reason", ""))[:30], extra))

    def _ask_copy_work(self, avail, limit, copied_today=None):
        """简易对话框：选择一个作品（含当前累计次数），返回该作品 dict。
        copied_today: 今天已被其他号复制过的作品名——规则要求一天一个作品只被一个号复制。"""
        copied_today = copied_today or set()
        win = tk.Toplevel(self)
        win.title("选择复制的作品")
        win.transient(self)
        win.grab_set()
        win.resizable(False, False)
        tk.Label(win, text="选择小号刚复制的大号作品", font=(FONT, 11, "bold"),
                 bg=C_SURFACE, fg=C_INK).pack(padx=18, pady=(14, 6))
        tk.Label(win, text="累计已满 %d 次的作品不会出现在列表里（复制也收不到点）。" % limit,
                 font=(FONT, 9), bg=C_SURFACE, fg=C_MUTED).pack(padx=18, pady=(0, 2))
        if copied_today:
            tk.Label(win, text="今天已复制过的作品不再列出：%s（按设定每天只复制 1 笔）"
                     % "、".join(sorted(copied_today)),
                     font=(FONT, 9), bg=C_SURFACE, fg="#B54708", wraplength=380,
                     justify="left").pack(padx=18, pady=(0, 6))
        # 上次复制（哪个号 → 哪个作品），方便换号换作品、避免重复
        recs = self._copy_records()
        if recs:
            lc = recs[0]
            tk.Label(win, text="上次复制：%s → 「%s」（%s）" % (
                lc.get("note", ""), lc.get("work_name", ""), self._short_ts(lc.get("ts", ""))),
                font=(FONT, 9), bg=C_SURFACE, fg=C_INK,
                wraplength=380, justify="left").pack(padx=18, pady=(0, 6))
        turn = self._next_copy_turn()
        cur_note = self.quick_note_var.get()
        if turn:
            tip = "按设定今天轮到 %s 复制「%s」" % (turn[0], turn[1])
            if cur_note and cur_note != turn[0]:
                tip += "；你现在记的是 %s（也可以，只是顺序会跟着你记的往后走）" % cur_note
            tk.Label(win, text=tip, font=(FONT, 9), bg=C_SURFACE, fg="#067647",
                     wraplength=380, justify="left").pack(padx=18, pady=(0, 6))
        last_by_work = {}
        for e in recs:
            wn = e.get("work_name", "")
            if wn and wn not in last_by_work:
                last_by_work[wn] = e.get("note", "")
        # 按设定该复制的作品排在最前并标注，照着点即可
        want = turn[1] if turn else ""
        if want:
            avail = sorted(avail, key=lambda w: 0 if w["name"] == want else 1)
        opts = []
        for w in avail:
            who = last_by_work.get(w["name"])
            flag = "· 按设定" if (want and w["name"] == want) else (
                "· 上次 %s 复制" % who if who else "")
            opt = "%s（已复制 %d 次%s）" % (w["name"], w["copies"], flag)
            opts.append(opt)
        name_to_opt = {w["name"]: o for w, o in zip(avail, opts)}
        cb = ttk.Combobox(win, values=opts, state="readonly", width=28)
        cb.set(opts[0])
        cb.pack(padx=18, pady=4)
        bfr = tk.Frame(win)
        bfr.pack(pady=(8, 14))
        result = {"work": None}

        def _ok():
            chosen = cb.get()
            for w in avail:
                if name_to_opt.get(w["name"]) == chosen:
                    result["work"] = w
                    break
            win.destroy()

        ttk.Button(bfr, text="确定", style="Primary.TButton", command=_ok).pack(side="left", padx=6)
        ttk.Button(bfr, text="取消", command=win.destroy).pack(side="left")
        _center_window(win, parent=self)  # 内容自适应后相对主窗口居中
        self.wait_window(win)
        return result["work"]

    def _refresh_work_combo(self):
        self._refresh_quick_hint()

    # ---- 账号行管理 ----
    def add_row(self, role, idx, note, balance, login_claimed,
                expire_amount=0, expire_at=""):
        row = AccountRow(self.acc_list, role, idx, note, balance, login_claimed,
                         on_delete=lambda r=None: None,
                         expire_amount=expire_amount, expire_at=expire_at,
                         on_expire_change=self._on_manual_expire_edit,
                         on_pick_expire_date=self._open_expire_calendar)
        row.frame.pack(fill="x", pady=4)
        if role == "small":
            row.frame.configure  # noqa
            # 重新绑定删除命令，带上自身引用
            for w in row.frame.winfo_children():
                pass
        self.rows.append(row)
        self._bind_row_saves(row)
        return row

    def add_small(self):
        self.small_counter += 1
        row = self.add_row("small", self.small_counter, "小号%d" % self.small_counter, 0, 0)
        # 找到删除按钮并绑定
        btn = row.frame.grid_slaves(row=0, column=7)
        if btn:
            btn[0].configure(command=lambda rr=row: self.delete_row(rr))
        self._schedule_save()

    def delete_row(self, row):
        if row in self.rows:
            note = row.note_var.get().strip()
            self.rows.remove(row)
            row.frame.destroy()
            if note:
                self.ledger.pop(note, None)   # 删号同时清掉它的批次台账
            self._schedule_save()

    def _load_defaults(self):
        self._binding_saves = True
        try:
            self._load_defaults_inner()
        finally:
            self._binding_saves = False

    def _load_defaults_inner(self):
        for r in list(self.rows):
            r.frame.destroy()
        self.rows = []
        self.small_counter = 0
        self.adopted_plan = None   # 重置账号=放弃已采用方案，避免主页面显示旧安排
        self.ledger = {}           # 重置账号同时清空秒点批次台账
        self.ledger_settle_date = None
        self.add_row("big", 0, "大号", 0, 0)
        for i in range(3):
            self.add_small()
        for k, v in DEFAULTS.items():
            if k in self.param_vars:
                self.param_vars[k].set(str(v))
        # 重建作品列表（默认4个）
        for w in list(getattr(self, "work_rows", [])):
            w.frame.destroy()
        self.work_rows = []
        for i in range(4):
            self.add_work(name="作品%d" % (i + 1), copies=0)
        self._refresh_account_combo()
        self.today_done_var.set(False)
        self.pack_today_var.set(False)
        # 重置账号：新号从 0 天起算，今天不重复补登录奖励（明天开始自动领）
        self.login_settle_date = datetime.date.today().isoformat()
        self._refresh_login_hint()
        self._refresh_date_bar()

    # ---- 数据收集 ----
    def collect(self):
        accounts = [r.to_dict() for r in self.rows]
        p = {}
        for k, _ in PARAM_LABELS:
            raw = self.param_vars[k].get().strip()
            try:
                val = float(raw)
            except ValueError:
                raise ValueError("参数「%s」必须是数字。" % dict(PARAM_LABELS)[k])
            p[k] = int(val) if val == int(val) else val
        # 日期上下文按「今天是否已操作」实时重建，规划天数忽略配置旧值
        self.ctx = month_context(today_done=self.today_done_var.get())
        # 复制轮换起点跟着最后一次真实操作走（方案排期与快捷提示同一口径）
        self.ctx["last_copy"] = self._last_copy_pair()
        # 快到期优先：最近三天有秒点过期的小号提到轮换起点，避免浪费
        small_notes = [r.note_var.get().strip() or r.role_var.get()
                       for r in self.rows if r.role == "small"]
        all_notes = [r.note_var.get().strip() or r.role_var.get() for r in self.rows]
        soon = self._soon_expire(all_notes, within=3)
        self.ctx["start_note"] = priority_start_note(small_notes, soon, within=3)
        self.ctx["soon_expire"] = soon
        p["plan_days"] = self.ctx["plan_days"]
        return accounts, p

    # ---- 事件 ----
    def _make_plan_snapshot(self):
        """按当前界面生成一份完整方案快照（不弹窗、不采用）。"""
        accounts, p = self.collect()
        works = self._collect_works()
        today_ops = self._today_manual_ops()       # 今日已手动操作（记录只读，永久保留）
        # 大号手动收款批次：已撤回的不再参与方案到期提醒
        manual_batches = [b for b in (getattr(self, "manual_batches", []) or [])
                          if not b.get("revoked")]
        text, rows, _sections, actions, balance_curve, login_curve, expiry, work_copy_curve = build_plan(
            accounts, p, self.ctx, pack_on_start=self.pack_today_var.get(), works=works,
            today_ops=today_ops, manual_batches=manual_batches)
        self.last_rows = rows
        c = self.ctx
        return {
            "year": c["year"], "month": c["month"],
            "start_day": c["start_day"], "end_day": c["days_in_month"],
            "text": text,                       # 完整方案全文，供「查看当前方案」随时回看
            "rows": rows,                       # 明细行，供查看时导出 CSV
            "actions": {str(d): dict(v) for d, v in actions.items()},
            "balance_curve": {str(d): dict(v) for d, v in balance_curve.items()},
            "login_curve": {str(d): dict(v) for d, v in login_curve.items()},
            "expiry_info": {k: [list(b) for b in v] for k, v in expiry.items()},
            "start_bal": {a["note"]: float(a["balance"]) for a in accounts},
            "start_login": {a["note"]: int(a.get("login_claimed", 0)) for a in accounts},
            "expire_today": {a["note"]: bool(a.get("expire_today", False)) for a in accounts},
            "expire_amount": {a["note"]: float(a.get("expire_amount", 0) or 0) for a in accounts},
            "expire_at": {a["note"]: str(a.get("expire_at", "") or "") for a in accounts},
            "login_cap": int(p["login_days_cap"]),
            "login_bonus": float(p["login_bonus"]),
            "packed_on_start": bool(self.pack_today_var.get()),
            "works": works,                     # 方案采用时的作品快照（名称/累计次数）
            "work_copy_curve": {str(d): dict(v) for d, v in work_copy_curve.items()},
            "today_ops": today_ops,             # 今日已手动操作（生成时用于首日跳过）
            "manual_batches": [dict(b) for b in manual_batches],  # 大号收款批次快照
        }

    def on_generate(self):
        try:
            self.pending_plan = self._make_plan_snapshot()
            self._auto_save()  # 生成时顺手保存，改动即时落盘
            self._show_plan(self.pending_plan["text"])  # 独立窗口单页完整展示
        except Exception as e:
            messagebox.showerror("无法生成方案", str(e))

    def on_quick_adopt(self):
        """最少操作：一次点击生成并采用，主页面立即显示今日安排与速览。"""
        if getattr(self, "adopted_plan", None) and not messagebox.askyesno(
                "提示", "已有采用中的方案，一键生成并采用会替换它。继续吗？", parent=self):
            return
        try:
            self.pending_plan = self._make_plan_snapshot()
            self._apply_plan(self.pending_plan)
            messagebox.showinfo(
                "已一键采用",
                "方案已生成并采用。主页面今天就能看到每个号该做什么、净变动、到期时间和打包机会。\n"
                "想看完整方案点「查看当前方案」，想逐笔核对点「查看加减明细」，都不用重新生成。",
                parent=self)
        except Exception as e:
            messagebox.showerror("无法生成并采用", str(e))

    # ---- 方案独立页面：一页看完整方案，不拆分页签 ----
    def _show_plan(self, text, adopted=False):
        """adopted=True 表示回看已采用的方案：只读，不显示「确认采用」避免误重置进度。"""
        if hasattr(self, "plan_tip") and not self.plan_tip.winfo_ismapped():
            self.plan_tip.pack(fill="x")
        win = getattr(self, "plan_win", None)
        if win is not None and win.winfo_exists():
            # 已打开则刷新同一个窗口，避免堆一堆窗口
            txt = self.plan_text
            txt.configure(state="normal")
            txt.delete("1.0", "end")
            txt.insert("1.0", text)
            txt.configure(state="disabled")
            txt.yview_moveto(0)
            self._after_plan_shown(text, adopted)
            win.lift()
            win.focus_set()
            return

        win = tk.Toplevel(self)
        self.plan_win = win
        win.configure(bg=C_BG)
        win.geometry("1040x860")
        win.minsize(760, 560)
        _center_window(win, parent=self, width=1040, height=860)  # 相对主窗口居中

        bar = tk.Frame(win, bg=C_SURFACE, highlightthickness=1,
                       highlightbackground=C_BORDER)
        bar.pack(fill="x")
        brow = tk.Frame(bar, bg=C_SURFACE)
        brow.pack(fill="x", padx=16, pady=10)
        tk.Label(brow, text="方案", bg=C_SURFACE, fg=C_INK,
                 font=(FONT, 12, "bold")).pack(side="left", padx=(0, 14))
        self.plan_status_var = tk.StringVar()
        ttk.Label(brow, textvariable=self.plan_status_var,
                  style="Muted.TLabel").pack(side="left")
        ttk.Button(brow, text="关闭", command=self._close_plan).pack(side="right", padx=3)
        ttk.Button(brow, text="复制全文", command=self._copy_plan).pack(side="right", padx=3)
        ttk.Button(brow, text="导出明细CSV",
                   command=self.on_export).pack(side="right", padx=3)
        self._adopt_btn = ttk.Button(brow, text="确认采用此方案",
                                     style="Primary.TButton", command=self._adopt_plan)

        body = tk.Frame(win, bg=C_BG)
        body.pack(fill="both", expand=True, padx=12, pady=12)
        txt = scrolledtext.ScrolledText(body, wrap="word", font=(FONT, 10),
                                        bg=C_SURFACE, fg=C_INK,
                                        insertbackground=C_PRIMARY,
                                        padx=18, pady=14, spacing1=2, spacing3=3,
                                        highlightthickness=1,
                                        highlightbackground=C_BORDER, relief="flat")
        txt.pack(fill="both", expand=True)
        txt.insert("1.0", text)
        txt.configure(state="disabled")  # 只读，防止误改方案
        self.plan_text = txt
        win.protocol("WM_DELETE_WINDOW", self._close_plan)
        win.after(80, lambda: (win.lift(), win.focus_set()))
        self._after_plan_shown(text, adopted)

    def _after_plan_shown(self, text, adopted):
        """根据生成/查看两种模式，调整标题、状态栏、按钮与导出明细来源。"""
        if adopted:
            plan = getattr(self, "adopted_plan", None)
            self._plan_export_rows = (plan or {}).get("rows") or self.last_rows
            btn = getattr(self, "_adopt_btn", None)
            if btn is not None:
                btn.pack_forget()   # 查看模式不提供「确认采用」，防止重置推进进度
            self.plan_win.title("当前方案 - %s" % APP_NAME)
            stamp = (plan or {}).get("adopted_at", "")
            self.plan_status_var.set("当前已采用的方案%s ｜ 只读回看，不影响方案执行" %
                                     ("（采用于 %s）" % stamp if stamp else ""))
        else:
            self._plan_export_rows = self.last_rows
            btn = getattr(self, "_adopt_btn", None)
            if btn is not None:
                btn.pack(side="right", padx=3)
            self.plan_win.title("方案 - %s" % APP_NAME)
            self.plan_status_var.set("方案生成时间：%s ｜ 确认采用后主页面每日显示各号操作" %
                                     datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

    def _detail_view_mode(self):
        """当前逐笔视图设置：(group, scope) = (按日期/按账号, 全部/只看已发生)。"""
        g = getattr(self, "detail_group_var", None)
        s = getattr(self, "detail_scope_var", None)
        return (g.get() if g else "day", s.get() if s else "done")

    # 流水操作大类：把 direction/reason 归一成十来个用户看得懂的类别，用于明细筛选
    FLOW_CATEGORY_ORDER = [
        "登录奖励", "点赞", "复制扣款", "复制收款", "发布应用", "打包",
        "后端费", "到期流失", "手工补记", "手动调整", "撤回", "方案推进/回退", "其它",
    ]

    def _flow_category(self, e):
        """单条流水 -> 操作大类（互斥，顺序匹配）。"""
        reason = str(e.get("reason", "") or "")
        direction = str(e.get("direction", "") or "")
        source = str(e.get("source", "") or "")
        if e.get("void"):
            return "其它"
        if source == "undo" or direction == "撤回" or "撤回" in reason:
            return "撤回"
        if source == "adjust" or direction == "手动调整" or "手动调整" in reason:
            return "手动调整"
        if "手工补记" in reason:
            return "手工补记"
        if "后端" in reason:
            return "后端费"
        if "到期" in reason or "过期" in reason or "流失" in reason:
            return "到期流失"
        if "打包" in reason:
            return "打包"
        if "发布" in reason:
            return "发布应用"
        if "收款" in reason:
            return "复制收款"
        if "复制" in reason:
            return "复制扣款"
        if "点赞" in reason:
            return "点赞"
        if "登录" in reason:
            return "登录奖励"
        if direction in ("推进", "回退"):
            return "方案推进/回退"
        return "其它"

    def _detail_accounts(self):
        """明细账号下拉选项：当前界面账号优先，再补历史流水里出现过的账号。"""
        out = []
        for r in getattr(self, "rows", []):
            n = r.note_var.get().strip() or r.role_var.get()
            if n and n not in out:
                out.append(n)
        for e in (getattr(self, "change_log", []) or []):
            n = str(e.get("note", "") or "")
            if n and n not in out:
                out.append(n)
        return out

    def _filtered_change_log(self):
        """按【账号 -> 操作大类】两级筛选实际流水，返回 (筛选后列表, 账号, 大类)。"""
        log = getattr(self, "change_log", []) or []
        acc = getattr(self, "detail_account_var", None)
        acc = acc.get() if acc else "全部账号"
        cat = getattr(self, "detail_cat_var", None)
        cat = cat.get() if cat else "全部操作"
        out = []
        for e in log:
            if acc != "全部账号" and str(e.get("note", "") or "") != acc:
                continue
            if cat != "全部操作" and self._flow_category(e) != cat:
                continue
            out.append(e)
        return out, acc, cat

    def _on_detail_account_changed(self, *args):
        """账号变了：把「操作」下拉收敛到该账号实际出现过的大类，并重置为全部操作。"""
        acc = getattr(self, "detail_account_var", None)
        acc = acc.get() if acc else "全部账号"
        log = getattr(self, "change_log", []) or []
        cats = set()
        for e in log:
            if acc != "全部账号" and str(e.get("note", "") or "") != acc:
                continue
            cats.add(self._flow_category(e))
        opts = [c for c in self.FLOW_CATEGORY_ORDER if c in cats]
        self.detail_cat_var.set("全部操作")
        cb = getattr(self, "detail_cat_cb", None)
        if cb is not None:
            cb["values"] = ["全部操作"] + opts
        self._refresh_detail_text()

    def _current_plan_day(self, plan):
        """方案推进到哪一天（今天/昨天收盘），用于「只看已发生」过滤。"""
        if not plan:
            return None
        try:
            last = plan.get("last_advance_day")
            if last is not None:
                return int(last)
        except Exception:
            pass
        return None

    def _build_change_detail_text(self):
        """组装「加减明细」全文：当前余额 → 预期对照 → 逐笔核对 → 实际记录。"""
        lines = []
        W = 76
        lines.append("=" * W)
        lines.append("秒点加减明细（与平台余额逐笔核对）")
        lines.append("生成时间：%s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        lines.append("=" * W)

        plan = getattr(self, "adopted_plan", None) or getattr(self, "pending_plan", None)

        # ---- 一、当前各号秒点（界面现值，核对基准） ----
        lines.append("")
        lines.append("【一】当前各号秒点（界面现值 —— 核对基准）")
        lines.append("-" * W)
        cur = {}
        for r in getattr(self, "rows", []):
            try:
                bal = float(r.bal_var.get() or 0)
            except ValueError:
                bal = 0.0
            note = r.note_var.get().strip() or r.role_var.get()
            cur[note] = bal
            mark = "  ⚠负数" if bal < 0 else ""
            lines.append("  %s%s 点%s" % (_pad(note, 14), _pad("%g" % bal, 10, "right"), mark))
            # 附真实台账批次：与平台【秒点详情】逐批对照（真实记账模式，获得/到期日可信）
            for b in self._ledger_active(note):
                lines.append("      ↳ %s点（获得 %s → 到期 %s）" % (
                    _pad("%g" % float(b.get("remaining", 0)), 5),
                    b.get("date", "?"), b.get("expire", "?")))

        # ---- 二、方案预期 vs 当前（解释为什么对不上） ----
        lines.append("")
        lines.append("【二】方案预期 vs 当前（为什么数字会不一样）")
        lines.append("-" * W)
        if not plan:
            lines.append("  （尚未采用方案，无可对照的预期值。）")
        else:
            py, pm = int(plan["year"]), int(plan["month"])
            ps, pe = int(plan["start_day"]), int(plan["end_day"])
            curday = self._current_plan_day(plan)
            start_bal = plan.get("start_bal", {}) or {}
            bal_curve = plan.get("balance_curve", {}) or {}
            lines.append("  方案区间：%d月%d日～%d日 ｜ 采用时间：%s ｜ 推进到：%s" % (
                pm, ps, pe, plan.get("adopted_at", "—"),
                ("%d日收盘" % curday) if curday is not None else "起始前"))
            lines.append("  %s  %s  %s  %s" % (
                _pad("账号", 14), _pad("方案起始", 12, "right"),
                _pad("方案该日预期", 14, "right"), _pad("当前实际", 10, "right")))
            for r in getattr(self, "rows", []):
                note = r.note_var.get().strip() or r.role_var.get()
                if note not in start_bal:
                    continue
                sb = start_bal.get(note)
                expect = None
                if curday is not None:
                    expect = self._curve_value(bal_curve, curday, note, sb)
                lines.append("  %s  %s  %s  %s" % (
                    _pad(note, 14),
                    _pad(("%g" % float(sb)) if sb is not None else "—", 12, "right"),
                    _pad(("%g" % float(expect)) if expect is not None else "—", 14, "right"),
                    _pad("%g" % cur.get(note, 0), 10, "right")))
            lines.append("  说明：真实记账模式下软件不会按方案自动加秒点，收入只在快捷操作/登录")
            lines.append("        奖励时增加；方案预期仅为当初的模拟值，以【一】当前真实值为准。")
            if curday is None:
                lines.append("  ⚠ 方案推进标记为「起始前」：当前值就是你填的起始余额，方案当天动作尚未计入。")
        rows = (plan.get("rows") if plan else None) or getattr(self, "last_rows", None)
        data = []
        if rows:
            header = rows[0] if rows and isinstance(rows[0], list) else []
            data = rows[1:] if header and str(header[0]).startswith("日期") else rows

        # ---- 三、逐笔核对表（可切换按日期/账号分组、只看已发生/全部） ----
        lines.append("")
        group, scope = self._detail_view_mode()
        scope_txt = "只看已发生" if scope == "done" else "全部（含未发生）"
        lines.append("【三】方案逐笔核对（%s / %s）" %
                     ("按日期分组" if group == "day" else "按账号分组", scope_txt))
        lines.append("-" * W)
        if not data:
            lines.append("  （暂无方案明细，请先生成方案。）")
        else:
            curday = self._current_plan_day(plan)
            if scope == "done" and curday is not None:
                shown = [r for r in data if int(r[0]) <= curday]
            elif scope == "done":
                shown = []
            else:
                shown = data
            if not shown:
                lines.append("  （方案当天动作尚未计入；点「全部(含未发生)」可查看完整计划。）")
            else:
                # 从方案起始余额逐笔重算余额链：旧快照里存的余额是「日终回填」的坏值，
                # 直接用每笔「变动」累加才能给出「上笔→变动→本笔」自洽的一串数。
                start_bal = (plan.get("start_bal", {}) or {}) if plan else {}
                running = {}
                def _base(note, fallback):
                    if note in running:
                        return running[note]
                    return float(start_bal.get(note, fallback))
                if group == "day":
                    by_day = {}
                    for row in shown:
                        by_day.setdefault(int(row[0]), []).append(row)
                    for d in sorted(by_day):
                        acts = (plan.get("actions", {}) or {}).get(str(d), {}) if plan else {}
                        tag = "  ★周日休息日" if any("静默" in a for a in acts.values()) else ""
                        lines.append("  ── %d日%s" % (d, tag))
                        for row in by_day[d]:
                            role, note, action, amt = row[1], row[2], row[3], float(row[4])
                            base = _base(note, float(row[5]) - amt)
                            bal = round(base + amt, 2)
                            running[note] = bal
                            mark = "  ⚠负" if bal < 0 else ""
                            lines.append("     %s %s %s %s%s" %
                                         (_pad(role, 5), _pad(note, 12), _pad(action, 30),
                                          _pad("%s → %+g → %s" % ("%g" % base, amt, "%g" % bal), 26),
                                          mark))
                else:
                    by_note = {}
                    for row in shown:
                        by_note.setdefault(row[2], []).append(row)
                    for note in sorted(by_note):
                        lines.append("  ── %s" % note)
                        base = float(start_bal.get(note, 0)) if plan else 0.0
                        for row in sorted(by_note[note], key=lambda x: int(x[0])):
                            day, amt = int(row[0]), float(row[4])
                            bal = round(base + amt, 2)
                            mark = "  ⚠负" if bal < 0 else ""
                            lines.append("     %s %s %s%s" %
                                         (_pad("%d日" % day, 5), _pad(row[3], 30),
                                          _pad("%s → %+g → %s" % ("%g" % base, amt, "%g" % bal), 26),
                                          mark))
                            base = bal

        # ---- 四、实际加减记录（推进/回退时真实改了多少）----
        # v1.25.16：支持「先选账号 → 再选操作大类」两级筛选，避免所有账号流水混在一起太杂。
        lines.append("")
        lines.append("【四】软件实际加减记录（每日推进 / 自动登录 / 快捷操作 / 撤回时真实改到余额上的数）")
        log_all = getattr(self, "change_log", None) or []
        shown_log, f_acc, f_cat = self._filtered_change_log()
        filt = []
        if f_acc != "全部账号":
            filt.append("账号=%s" % f_acc)
        if f_cat != "全部操作":
            filt.append("操作=%s" % f_cat)
        if filt:
            lines.append("  当前筛选：%s ｜ 命中 %d 条（全部 %d 条）" %
                         (" · ".join(filt), len(shown_log), len(log_all)))
        else:
            lines.append("  当前筛选：全部账号 · 全部操作 ｜ 共 %d 条" % len(log_all))
        lines.append("  说明：撤回不删除原记录，而是另记一笔「撤回」反向流水；两笔净额为 0，便于逐笔核对。")
        lines.append("-" * W)
        if not isinstance(log_all, list) or not log_all:
            lines.append("  （暂无记录。采用方案后跨天，或勾选/取消「今天已操作」，这里会逐条记录。）")
            lines.append("  提示：旧版本采用或手工填写的余额没有逐笔记录，属正常现象。")
        elif not shown_log:
            lines.append("  （该筛选条件下没有流水，请换账号或操作类型。）")
        else:
            tail = shown_log[-80:]
            for e in tail:
                try:
                    lines.append("  %s  %s月%s日  %-10s %+8s 点  %s → %s  [%s]  %s%s" % (
                        e.get("ts", ""), plan.get("month", "") if plan else "",
                        e.get("day", ""), e.get("note", ""),
                        ("%g" % float(e.get("delta", 0))),
                        ("%g" % float(e.get("before", 0))),
                        ("%g" % float(e.get("after", 0))),
                        e.get("direction", ""), e.get("reason", ""),
                        "  【旧版误扣·已作废】" if e.get("void") else
                        ("  ⚠负" if float(e.get("after", 0)) < 0 else "")))
                except Exception:
                    continue
            if len(shown_log) > 80:
                lines.append("  （仅显示最近 80 条，当前筛选命中 %d 条，全部 %d 条存档。）" %
                             (len(shown_log), len(log_all)))
            else:
                lines.append("  （当前筛选命中 %d 条，全部 %d 条存档。）" %
                             (len(shown_log), len(log_all)))
        lines.append("")

        # ---- 五、大号收款批次（快捷操作产生，带7天到期） ----
        lines.append("【五】大号收款批次（小号复制产生，按发生日+有效期到期）")
        lines.append("-" * W)
        mb = getattr(self, "manual_batches", [])
        if not isinstance(mb, list) or not mb:
            lines.append("  （暂无记录。点「已复制大号作品」后，大号收到的秒点会按笔记录发生日与到期时间。）")
        else:
            today = datetime.date.today()
            for b in mb[-80:]:
                try:
                    exp = _expire_date(b["expire"])
                    if exp is None:
                        continue
                    left = (exp - today).days
                    if b.get("revoked"):
                        status = "已撤回（不计入）"
                    elif left < 0:
                        status = "已到期"
                    elif left == 0:
                        status = "⚠今天到期"
                    else:
                        status = "%d天后到期" % left
                    lines.append("  %s  复制「%s」由 %s 贡献  +%g 点  → 到期 %s 23:59（%s）" % (
                        b.get("date", ""), b.get("name", ""), b.get("from", ""),
                        float(b["amount"]), exp.isoformat(), status))
                except Exception:
                    continue
            lines.append("  （仅显示最近 80 条，共 %d 笔存档。）" % len(mb))
        lines.append("")
        lines.append("核对方法：先看【一】当前值是否与平台一致；不一致时对照【二】找原因，")
        lines.append("再用【三】逐笔「上笔→变动→本笔」定位哪一笔，最后用【四】看软件实际改了多少；")
        lines.append("【五】看快捷操作产生的大号收款什么时候到期（如三个小号同日复制共240点，7天后同时到期）。")
        return "\n".join(lines)

    def _refresh_detail_text(self, *args):
        """视图切换后重绘明细全文。"""
        txt = getattr(self, "detail_text", None)
        if txt is None:
            return
        txt.configure(state="normal")
        txt.delete("1.0", "end")
        txt.insert("1.0", self._build_change_detail_text())
        txt.configure(state="disabled")
        txt.yview_moveto(0)

    # ---- 作品上架推荐：综合各号秒点与即将失效批次，给出一个统一的推荐上架秒点 ----
    def _build_recommend_text(self, r):
        """组装推荐说明全文：结论 → 各候选对比 → 计算依据与约束。"""
        W = 72
        L = []
        L.append("=" * W)
        L.append("大号作品上架秒点推荐（方案期内固定，不中途改价）")
        L.append("生成时间：%s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        L.append("=" * W)
        L.append("")
        L.append("【推荐结论】")
        L.append("  每个作品统一上架：%d 点" % r["price"])
        L.append("  %s" % r["note"])
        cur = r["current"]
        if cur["price"] != r["price"]:
            L.append("  当前定价 %d 点：过期浪费约 %g 点、复制 %d 次、大号实收约 %g 点。" %
                     (cur["price"], cur["waste"], cur["copies"], cur["income"]))
            L.append("  推荐定价 %d 点：过期浪费约 %g 点、复制 %d 次、大号实收约 %g 点。" %
                     (r["price"], r["waste"], r["copies"], r["income"]))
        L.append("")
        L.append("【候选定价对比】（过期浪费越少越好；同样不浪费时复制次数越少越省事）")
        L.append("  %s  %s  %s  %s" % (
            _pad("上架秒点", 10, "right"), _pad("过期浪费", 10, "right"),
            _pad("复制次数", 10, "right"), _pad("大号实收", 12, "right")))
        for c in r["candidates"]:
            mark = "  ← 推荐" if c["price"] == r["price"] else ""
            L.append("  %s  %s  %s  %s%s" % (
                _pad("%d" % c["price"], 10, "right"),
                _pad("%g" % c["waste"], 10, "right"),
                _pad("%d" % c["copies"], 10, "right"),
                _pad("%g" % c["income"], 12, "right"), mark))
        L.append("")
        L.append("【计算依据与约束】")
        L.append("  · 综合每个小号「当前秒点 + 方案期内每日点赞/登录新增」与秒点有效期，")
        L.append("    按先进先出模拟哪些批次会在到期前来不及被复制而流失。")
        L.append("  · 目标：先把过期浪费降到最低，再在不浪费的前提下选复制次数最少（定价尽量高）的一档。")
        L.append("  · 一个方案内每个作品的上架秒点保持不变，不按日调价；改价需到平台手动操作并会消耗秒点。")
        L.append("  · 本推荐只给建议值，不会自动改平台定价；点「应用此价到作品定价」后需重新生成方案才会按新价排期。")
        return "\n".join(L)

    def on_price_recommend(self):
        """计算并展示作品上架秒点推荐。"""
        try:
            accounts, p = self.collect()
            r = recommend_price(accounts, p, self.ctx, works=self._collect_works())
            if not r or not r.get("ok"):
                messagebox.showinfo("无法推荐",
                                    "请保留至少一个小号，再计算作品上架推荐。", parent=self)
                return
            self._recommend_result = r
            text = self._build_recommend_text(r)
            win = getattr(self, "recommend_win", None)
            if win is not None and win.winfo_exists():
                w = getattr(self, "recommend_text", None)
                if w is not None:
                    w.configure(state="normal")
                    w.delete("1.0", "end")
                    w.insert("1.0", text)
                    w.configure(state="disabled")
                win.lift()
                win.focus_set()
                return

            win = tk.Toplevel(self)
            self.recommend_win = win
            win.title("作品上架推荐 - %s" % APP_NAME)
            win.configure(bg=C_BG)
            win.geometry("960x760")
            win.minsize(760, 560)
            _center_window(win, parent=self, width=960, height=760)

            bar = tk.Frame(win, bg=C_SURFACE, highlightthickness=1,
                           highlightbackground=C_BORDER)
            bar.pack(fill="x")
            brow = tk.Frame(bar, bg=C_SURFACE)
            brow.pack(fill="x", padx=16, pady=10)
            tk.Label(brow, text="作品上架推荐", bg=C_SURFACE, fg=C_INK,
                     font=(FONT, 12, "bold")).pack(side="left", padx=(0, 14))
            ttk.Label(brow, text="方案期内固定不调价", style="Muted.TLabel").pack(side="left")
            ttk.Button(brow, text="关闭", command=self._close_recommend).pack(side="right", padx=3)
            ttk.Button(brow, text="复制全文", command=self._copy_recommend).pack(side="right", padx=3)
            ttk.Button(brow, text="应用此价到作品定价", style="Primary.TButton",
                       command=self._apply_recommend_price).pack(side="right", padx=3)

            body = tk.Frame(win, bg=C_BG)
            body.pack(fill="both", expand=True, padx=12, pady=12)
            txt = scrolledtext.ScrolledText(body, wrap="none", font=("Consolas", 10),
                                            bg=C_SURFACE, fg=C_INK,
                                            insertbackground=C_PRIMARY,
                                            padx=16, pady=14, highlightthickness=1,
                                            highlightbackground=C_BORDER, relief="flat")
            txt.pack(fill="both", expand=True)
            txt.insert("1.0", text)
            txt.configure(state="disabled")
            self.recommend_text = txt
            win.protocol("WM_DELETE_WINDOW", self._close_recommend)
            win.after(80, lambda: (win.lift(), win.focus_set()))
        except Exception as e:
            messagebox.showerror("推荐失败", str(e), parent=self)

    def _apply_recommend_price(self):
        """把推荐价写回「作品定价」参数框并保存。"""
        r = getattr(self, "_recommend_result", None)
        if not r:
            return
        try:
            self.param_vars["work_price"].set(str(r["price"]))
            self._auto_save()
            messagebox.showinfo(
                "已应用", "作品定价已设为 %d 点并保存。\n"
                "请点「一键生成并采用」或「生成方案」重新排期，方案才会按新价执行。" % r["price"],
                parent=getattr(self, "recommend_win", self))
        except Exception as e:
            messagebox.showerror("应用失败", str(e), parent=self)

    def _copy_recommend(self):
        w = getattr(self, "recommend_text", None)
        if w is None:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(w.get("1.0", "end-1c"))
            messagebox.showinfo("已复制", "推荐说明已复制到剪贴板。",
                                parent=getattr(self, "recommend_win", self))
        except Exception:
            pass

    def _close_recommend(self):
        win = getattr(self, "recommend_win", None)
        if win is not None and win.winfo_exists():
            win.destroy()
        self.recommend_win = None
        self.recommend_text = None

    def on_view_changes(self):
        """独立窗口展示每笔扣除/增加明细，供用户核对是否有加减错误。"""
        text = self._build_change_detail_text()
        win = getattr(self, "detail_win", None)
        if win is not None and win.winfo_exists():
            self._refresh_detail_text()
            win.lift()
            win.focus_set()
            return

        win = tk.Toplevel(self)
        self.detail_win = win
        win.title("加减明细 - %s" % APP_NAME)
        win.configure(bg=C_BG)
        win.geometry("1080x860")
        win.minsize(780, 580)
        _center_window(win, parent=self, width=1080, height=860)

        bar = tk.Frame(win, bg=C_SURFACE, highlightthickness=1,
                       highlightbackground=C_BORDER)
        bar.pack(fill="x")
        brow = tk.Frame(bar, bg=C_SURFACE)
        brow.pack(fill="x", padx=16, pady=10)
        tk.Label(brow, text="加减明细", bg=C_SURFACE, fg=C_INK,
                 font=(FONT, 12, "bold")).pack(side="left", padx=(0, 14))
        ttk.Label(brow, text="与平台余额逐笔核对",
                  style="Muted.TLabel").pack(side="left")
        ttk.Button(brow, text="关闭", command=self._close_detail).pack(side="right", padx=3)
        ttk.Button(brow, text="复制全文", command=self._copy_detail).pack(side="right", padx=3)
        ttk.Button(brow, text="导出明细CSV",
                   command=self.on_export).pack(side="right", padx=3)

        # 视图切换工具条：分组方式 / 是否已发生，切换即重绘
        tools = tk.Frame(win, bg=C_SURFACE, highlightthickness=1,
                         highlightbackground=C_BORDER)
        tools.pack(fill="x", padx=12, pady=(10, 0))
        trow = tk.Frame(tools, bg=C_SURFACE)
        trow.pack(fill="x", padx=12, pady=8)
        ttk.Label(trow, text="逐笔视图：", style="Muted.TLabel").pack(side="left")
        ttk.Radiobutton(trow, text="按日期", value="day", variable=self.detail_group_var,
                        command=self._refresh_detail_text).pack(side="left")
        ttk.Radiobutton(trow, text="按账号", value="note", variable=self.detail_group_var,
                        command=self._refresh_detail_text).pack(side="left", padx=(2, 12))
        ttk.Radiobutton(trow, text="只看已发生", value="done", variable=self.detail_scope_var,
                        command=self._refresh_detail_text).pack(side="left")
        ttk.Radiobutton(trow, text="全部(含未发生)", value="all", variable=self.detail_scope_var,
                        command=self._refresh_detail_text).pack(side="left")

        # v1.25.16：两级筛选——先选账号，再选该账号下出现过的操作大类（联动）
        frow = tk.Frame(tools, bg=C_SURFACE)
        frow.pack(fill="x", padx=12, pady=(0, 8))
        ttk.Label(frow, text="流水筛选：", style="Muted.TLabel").pack(side="left")
        ttk.Label(frow, text="账号", style="Muted.TLabel").pack(side="left")
        acc_cb = ttk.Combobox(frow, textvariable=self.detail_account_var,
                              values=["全部账号"] + self._detail_accounts(),
                              state="readonly", width=18)
        acc_cb.pack(side="left", padx=(4, 10))
        acc_cb.bind("<<ComboboxSelected>>", self._on_detail_account_changed)
        ttk.Label(frow, text="操作", style="Muted.TLabel").pack(side="left")
        cat_cb = ttk.Combobox(frow, textvariable=self.detail_cat_var,
                              values=["全部操作"] + self.FLOW_CATEGORY_ORDER,
                              state="readonly", width=16)
        cat_cb.pack(side="left", padx=(4, 8))
        cat_cb.bind("<<ComboboxSelected>>", self._refresh_detail_text)
        self.detail_acc_cb = acc_cb
        self.detail_cat_cb = cat_cb
        ttk.Label(frow, text="（先选账号，再选操作；只筛选下方【四】实际流水）",
                  style="Muted.TLabel").pack(side="left")

        body = tk.Frame(win, bg=C_BG)
        body.pack(fill="both", expand=True, padx=12, pady=12)
        txt = scrolledtext.ScrolledText(body, wrap="none", font=("Consolas", 10),
                                        bg=C_SURFACE, fg=C_INK,
                                        insertbackground=C_PRIMARY,
                                        padx=16, pady=14, highlightthickness=1,
                                        highlightbackground=C_BORDER, relief="flat")
        txt.pack(fill="both", expand=True)
        txt.insert("1.0", text)
        txt.configure(state="disabled")
        self.detail_text = txt
        win.protocol("WM_DELETE_WINDOW", self._close_detail)
        win.after(80, lambda: (win.lift(), win.focus_set()))

    def _copy_detail(self):
        w = getattr(self, "detail_text", None)
        if w is None:
            return
        txt = w.get("1.0", "end-1c")
        try:
            self.clipboard_clear()
            self.clipboard_append(txt)
            messagebox.showinfo("已复制", "加减明细全文已复制到剪贴板。", parent=self.detail_win)
        except Exception:
            pass

    def _close_detail(self):
        win = getattr(self, "detail_win", None)
        if win is not None and win.winfo_exists():
            win.destroy()
        self.detail_win = None
        self.detail_text = None

    def on_view_current(self):
        """随时回看已采用的完整方案，不必重新生成（重新生成会基于当前余额，是另一份方案）。"""
        plan = getattr(self, "adopted_plan", None)
        if not plan:
            messagebox.showinfo("提示",
                                "还没有已采用的方案。请先点「生成方案」，核对后点「确认采用此方案」。")
            return
        text = self._ensure_plan_text(plan)
        if text is None:
            return
        self._show_plan(text, adopted=True)

    def _apply_plan(self, plan):
        """采用一份方案快照：持久化 + 刷新主页面 + 立即推进当天余额。"""
        self.adopted_plan = dict(plan)
        self.adopted_plan["adopted_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        self.adopted_plan.pop("last_advance_day", None)  # 新方案从头推进
        self._auto_save()
        self.plan_tip.pack_forget()   # 采用后不再需要生成引导，留出今日执行空间
        self._refresh_today_panel()   # 内含一眼速览刷新
        self._advance_balances()      # 采用即按方案推进当天余额
        self._refresh_overview()      # 推进后再刷一次，保证净变动/余额信息是最新

    def _adopt_plan(self):
        """确认采用当前生成的方案：持久化快照，主页面从此每天自动显示各号操作。"""
        plan = getattr(self, "pending_plan", None)
        if not plan:
            parent = getattr(self, "plan_win", None)
            if parent is None or not parent.winfo_exists():
                parent = self
            messagebox.showwarning("提示", "请先生成方案。", parent=parent)
            return
        self._apply_plan(plan)
        self._close_plan()
        messagebox.showinfo("已采用",
                            "方案已采用。主页面会每天自动显示当天各号该做什么，当前秒点也会按方案自动扣/加。\n想看完整方案时，点「查看当前方案」即可回看，不用重新生成。",
                            parent=self)

    def _close_plan(self):
        win = getattr(self, "plan_win", None)
        if win is not None and win.winfo_exists():
            win.destroy()
        self.plan_win = None
        self.plan_text = None
        self._adopt_btn = None
        self._plan_export_rows = None

    def _copy_plan(self):
        txt = getattr(self, "plan_text", None)
        if txt is None:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(txt.get("1.0", "end-1c"))
            messagebox.showinfo("已复制", "方案全文已复制到剪贴板。", parent=self.plan_win)
        except Exception as e:
            messagebox.showerror("复制失败", str(e), parent=self.plan_win)

    def on_export(self):
        rows = getattr(self, "_plan_export_rows", None)
        if rows is None:
            rows = self.last_rows
        if not rows:
            messagebox.showinfo("提示", "请先点击「生成方案」，或采用方案后点「查看当前方案」。")
            return
        path = filedialog.asksaveasfilename(
            title="导出明细CSV", defaultextension=".csv",
            filetypes=[("CSV 文件", "*.csv")], initialfile="秒点方案明细.csv")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerows(rows)
            parent = getattr(self, "plan_win", None)
            if parent is not None and not parent.winfo_exists():
                parent = None
            messagebox.showinfo("成功", "已导出：%s" % path, parent=parent)
        except Exception as e:
            messagebox.showerror("导出失败", str(e))

    def config_path(self):
        """配置统一放在「用户目录」，exe 换位置/更新后仍能读到同一份，不被覆盖丢失。"""
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        folder = os.path.join(base, APP_NAME)
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:
            pass
        return os.path.join(folder, "秒点规划器配置.json")

    def _legacy_config_path(self):
        """旧版配置位置：exe 同目录。仅用于一次性迁移。"""
        return os.path.join(_app_dir(), "秒点规划器配置.json")

    # ---- 配置：开机自动恢复 + 自动保存（无需手动点）----
    def _auto_save(self):
        """账号与参数分别容错保存：某一项输入非法也不影响其他项落盘。"""
        data = {"version": VERSION}
        # 账号：逐行容错
        accounts = []
        for r in self.rows:
            try:
                accounts.append(r.to_dict())
            except Exception:
                pass
        data["accounts"] = accounts
        # 参数：逐项容错，跳过非法输入
        p = {}
        for k, _ in PARAM_LABELS:
            try:
                raw = self.param_vars[k].get().strip()
                val = float(raw)
                p[k] = int(val) if val == int(val) else val
            except Exception:
                pass
        data["params"] = p
        data["today_done"] = bool(self.today_done_var.get())
        data["pack_today"] = bool(self.pack_today_var.get())
        data["adopted_plan"] = getattr(self, "adopted_plan", None)
        data["change_log"] = getattr(self, "change_log", [])
        data["works"] = self._collect_works()
        data["manual_batches"] = getattr(self, "manual_batches", [])
        data["ledger"] = getattr(self, "ledger", {})
        data["ledger_settle_date"] = getattr(self, "ledger_settle_date", None)
        data["login_settle_date"] = getattr(self, "login_settle_date", None)
        data["login_settle_month"] = getattr(self, "login_settle_month", None)
        data["auto_login"] = bool(self.auto_login_var.get())
        try:
            with open(self.config_path(), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            # 保存到状态栏给出可见提示，不再静默失败
            try:
                self.save_status_var.set("⚠ 配置保存失败：%s" % str(e)[:40])
            except Exception:
                pass

    def _apply_data(self, data):
        """把配置数据灌回界面（供自动恢复与手动重置共用）。"""
        self._binding_saves = True
        try:
            self._apply_data_inner(data)
        finally:
            self._binding_saves = False

    def _apply_data_inner(self, data):
        for r in list(self.rows):
            r.frame.destroy()
        self.rows = []
        self.small_counter = 0
        has_big = False
        # 旧配置只有「今晚过期」勾选框：迁移成等价的手填值（每日获得量/今晚23:59）
        prm = dict(DEFAULTS)
        prm.update(data.get("params", {}) or {})
        legacy_gain = _daily_gain(prm)
        legacy_at = datetime.date.today().isoformat() + " 23:59"
        for a in data["accounts"]:
            amt = a.get("expire_amount", None)
            at = a.get("expire_at", "") or ""
            if amt is None and a.get("expire_today"):
                amt = legacy_gain
                at = at or legacy_at
            if a["role"] == "big":
                self.add_row("big", 0, a["note"], a["balance"], a.get("login_claimed", 0),
                             expire_amount=amt or 0, expire_at=at)
                has_big = True
            else:
                self.small_counter += 1
                nr = self.add_row("small", self.small_counter,
                                  a["note"], a["balance"], a.get("login_claimed", 0),
                                  expire_amount=amt or 0, expire_at=at)
                btn = nr.frame.grid_slaves(row=0, column=7)
                if btn:
                    btn[0].configure(command=lambda rr=nr: self.delete_row(rr))
        if not has_big:
            self.add_row("big", 0, "大号", 0, 0)
        # 先用默认值填满，再用配置里的值覆盖，避免残缺配置导致参数框为空
        for k, v in DEFAULTS.items():
            if k in self.param_vars:
                self.param_vars[k].set(str(v))
        for k, v in data.get("params", {}).items():
            if k in self.param_vars and str(v).strip() != "":
                self.param_vars[k].set(str(v))
        # 恢复大号作品列表（兼容旧配置缺字段）
        for w in list(getattr(self, "work_rows", [])):
            w.frame.destroy()
        self.work_rows = []
        works_data = data.get("works")
        if isinstance(works_data, list) and works_data:
            for wd in works_data:
                self.add_work(name=wd.get("name", "作品"), copies=wd.get("copies", 0))
        else:
            for i in range(int(self.param_vars["work_count"].get() or 4)):
                self.add_work(name="作品%d" % (i + 1), copies=0)
        self._refresh_work_status()
        self._refresh_account_combo()
        # 恢复快捷操作产生的大号收款批次
        mb = data.get("manual_batches", [])
        self.manual_batches = mb if isinstance(mb, list) else []
        for b in self.manual_batches:
            b.setdefault("revoked", False)
        # 秒点批次台账（真实记账模式）：旧配置没有台账时按当前余额迁移一次
        led = data.get("ledger")
        if isinstance(led, dict) and led:
            self.ledger = led
        else:
            self._migrate_ledger(data)
        # 旧勾选框用户：把界面里的手填值校准为台账中最早那笔期初批次的真实剩余/到期
        legacy_by_note = {str(a.get("note") or "").strip(): a
                          for a in data.get("accounts", []) or []
                          if a.get("expire_amount", None) is None and a.get("expire_today")}
        for r in self.rows:
            note = r.note_var.get().strip()
            if note not in legacy_by_note:
                continue
            batches = [b for b in self.ledger.get(note, [])
                       if b.get("src") == "migrate"
                       and float(b.get("remaining", 0) or 0) > 0.004]
            if not batches:
                continue
            batches.sort(key=lambda b: str(b.get("expire", "")))
            first = batches[0]
            r.expire_amount_var.set("%g" % float(first.get("remaining", 0) or 0))
            r.expire_at_var.set(str(first.get("expire", ""))[:16])
        self.ledger_settle_date = data.get("ledger_settle_date")
        # 恢复两个执行状态开关
        self.today_done_var.set(bool(data.get("today_done", False)))
        self.pack_today_var.set(bool(data.get("pack_today", False)))
        # 恢复实际加减记录（供「查看加减明细」核对，兼容旧配置缺字段）
        log = data.get("change_log", [])
        self.change_log = log if isinstance(log, list) else []
        self._ensure_log_seq()   # 旧记录也编号，撤回时可精确定位
        self._refresh_last_copy()   # 恢复后立即显示「上次复制」（此时操作记录已就绪）
        # 恢复「每天自动领登录奖励」开关与结算水位
        self.auto_login_var.set(bool(data.get("auto_login", True)))
        self.login_settle_date = data.get("login_settle_date")
        self.login_settle_month = data.get("login_settle_month")
        self._refresh_login_hint()
        self._refresh_date_bar()

    def _auto_load(self):
        """启动时读取上次配置；兼容旧 exe 目录配置并迁到用户目录；无则用默认值。"""
        path = self.config_path()
        data = None
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = None
        # 若用户目录没有，尝试从旧 exe 目录读取并迁移（换位置/更新后数据不丢）
        if not data or not data.get("accounts"):
            old = self._legacy_config_path()
            if os.path.exists(old):
                try:
                    with open(old, "r", encoding="utf-8") as f:
                        old_data = json.load(f)
                    if old_data.get("accounts"):
                        data = old_data
                        # 直接把旧配置落到新路径（不要经过界面，避免写入默认值）
                        with open(path, "w", encoding="utf-8") as nf:
                            json.dump(old_data, nf, ensure_ascii=False, indent=2)
                except Exception:
                    pass
        if data and data.get("accounts"):
            self._apply_data(data)
            self.adopted_plan = data.get("adopted_plan")
            try:
                self.save_status_var.set("✓ 已自动恢复上次填写的数据")
            except Exception:
                pass
        else:
            self._load_defaults()

    # ===== 内置版本更新：独立窗口 / 检查 / 下载 / 安装 / 重启 =====
    def _open_update_window(self, focus=True):
        """打开/复用独立更新窗口：非模态、不 grab，随时可切回主窗口。"""
        win = getattr(self, "update_win", None)
        if win is None or not bool(win.winfo_exists()):
            win = self._build_update_window()
            self.update_win = win
        win.deiconify()
        if focus:
            win.lift()
            try:
                win.focus_force()
            except Exception:
                pass

    def _build_update_window(self):
        win = tk.Toplevel(self)
        win.title("检查更新")
        win.configure(bg=C_SURFACE)
        win.resizable(True, True)   # 允许拉伸：高 DPI/大字体下也能看到全部按钮
        win.minsize(660, 520)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)

        head = tk.Frame(win, bg=C_NAVY, height=52)
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(head, text="检查更新", bg=C_NAVY, fg="#FFFFFF",
                 font=(FONT, 13, "bold")).pack(side="left", padx=18)
        tk.Label(head, text="更新信息集中在这里，不遮挡主界面", bg=C_NAVY,
                 fg="#9FB3CC", font=(FONT, 9)).pack(side="left")

        # 底部按钮先占位（side="bottom"）：无论窗口多高、字体多大，按钮都不会被挤掉
        bar = tk.Frame(win, bg=C_SURFACE)
        bar.pack(side="bottom", fill="x", padx=16, pady=(8, 14))
        self.uw_check = ttk.Button(bar, text="检查更新",
                                   command=lambda: self._check_update(manual=True))
        self.uw_check.pack(side="left")
        self.uw_restore = ttk.Button(bar, text="恢复默认更新地址",
                                     command=self._restore_default_source)
        self.uw_now = ttk.Button(bar, text="立即更新", style="Primary.TButton",
                                 command=self._start_download, state="disabled")
        self.uw_now.pack(side="left", padx=(10, 0))
        self.uw_skip = ttk.Button(bar, text="跳过此版本",
                                  command=self._on_skip, state="disabled")
        self.uw_skip.pack(side="left", padx=(8, 0))
        self.uw_later = ttk.Button(bar, text="稍后再说",
                                   command=self._on_later, state="disabled")
        self.uw_later.pack(side="left", padx=(8, 0))

        box = tk.Frame(win, bg=C_SURFACE, highlightthickness=1,
                       highlightbackground=C_BORDER)
        box.pack(fill="both", expand=True, padx=16, pady=(14, 8))
        info = tk.Frame(box, bg=C_SURFACE)
        info.pack(fill="x", padx=16, pady=(14, 6))
        self.uw_current = tk.Label(info, text="当前版本：v%s" % APP_VERSION,
                                   bg=C_SURFACE, fg=C_INK, font=(FONT, 10, "bold"))
        self.uw_current.pack(anchor="w")
        self.uw_latest = tk.Label(info, text="线上版本：尚未检查", bg=C_SURFACE,
                                  fg=C_MUTED, font=(FONT, 10))
        self.uw_latest.pack(anchor="w", pady=(4, 0))
        self.uw_source = tk.Label(info, text="命中来源：—", bg=C_SURFACE,
                                  fg=C_MUTED, font=(FONT, 9))
        self.uw_source.pack(anchor="w", pady=(2, 0))
        self.uw_status = tk.Label(info, text="状态：尚未检查", bg=C_SURFACE,
                                  fg=C_MUTED, font=(FONT, 10))
        self.uw_status.pack(anchor="w", pady=(8, 0))

        tk.Label(box, text="版本说明", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 9, "bold")).pack(anchor="w", padx=16, pady=(8, 2))
        self.uw_notes = scrolledtext.ScrolledText(
            box, height=4, wrap="word", font=(FONT, 9), bg="#FFFFFF", fg=C_INK,
            relief="flat", borderwidth=1, highlightbackground=C_BORDER)
        self.uw_notes.pack(fill="both", expand=True, padx=16)
        self.uw_notes.configure(state="disabled")

        prog = tk.Frame(box, bg=C_SURFACE)
        prog.pack(fill="x", padx=16, pady=(10, 4))
        self.uw_stage = tk.Label(prog, text="", bg=C_SURFACE, fg=C_MUTED,
                                 font=(FONT, 9), anchor="w")
        self.uw_stage.pack(fill="x")
        self.uw_pb = ttk.Progressbar(prog, orient="horizontal",
                                     mode="determinate", maximum=1)
        self.uw_pb.pack(fill="x", pady=(4, 0))

        self._uw_apply_state()
        # 高度取「内容实际需要的高度」，保证底部「立即更新」等按钮完整可见
        win.update_idletasks()
        need_h = max(560, int(win.winfo_reqheight()))
        _center_window(win, parent=self, width=680, height=need_h)
        win.withdraw()
        return win

    def _uw_apply_state(self):
        """把缓存的更新状态回填到独立窗口（窗口可能刚被自动创建）。"""
        v = getattr(self, "update_view", None)
        if not v:
            return
        w = getattr(self, "uw_latest", None)
        if w is not None:
            w.config(text="线上版本：" + str(v.get("latest") or "尚未检查"))
        w = getattr(self, "uw_source", None)
        if w is not None:
            w.config(text="命中来源：" + str(v.get("source") or "—"))
        w = getattr(self, "uw_status", None)
        if w is not None:
            w.config(text="状态：" + str(v.get("status") or ""), fg=v.get("color") or C_MUTED)
        self._uw_set_notes(v.get("notes") or "")
        self._uw_buttons(check=v.get("check", True), now=v.get("now", False),
                         skip=v.get("skip", False), later=v.get("later", False))
        rest = getattr(self, "uw_restore", None)
        if rest is not None:
            if load_update_config().get("source"):
                if not rest.winfo_manager():
                    rest.pack(side="right")
            else:
                rest.pack_forget()

    def _uw_set_status(self, text, color=None):
        v = getattr(self, "update_view", None)
        if v is not None:
            v["status"] = text
            v["color"] = color or C_MUTED
        w = getattr(self, "uw_status", None)
        if w is not None:
            w.config(text="状态：" + text, fg=color or C_MUTED)

    def _uw_set_latest(self, text):
        v = getattr(self, "update_view", None)
        if v is not None:
            v["latest"] = text
        w = getattr(self, "uw_latest", None)
        if w is not None:
            w.config(text="线上版本：" + str(text))

    def _uw_set_source(self, text):
        v = getattr(self, "update_view", None)
        if v is not None:
            v["source"] = text
        w = getattr(self, "uw_source", None)
        if w is not None:
            w.config(text="命中来源：" + str(text))

    def _uw_set_notes(self, text):
        v = getattr(self, "update_view", None)
        if v is not None:
            v["notes"] = text or ""
        w = getattr(self, "uw_notes", None)
        if w is None:
            return
        w.configure(state="normal")
        w.delete("1.0", "end")
        w.insert("1.0", text or "（本次更新没有说明）")
        w.configure(state="disabled")

    def _uw_buttons(self, check=None, now=False, skip=False, later=False):
        """统一控制更新窗口按钮状态；check=None 表示保持原样。"""
        v = getattr(self, "update_view", None)
        if v is not None:
            if check is not None:
                v["check"] = check
            v["now"], v["skip"], v["later"] = now, skip, later
        if check is not None:
            w = getattr(self, "uw_check", None)
            if w is not None:
                w.config(state="normal" if check else "disabled")
        for key, on in (("uw_now", now), ("uw_skip", skip), ("uw_later", later)):
            w = getattr(self, key, None)
            if w is not None:
                w.config(state="normal" if on else "disabled")

    def _set_update_entry_alert(self, on):
        e = getattr(self, "update_entry", None)
        if e is not None:
            # 发现新版本：按钮文字直接写清楚「有新版本」，并高亮；否则恢复普通入口
            e.config(text="检查更新（有新版本）" if on else "检查更新",
                     fg="#FBBF24" if on else "#E2E8F0",
                     bg="#7C2D12" if on else "#334155")

    def _check_update(self, manual=False):
        cfg = load_update_config()
        source = cfg.get("source") or UPDATE_MANIFEST_PRIMARY
        urls = _mirror_urls(source)
        if manual:
            self._open_update_window(focus=True)
        self._uw_set_status("检查更新中…", "#94A3B8")
        self._uw_buttons(check=False)
        self._uw_set_source("检查中…")

        def worker():
            if _UPDATE_SKIP_NETWORK:
                self.after(0, self._on_manifest, None, None, manual)
                return
            d, hit = _fetch_manifest(urls)
            self.after(0, self._on_manifest, d, hit, manual)

        threading.Thread(target=worker, daemon=True).start()

    def _on_manifest(self, manifest, hit_source, manual):
        self._uw_buttons(check=True)
        if not manifest:
            self._uw_set_status("检查失败（网络或地址），请稍后再试。", "#F87171")
            return
        latest = manifest.get("version", "0")
        self._uw_set_latest("v%s" % latest)
        self._uw_set_source(self._short_source(hit_source) or "—")
        self._uw_set_notes(manifest.get("notes", ""))
        if cmp_version(latest, APP_VERSION) > 0:
            cfg = load_update_config()
            # 跳过此版本：仅启动检查生效，且只对该版本
            if (not manual) and cfg.get("skip_version") == latest:
                self._uw_set_status("发现新版本 v%s（已跳过，不再提醒）" % latest, "#94A3B8")
                return
            self.update_manifest = manifest
            self.update_version = latest
            self._uw_set_status("发现新版本 v%s%s：点下方「立即更新」开始下载安装。" % (
                latest, "（重要更新）" if manifest.get("mandatory") else ""), "#FBBF24")
            self._uw_buttons(now=True, skip=not manual, later=True)
            self._set_update_entry_alert(True)
            self._open_update_window(focus=manual)
        else:
            self._uw_set_status("当前已是最新版本（v%s）。" % APP_VERSION, "#94A3B8")
            self._uw_buttons(now=False, skip=False, later=False)
            self._set_update_entry_alert(False)

    @staticmethod
    def _short_source(url):
        if not url:
            return ""
        if "127.0.0.1" in url or "localhost" in url:
            return "本地测试"
        if "ghproxy.net" in url:
            return "ghproxy"
        if "gh-proxy.com" in url:
            return "gh-proxy"
        if "github.com" in url and "/raw/" in url:
            return "github/raw"
        return "raw"

    def _start_download(self):
        m = getattr(self, "update_manifest", None)
        if not m:
            return
        self._uw_set_status("准备下载…", "#94A3B8")
        pb = getattr(self, "uw_pb", None)
        if pb is not None:
            pb.pack(fill="x", pady=(4, 0))
            pb.config(maximum=1, value=0)
        self._uw_buttons(now=False, skip=False, later=False)

        def on_progress(done, total):
            self.after(0, lambda: [
                self.uw_pb.config(maximum=total or 1, value=done),
                self.uw_stage.config(text="下载中 %.0f%%" % (done / (total or 1) * 100))])

        def on_stage(t):
            self.after(0, lambda: self.uw_stage.config(text=t))

        def worker():
            dest = os.path.join(_app_dir(), "_update_tmp.exe")
            try:
                if os.path.isfile(dest):
                    os.remove(dest)
            except Exception:
                pass
            ok, msg = download_update(
                m.get("download_url"), dest,
                sha256=m.get("sha256"), size=m.get("size"),
                on_progress=on_progress, on_stage=on_stage)
            self.after(0, self._on_download_done, ok, msg, dest)

        threading.Thread(target=worker, daemon=True).start()

    def _on_download_done(self, ok, msg, dest):
        if not ok:
            self._uw_set_status("下载失败：%s（可点「立即更新」重试）" % msg, "#D92D20")
            self._uw_buttons(now=True, skip=True, later=True)
            return
        self._uw_set_status("下载完成，正在安装替换…", "#94A3B8")
        ok2, msg2 = install_update(dest)
        if not ok2:
            self._uw_set_status("安装失败：%s" % msg2, "#D92D20")
            self._uw_buttons(now=True)
            return
        win = getattr(self, "update_win", None)
        if win is not None:
            win.withdraw()
        self._ask_restart()

    def _ask_restart(self):
        win = tk.Toplevel(self)
        win.title("更新完成")
        win.configure(bg=C_SURFACE)
        win.geometry("400x170")
        win.transient(self)
        _center_window(win, parent=self, width=400, height=170)
        win.grab_set()          # 模态：不点这个窗口，主界面先不响应，避免被错过
        win.lift()
        win.focus_force()
        tk.Label(win, text="新版本已安装完成！", bg=C_SURFACE, fg=C_INK,
                 font=(FONT, 13, "bold")).pack(pady=(22, 6))
        tk.Label(win, text="是否立即重启以使用新版本？", bg=C_SURFACE, fg=C_MUTED,
                 font=(FONT, 10)).pack(pady=4)
        bf = tk.Frame(win, bg=C_SURFACE)
        bf.pack(pady=12)
        ttk.Button(bf, text="立即重启", style="Primary.TButton",
                   command=lambda: (win.destroy(), restart_app(self))).pack(side="left", padx=8)
        ttk.Button(bf, text="稍后重启",
                   command=win.destroy).pack(side="left", padx=8)

    def _on_skip(self):
        v = getattr(self, "update_version", None)
        if v:
            cfg = load_update_config()
            cfg["skip_version"] = v
            save_update_config(cfg)
        self._uw_set_status("已跳过此版本，下次启动不再提醒。", "#94A3B8")
        self._uw_buttons(now=False, skip=False, later=False)
        self._set_update_entry_alert(False)
        win = getattr(self, "update_win", None)
        if win is not None:
            win.withdraw()

    def _on_later(self):
        win = getattr(self, "update_win", None)
        if win is not None:
            win.withdraw()

    def _restore_default_source(self):
        cfg = load_update_config()
        cfg["source"] = None
        save_update_config(cfg)
        b = getattr(self, "uw_restore", None)
        if b is not None:
            b.pack_forget()
        self._uw_set_source("默认地址")
        self._uw_set_status("已恢复默认更新地址，可点「检查更新」重新检查。", "#94A3B8")

    def _on_close(self):
        # 独立更新窗口随主窗口一起关闭，避免留下孤立窗口
        w = getattr(self, "update_win", None)
        if w is not None:
            try:
                if bool(w.winfo_exists()):
                    w.destroy()
            except Exception:
                pass
            self.update_win = None
        # 取消尚未触发的防抖保存，避免销毁后回调报错
        if getattr(self, "_save_job", None):
            try:
                self.after_cancel(self._save_job)
            except Exception:
                pass
            self._save_job = None
        self._auto_save()
        self.destroy()


def main():
    cleanup_mei()
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
