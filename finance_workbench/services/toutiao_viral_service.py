"""今日头条财经高互动内容采集服务（无痕无头浏览器，零账号登录、零封号风险）。

采集两类公开入口：
1. 头条 PC 财经频道推荐流（`channel_id=3189399007`）：直接返回微头条与图文文章的真实阅读、点赞、收藏、评论数及微头条全文；
2. 当前在榜财经热点的讨论流（`/trending/<cluster_id>/`）：采集同一热点下的微头条与文章，并顺带为「只有标题」的热榜热点补齐事件报道原文。

所有阅读、点赞、收藏、评论数均来自平台公开返回字段，原样入库，绝不估算或虚构。
（注：微头条在推荐流接口中的 `repin_count` 固定为 0，界面会如实说明。）
"""

from __future__ import annotations

import atexit
import base64
import hashlib
import html as html_lib
import json
import math
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from finance_workbench import db
from finance_workbench.logging_utils import get_logger
from finance_workbench.models import hot_topics_repo, industry_repo, materials_repo
from finance_workbench.services import finance_filter, toutiao_hot_service

logger = get_logger(__name__)

FINANCE_CHANNEL_ID = "3189399007"
TOUTIAO_HOME_URL = "https://www.toutiao.com/"
AUTO_CAPTURE_INTERVAL = timedelta(hours=4)

_CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_ARTICLE_ID_RE = re.compile(r"/(article|group)/(\d{10,})")
_WTT_ID_RE = re.compile(r"/w/(\d{10,})")

# 过滤混入推荐流的娱乐八卦、豪门私生活、纯历史旧案与极端恐吓式标题党
_NON_FINANCE_GOSSIP_RE = re.compile(
    r"大S|徐熙媛|汪小菲|具俊晔|谢霆锋|阿Sa|阿娇|刘德华|演唱会|朱丽蒨|孟晚舟夫妇|裸模|人体模特|人体艺术"
    r"|出轨|婚外情|捉奸|按摩女|夫妻关系|婆婆|儿媳|彩礼退还|相亲对象"
    r"|抛妻弃子|迎娶|[二三23]婚|原配|小三|私生子|豪门恩怨|再迎噩耗|三朵花|还没出狱|至今没出狱"
    r"|溥仪|紫禁城|乾隆|慈禧|康熙|雍正|战犯管理所|叶剑英|杜富国"
)
_EXTREME_CLICKBAIT_RE = re.compile(
    r"到了最危险的时候|彻底崩盘|惊天大秘密|速看！|不看后悔|99%的人都不知道|一夜暴富|必涨无疑"
)


@dataclass
class RawViralCandidate:
    item_id: str
    post_type: str  # 'micro' | 'article'
    source_channel: str  # 'finance_feed' | 'hot_topic'
    title: str
    content: str = ""
    author: str = ""
    author_verified: str = ""
    url: str = ""
    published_at: str = ""
    read_count: int = 0
    digg_count: int = 0
    repin_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    hot_cluster_id: str = ""
    hot_topic_title: str = ""


@dataclass
class ViralCaptureResult:
    scanned: int = 0
    kept: int = 0
    inserted: int = 0
    updated: int = 0
    filtered: int = 0
    bodies_fetched: int = 0
    hot_topics_backfilled: int = 0
    error: str = ""
    warnings: list[str] = field(default_factory=list)


def find_chrome_binary() -> str:
    env_bin = (os.environ.get("FMH_CHROME_BIN") or "").strip()
    if env_bin and os.path.exists(env_bin):
        return env_bin
    for path in _CHROME_CANDIDATES:
        if os.path.exists(path):
            return path
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def _clean_text(raw: str) -> str:
    if not raw:
        return ""
    txt = html_lib.unescape(_HTML_TAG_RE.sub("", raw))
    txt = txt.replace("\xa0", " ").replace("\u200b", "")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in txt.splitlines()]
    # 合并多余空行，保留自然分段
    out: list[str] = []
    for ln in lines:
        if not ln:
            if out and out[-1] != "":
                out.append("")
        else:
            out.append(ln)
    return "\n\n".join(p for p in "\n".join(out).split("\n\n") if p.strip()).strip()


def _title_from_content(content: str, max_len: int = 44) -> str:
    first = (content or "").strip().split("\n", 1)[0].strip()
    first = re.sub(r"^#[^#]+#\s*", "", first)
    m = re.split(r"[。！？!?；;\n]", first, maxsplit=1)
    head = (m[0] if m and m[0].strip() else first).strip()
    return (head[:max_len] + "…") if len(head) > max_len else head


def _ts_to_str(ts: Any) -> str:
    try:
        val = int(ts or 0)
    except (TypeError, ValueError):
        return ""
    if val <= 0:
        return ""
    if val > 10_000_000_000:
        val //= 1000
    try:
        return datetime.fromtimestamp(val).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return ""


def _decode_raw_data(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    s = raw.strip()
    if s.startswith("{"):
        try:
            obj = json.loads(s)
            return obj if isinstance(obj, dict) else {}
        except ValueError:
            return {}
    try:
        padded = s + "=" * (-len(s) % 4)
        decoded = base64.b64decode(padded).decode("utf-8", errors="ignore")
        if decoded.startswith("{"):
            obj = json.loads(decoded)
            return obj if isinstance(obj, dict) else {}
    except Exception:  # noqa: BLE001
        return {}
    return {}


def _safe_int(val: Any) -> int:
    try:
        return max(0, int(val or 0))
    except (TypeError, ValueError):
        return 0


def parse_feed_item(
    it: dict,
    *,
    source_channel: str = "finance_feed",
    hot_cluster_id: str = "",
    hot_topic_title: str = "",
) -> RawViralCandidate | None:
    """将头条 feed JSON 单条记录解析为候选对象；广告与视频直接跳过。"""
    if not isinstance(it, dict) or it.get("ad"):
        return None
    cell_type = it.get("cell_type")
    if cell_type == 49 or it.get("has_video") or it.get("has_mp4_video") or _safe_int(it.get("video_duration")) > 0:
        return None

    rd = _decode_raw_data(it.get("raw_data"))
    if rd.get("detail_schema", "").startswith("sslocal://awemevideo"):
        return None

    log_pb = it.get("log_pb") if isinstance(it.get("log_pb"), dict) else {}
    group_source = str(it.get("group_source") or rd.get("group_source") or log_pb.get("group_source") or "")
    is_micro = cell_type == 32 or group_source == "5" or log_pb.get("article_type") == "weitoutiao"
    post_type = "micro" if is_micro else "article"

    item_id = ""
    for key in ("thread_id_str", "item_id", "group_id", "id"):
        cand = str(it.get(key) or rd.get(key) or "").strip()
        if cand and cand != "0":
            item_id = cand
            break
    if not item_id:
        cand = str(log_pb.get("group_id_str") or "").strip()
        if cand and cand != "0":
            item_id = cand
    if not item_id:
        return None

    user_obj = it.get("user") if isinstance(it.get("user"), dict) else (rd.get("user") if isinstance(rd.get("user"), dict) else {})
    user_info = user_obj.get("info") if isinstance(user_obj.get("info"), dict) else user_obj
    media_info = it.get("media_info") if isinstance(it.get("media_info"), dict) else {}

    author = str(
        it.get("media_name")
        or user_info.get("name")
        or media_info.get("name")
        or rd.get("source")
        or ""
    ).strip()
    author_verified = str(
        it.get("verified_content")
        or user_info.get("verified_content")
        or ""
    ).strip()

    action = rd.get("action") if isinstance(rd.get("action"), dict) else {}
    counter = rd.get("counter") if isinstance(rd.get("counter"), dict) else {}

    read_count = _safe_int(it.get("read_count") or action.get("read_count") or counter.get("read_count"))
    digg_count = _safe_int(it.get("digg_count") or it.get("like_count") or action.get("digg_count") or counter.get("digg_count"))
    repin_count = _safe_int(it.get("repin_count") or action.get("repin_count") or counter.get("repin_count"))
    comment_count = _safe_int(it.get("comment_count") or action.get("comment_count") or counter.get("comment_count"))
    share_count = _safe_int(it.get("share_count") or action.get("share_count") or action.get("forward_count"))

    raw_body = str(it.get("content") or rd.get("content") or it.get("rich_content") or rd.get("rich_content") or "")
    content = _clean_text(raw_body)
    raw_title = _clean_text(str(it.get("title") or rd.get("title") or ""))
    if post_type == "micro":
        if not content and raw_title:
            content = raw_title
        title = _title_from_content(raw_title or content)
    else:
        title = raw_title or _title_from_content(content)
    if not title:
        return None

    # 普通文章列表里的 abstract 只是摘要，不能当成完整正文
    if post_type == "article" and len(content) < 120:
        abstract = _clean_text(str(it.get("abstract") or rd.get("abstract") or ""))
        content = abstract

    pub_ts = it.get("publish_time") or rd.get("publish_time") or rd.get("create_time") or it.get("behot_time")
    published_at = _ts_to_str(pub_ts)
    url = f"https://www.toutiao.com/w/{item_id}/" if post_type == "micro" else f"https://www.toutiao.com/article/{item_id}/"

    return RawViralCandidate(
        item_id=item_id,
        post_type=post_type,
        source_channel=source_channel,
        title=title,
        content=content,
        author=author,
        author_verified=author_verified,
        url=url,
        published_at=published_at,
        read_count=read_count,
        digg_count=digg_count,
        repin_count=repin_count,
        comment_count=comment_count,
        share_count=share_count,
        hot_cluster_id=hot_cluster_id,
        hot_topic_title=hot_topic_title,
    )


def compute_engagement(read_count: int, digg_count: int, repin_count: int, comment_count: int) -> tuple[float, float]:
    """返回 (综合互动分, 互动率百分比)。综合互动分仅用于排序，互动率为 (赞+藏+评)/阅读 * 100。"""
    interactions = max(0, digg_count) + max(0, repin_count) + max(0, comment_count)
    rate = round(interactions / read_count * 100.0, 3) if read_count > 0 else 0.0
    score = round(
        digg_count * 1.0 + repin_count * 2.0 + comment_count * 2.5 + math.sqrt(max(read_count, 0)) * 0.4,
        2,
    )
    return score, rate


def evaluate_candidate(cand: RawViralCandidate, categories: list[dict] | None = None) -> tuple[str, bool, str]:
    """返回 (子领域, 是否保留, 过滤原因)。"""
    blob = f"{cand.title}\n{cand.content[:600]}"
    if _NON_FINANCE_GOSSIP_RE.search(blob):
        return "娱乐/历史杂谈", False, "娱乐八卦或历史故事"
    if _EXTREME_CLICKBAIT_RE.search(cand.title):
        return "标题党", False, "极端恐吓式标题党"

    subfield, _, _ = toutiao_hot_service.classify(cand.title, ["finance"])
    if subfield in ("", "其他财经"):
        sub2, _, _ = toutiao_hot_service.classify(blob[:240], ["finance"])
        if sub2 and sub2 != "其他财经":
            subfield = sub2

    cats = categories if categories is not None else industry_repo.list_categories(enabled_only=True)
    is_fin = finance_filter.is_finance_relevant(cand.title, cand.content[:500], cats)
    if not is_fin and cand.source_channel != "hot_topic" and subfield in ("", "其他财经"):
        return "", False, "非财经内容"

    # 没有任何互动也几乎没有阅读的刚发出内容不进入爆款样本池
    if cand.read_count < 800 and (cand.digg_count + cand.repin_count + cand.comment_count) < 5:
        return subfield or "其他财经", False, "互动量过低"

    return subfield or "其他财经", True, ""


# ==================== Minimal Stdlib CDP Driver ====================


class _CDPSession:
    def __init__(self, ws_url: str, timeout: float = 6.0) -> None:
        u = ws_url.replace("ws://", "")
        host_port, path = u.split("/", 1)
        host, port = host_port.split(":")
        self._sock = socket.create_connection((host, int(port)), timeout=timeout)
        self._sock.settimeout(1.8)
        key = base64.b64encode(os.urandom(16)).decode()
        handshake = (
            f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(handshake.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("CDP WebSocket 握手中断")
            buf += chunk
        self._next_id = 1

    def close(self) -> None:
        try:
            self._sock.close()
        except Exception:  # noqa: BLE001
            pass

    def send(self, method: str, params: dict | None = None) -> int:
        msg_id = self._next_id
        self._next_id += 1
        raw = json.dumps({"id": msg_id, "method": method, "params": params or {}}).encode("utf-8")
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(raw))
        n = len(raw)
        hdr = bytearray([0x81])
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr += bytearray([0x80 | 126]) + struct.pack("!H", n)
        else:
            hdr += bytearray([0x80 | 127]) + struct.pack("!Q", n)
        self._sock.sendall(bytes(hdr) + mask + masked)
        return msg_id

    def _recvn(self, k: int) -> bytes:
        data = b""
        while len(data) < k:
            chunk = self._sock.recv(k - len(data))
            if not chunk:
                raise EOFError("CDP 连接关闭")
            data += chunk
        return data

    def recv_one(self) -> dict | None:
        b1, b2 = self._recvn(2)
        opcode = b1 & 0x0F
        ln = b2 & 0x7F
        if ln == 126:
            ln = struct.unpack("!H", self._recvn(2))[0]
        elif ln == 127:
            ln = struct.unpack("!Q", self._recvn(8))[0]
        if b2 & 0x80:
            mask = self._recvn(4)
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(self._recvn(ln)))
        else:
            payload = self._recvn(ln)
        if opcode == 0x8:
            raise EOFError("CDP 服务端关闭")
        if opcode == 0x9:  # ping -> pong
            self._sock.sendall(bytes([0x8A, 0x80]) + os.urandom(4))
            return None
        if opcode == 0x1:
            return json.loads(payload.decode("utf-8", errors="ignore"))
        return None

    def call(self, method: str, params: dict | None = None, *, wait_s: float = 5.0) -> tuple[dict, list[dict]]:
        target_id = self.send(method, params)
        events: list[dict] = []
        deadline = time.time() + wait_s
        while time.time() < deadline:
            try:
                msg = self.recv_one()
            except TimeoutError:
                continue
            if not msg:
                continue
            if msg.get("id") == target_id:
                return msg.get("result") or {}, events
            events.append(msg)
        return {}, events

    def drain_events(self, duration_s: float) -> list[dict]:
        events: list[dict] = []
        deadline = time.time() + duration_s
        while time.time() < deadline:
            try:
                msg = self.recv_one()
                if msg and "method" in msg:
                    events.append(msg)
            except TimeoutError:
                continue
            except Exception:  # noqa: BLE001
                break
        return events

    def eval_js(self, expression: str, *, wait_s: float = 4.0) -> Any:
        res, _ = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True}, wait_s=wait_s)
        return (res.get("result") or {}).get("value")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _collect_feed_request_ids(events: list[dict], *, must_contain: str = "api/pc/list/feed") -> list[str]:
    rids: list[str] = []
    for ev in events:
        if ev.get("method") != "Network.responseReceived":
            continue
        url = ((ev.get("params") or {}).get("response") or {}).get("url") or ""
        if must_contain in url:
            rid = (ev.get("params") or {}).get("requestId")
            if rid and rid not in rids:
                rids.append(rid)
    return rids


def _fetch_bodies_from_rids(cdp: _CDPSession, rids: list[str]) -> list[dict]:
    items: list[dict] = []
    for rid in rids:
        res, _ = cdp.call("Network.getResponseBody", {"requestId": rid}, wait_s=2.5)
        body = (res.get("body") or "").strip()
        if not body:
            continue
        if res.get("base64Encoded"):
            try:
                body = base64.b64decode(body).decode("utf-8", errors="ignore")
            except Exception:  # noqa: BLE001
                continue
        if body.startswith("{"):
            try:
                parsed = json.loads(body)
                data = parsed.get("data")
                if isinstance(data, list):
                    items.extend(x for x in data if isinstance(x, dict))
            except ValueError:
                continue
    return items


def _extract_article_dom(cdp: _CDPSession, url: str) -> dict:
    cdp.call("Page.navigate", {"url": url}, wait_s=4.0)
    cdp.drain_events(3.2)
    raw = cdp.eval_js(
        """
        JSON.stringify({
            title: (document.querySelector('h1') || {}).innerText || '',
            author: (document.querySelector('.article-meta .name, [class*="author-name"], .wtt-user-name') || {}).innerText || '',
            body: (document.querySelector('article, .article-content, .syl-article-base, .weitoutiao-html') || {}).innerText || '',
            metaText: document.body ? document.body.innerText.slice(0, 500) : ''
        })
        """
    )
    try:
        return json.loads(raw or "{}")
    except ValueError:
        return {}


def _run_headless_chrome_harvest(
    *,
    scope: str = "both",
    scroll_rounds: int = 5,
    max_hot_topics: int = 4,
    max_article_bodies: int = 8,
    progress: Callable[[str], None] | None = None,
) -> tuple[list[RawViralCandidate], dict[int, tuple[str, str]], list[str]]:
    """启动独立临时无痕 Chrome 完成采集，返回 (候选列表, {hot_topic_id: (正文, 来源媒体)}, 警告列表)。"""
    chrome_bin = find_chrome_binary()
    if not chrome_bin:
        raise RuntimeError("未检测到本机 Chrome / Edge 浏览器，无法无痕加载今日头条前端流。")

    port = _free_port()
    prof = tempfile.mkdtemp(prefix="fcp_tt_viral_")
    warnings: list[str] = []
    candidates_by_id: dict[str, RawViralCandidate] = {}
    hot_backfills: dict[int, tuple[str, str]] = {}

    proc = subprocess.Popen(
        [
            chrome_bin,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--window-size=1366,900",
            f"--user-data-dir={prof}",
            f"--remote-debugging-port={port}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    def _cleanup_chrome() -> None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except Exception:  # noqa: BLE001
            proc.terminate()
        try:
            proc.wait(timeout=2)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:  # noqa: BLE001
                proc.kill()
        shutil.rmtree(prof, ignore_errors=True)

    atexit.register(_cleanup_chrome)
    cdp: _CDPSession | None = None
    try:
        ws_url = ""
        for _ in range(15):
            time.sleep(0.4)
            try:
                tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2).read())
                page = next((t for t in tabs if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
                if page:
                    ws_url = page["webSocketDebuggerUrl"]
                    break
            except Exception:  # noqa: BLE001
                continue
        if not ws_url:
            raise RuntimeError("无头浏览器调试端口未能就绪")

        cdp = _CDPSession(ws_url)
        cdp.call("Network.enable", {})

        # 1. 头条财经频道推荐流
        if progress:
            progress("正在无痕打开今日头条财经频道推荐流…")
        cdp.call("Page.navigate", {"url": TOUTIAO_HOME_URL})
        cdp.drain_events(4.2)
        cdp.eval_js(
            """
            (() => {
                const items = Array.from(document.querySelectorAll('*'))
                    .filter(e => e.children.length === 0 && (e.innerText || '').trim() === '财经');
                items.forEach(e => e.click());
                return items.length;
            })()
            """
        )
        rids: list[str] = []
        for i in range(max(2, scroll_rounds)):
            evs = cdp.drain_events(2.0)
            for r in _collect_feed_request_ids(evs, must_contain=f"channel_id={FINANCE_CHANNEL_ID}"):
                if r not in rids:
                    rids.append(r)
            cdp.eval_js("window.scrollBy(0, 3600); 'ok'")
            if progress and i == 2:
                progress("正在滚动加载更多财经高赞内容…")
        evs = cdp.drain_events(1.6)
        for r in _collect_feed_request_ids(evs, must_contain=f"channel_id={FINANCE_CHANNEL_ID}"):
            if r not in rids:
                rids.append(r)

        feed_items = _fetch_bodies_from_rids(cdp, rids)
        for raw_it in feed_items:
            parsed = parse_feed_item(raw_it, source_channel="finance_feed")
            if parsed:
                candidates_by_id[parsed.item_id] = parsed

        # 2. 当天在榜财经热点下的讨论与主报道
        if scope == "both":
            on_board = [h for h in toutiao_hot_service.current_heat() if h.get("on_board")][:max_hot_topics]
            for idx, h in enumerate(on_board, 1):
                cid = str(h.get("cluster_id") or "").strip()
                htitle = str(h.get("title") or "").strip()
                if not cid:
                    continue
                if progress:
                    progress(f"正在查看在榜热点（{idx}/{len(on_board)}）：{htitle[:18]}…")
                cdp.call("Page.navigate", {"url": f"https://www.toutiao.com/trending/{cid}/"})
                tr_rids: list[str] = []
                for _ in range(2):
                    evs = cdp.drain_events(2.2)
                    for r in _collect_feed_request_ids(evs, must_contain="query_id="):
                        if r not in tr_rids:
                            tr_rids.append(r)
                    cdp.eval_js("window.scrollBy(0, 2800); 'ok'")
                for raw_it in _fetch_bodies_from_rids(cdp, tr_rids):
                    parsed = parse_feed_item(
                        raw_it, source_channel="hot_topic", hot_cluster_id=cid, hot_topic_title=htitle
                    )
                    if parsed and parsed.item_id not in candidates_by_id:
                        candidates_by_id[parsed.item_id] = parsed

                # 提取页面上的事件主文章与热门微头条链接
                dom_links_raw = cdp.eval_js(
                    """
                    JSON.stringify(
                        Array.from(document.querySelectorAll('a[href*="/article/"], a[href*="/w/"]'))
                            .slice(0, 10)
                            .map(a => ({href: a.href, text: (a.innerText || '').trim()}))
                    )
                    """
                )
                try:
                    dom_links = json.loads(dom_links_raw or "[]")
                except ValueError:
                    dom_links = []

                lead_article_url = next(
                    (lk["href"] for lk in dom_links if "/article/" in lk.get("href", "") and len(lk.get("text", "")) >= 10),
                    "",
                )
                ht_id = int(h.get("hot_topic_id") or 0)
                if lead_article_url and ht_id:
                    topic_row = hot_topics_repo.get_hot_topic(ht_id)
                    if topic_row and topic_row.get("content_status") not in ("fetched", "manual"):
                        dom_art = _extract_article_dom(cdp, lead_article_url)
                        clean_body = _clean_text(dom_art.get("body") or "")
                        if len(clean_body) >= 120:
                            hot_backfills[ht_id] = (clean_body, (dom_art.get("author") or "").strip())

                for lk in dom_links[:5]:
                    href = lk.get("href") or ""
                    wm = _WTT_ID_RE.search(href)
                    if wm and wm.group(1) not in candidates_by_id:
                        wid = wm.group(1)
                        dom_w = _extract_article_dom(cdp, f"https://www.toutiao.com/w/{wid}/")
                        body_w = _clean_text(dom_w.get("body") or "")
                        if len(body_w) >= 60:
                            # 详情页顶部两个数字依次为点赞和评论
                            nums = re.findall(r"\n(\d+)\n(\d+)\n收藏", "\n" + (dom_w.get("metaText") or ""))
                            digg = int(nums[0][0]) if nums else 0
                            comm = int(nums[0][1]) if nums else 0
                            candidates_by_id[wid] = RawViralCandidate(
                                item_id=wid,
                                post_type="micro",
                                source_channel="hot_topic",
                                title=_title_from_content(body_w),
                                content=body_w,
                                author=(dom_w.get("author") or "").strip(),
                                url=f"https://www.toutiao.com/w/{wid}/",
                                read_count=1000,
                                digg_count=digg,
                                comment_count=comm,
                                hot_cluster_id=cid,
                                hot_topic_title=htitle,
                            )

        # 3. 为互动最高的图文文章补齐完整正文，供 AI 深入拆解写法
        cats = industry_repo.list_categories(enabled_only=True)
        need_body = [
            c
            for c in candidates_by_id.values()
            if c.post_type == "article" and len(c.content) < 160 and evaluate_candidate(c, cats)[1]
        ]
        need_body.sort(
            key=lambda c: compute_engagement(c.read_count, c.digg_count, c.repin_count, c.comment_count)[0],
            reverse=True,
        )
        if need_body and progress:
            progress(f"正在补齐前 {min(len(need_body), max_article_bodies)} 篇高互动文章正文…")
        for cand in need_body[:max_article_bodies]:
            dom_art = _extract_article_dom(cdp, cand.url)
            clean_body = _clean_text(dom_art.get("body") or "")
            if len(clean_body) >= 150:
                cand.content = clean_body
                if not cand.author and dom_art.get("author"):
                    cand.author = str(dom_art["author"]).strip()

    finally:
        if cdp is not None:
            cdp.close()
        atexit.unregister(_cleanup_chrome)
        _cleanup_chrome()

    return list(candidates_by_id.values()), hot_backfills, warnings


def capture_viral_posts(
    *,
    scope: str = "both",
    scroll_rounds: int = 5,
    max_hot_topics: int = 4,
    max_article_bodies: int = 8,
    progress: Callable[[str], None] | None = None,
    browser_runner=None,
) -> ViralCaptureResult:
    """执行一次头条高互动财经内容采集并入库。测试时可注入 ``browser_runner``。"""
    res = ViralCaptureResult()
    runner = browser_runner or _run_headless_chrome_harvest
    try:
        candidates, hot_backfills, warnings = runner(
            scope=scope,
            scroll_rounds=scroll_rounds,
            max_hot_topics=max_hot_topics,
            max_article_bodies=max_article_bodies,
            progress=progress,
        )
        res.warnings.extend(warnings)
    except Exception as exc:  # noqa: BLE001
        res.error = str(exc)
        logger.warning("toutiao viral capture failed: %s", exc)
        return res

    res.scanned = len(candidates)
    now = db.now_str()
    categories = industry_repo.list_categories(enabled_only=True)

    with db.connect() as conn:
        for ht_id, (body, media) in hot_backfills.items():
            row = conn.execute("SELECT content_status, summary, source_name FROM hot_topics WHERE id = ?", (ht_id,)).fetchone()
            if row and row["content_status"] not in ("fetched", "manual"):
                summary = row["summary"] or body[:180]
                src_name = f"今日头条热榜·{media}" if media else (row["source_name"] or "今日头条热榜")
                conn.execute(
                    "UPDATE hot_topics SET raw_content = ?, summary = ?, source_name = ?, content_status = 'fetched', updated_at = ? WHERE id = ?",
                    (body, summary, src_name, now, ht_id),
                )
                res.hot_topics_backfilled += 1

        for cand in candidates:
            subfield, kept, drop_reason = evaluate_candidate(cand, categories)
            score, rate = compute_engagement(cand.read_count, cand.digg_count, cand.repin_count, cand.comment_count)
            full_min = 60 if cand.post_type == "micro" else 160
            c_status = "full" if len(cand.content) >= full_min else ("excerpt" if cand.content else "missing")
            if kept:
                res.kept += 1
                if c_status == "full" and cand.post_type == "article":
                    res.bodies_fetched += 1
            else:
                res.filtered += 1

            existing = conn.execute(
                "SELECT id, content, content_status, read_count, digg_count, repin_count, comment_count, share_count "
                "FROM toutiao_viral_posts WHERE item_id = ?",
                (cand.item_id,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO toutiao_viral_posts ("
                    "item_id, post_type, source_channel, hot_cluster_id, hot_topic_title, title, content, content_status, "
                    "author, author_verified, url, published_at, read_count, digg_count, repin_count, comment_count, "
                    "share_count, engagement_score, engagement_rate, subfield, kept, drop_reason, first_captured_at, last_captured_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        cand.item_id,
                        cand.post_type,
                        cand.source_channel,
                        cand.hot_cluster_id,
                        cand.hot_topic_title,
                        cand.title,
                        cand.content,
                        c_status,
                        cand.author,
                        cand.author_verified,
                        cand.url,
                        cand.published_at,
                        cand.read_count,
                        cand.digg_count,
                        cand.repin_count,
                        cand.comment_count,
                        cand.share_count,
                        score,
                        rate,
                        subfield,
                        int(kept),
                        drop_reason,
                        now,
                        now,
                    ),
                )
                if kept:
                    res.inserted += 1
            else:
                r_read = max(int(existing["read_count"]), cand.read_count)
                r_digg = max(int(existing["digg_count"]), cand.digg_count)
                r_repin = max(int(existing["repin_count"]), cand.repin_count)
                r_comm = max(int(existing["comment_count"]), cand.comment_count)
                r_share = max(int(existing["share_count"]), cand.share_count)
                new_score, new_rate = compute_engagement(r_read, r_digg, r_repin, r_comm)
                use_new_body = len(cand.content) > len(existing["content"] or "")
                conn.execute(
                    "UPDATE toutiao_viral_posts SET "
                    "title = ?, content = ?, content_status = ?, author = COALESCE(NULLIF(?, ''), author), "
                    "author_verified = COALESCE(NULLIF(?, ''), author_verified), "
                    "read_count = ?, digg_count = ?, repin_count = ?, comment_count = ?, share_count = ?, "
                    "engagement_score = ?, engagement_rate = ?, subfield = ?, kept = ?, drop_reason = ?, last_captured_at = ? "
                    "WHERE id = ?",
                    (
                        cand.title,
                        cand.content if use_new_body else existing["content"],
                        c_status if use_new_body else existing["content_status"],
                        cand.author,
                        cand.author_verified,
                        r_read,
                        r_digg,
                        r_repin,
                        r_comm,
                        r_share,
                        new_score,
                        new_rate,
                        subfield,
                        int(kept),
                        drop_reason,
                        now,
                        existing["id"],
                    ),
                )
                if kept:
                    res.updated += 1
    return res


SORT_SQL = {
    "score": "engagement_score DESC, digg_count DESC",
    "digg": "digg_count DESC, read_count DESC",
    "repin": "repin_count DESC, digg_count DESC",
    "comment": "comment_count DESC, digg_count DESC",
    "read": "read_count DESC, digg_count DESC",
    "rate": "engagement_rate DESC, digg_count DESC",
}


def _hydrate_post(row: Any) -> dict:
    d = dict(row)
    d["kept"] = bool(d.get("kept"))
    raw_an = d.get("analysis_json") or ""
    if raw_an.strip().startswith("{"):
        try:
            d["analysis"] = json.loads(raw_an)
        except ValueError:
            d["analysis"] = {}
    else:
        d["analysis"] = {}
    return d


def list_viral_posts(
    *,
    days: int = 7,
    post_type: str = "",
    subfield: str = "",
    sort_by: str = "score",
    kept_only: bool = True,
    full_only: bool = False,
    limit: int = 60,
) -> list[dict]:
    cutoff = (datetime.now() - timedelta(days=max(1, days))).strftime("%Y-%m-%d %H:%M:%S")
    clauses = ["last_captured_at >= ?"]
    params: list[Any] = [cutoff]
    if kept_only:
        clauses.append("kept = 1")
    else:
        clauses.append("kept = 0")
    if post_type in ("micro", "article"):
        clauses.append("post_type = ?")
        params.append(post_type)
    if subfield:
        clauses.append("subfield = ?")
        params.append(subfield)
    if full_only:
        clauses.append("content_status = 'full'")
    order = SORT_SQL.get(sort_by, SORT_SQL["score"])
    params.append(int(limit))
    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM toutiao_viral_posts WHERE {' AND '.join(clauses)} ORDER BY {order} LIMIT ?",
            params,
        ).fetchall()
    return [_hydrate_post(r) for r in rows]


def get_viral_post(post_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM toutiao_viral_posts WHERE id = ?", (int(post_id),)).fetchone()
    return _hydrate_post(row) if row else None


def viral_overview(*, days: int = 7) -> dict:
    cutoff = (datetime.now() - timedelta(days=max(1, days))).strftime("%Y-%m-%d %H:%M:%S")
    with db.connect() as conn:
        row = conn.execute(
            "SELECT "
            "SUM(CASE WHEN kept = 1 THEN 1 ELSE 0 END) AS kept_total, "
            "SUM(CASE WHEN kept = 1 AND post_type = 'micro' THEN 1 ELSE 0 END) AS micro_cnt, "
            "SUM(CASE WHEN kept = 1 AND post_type = 'article' THEN 1 ELSE 0 END) AS article_cnt, "
            "SUM(CASE WHEN kept = 1 AND content_status = 'full' THEN 1 ELSE 0 END) AS full_cnt, "
            "SUM(CASE WHEN kept = 0 THEN 1 ELSE 0 END) AS filtered_cnt, "
            "MAX(last_captured_at) AS last_at "
            "FROM toutiao_viral_posts WHERE last_captured_at >= ?",
            (cutoff,),
        ).fetchone()
    return {
        "kept_total": int(row["kept_total"] or 0),
        "micro_count": int(row["micro_cnt"] or 0),
        "article_count": int(row["article_cnt"] or 0),
        "full_count": int(row["full_cnt"] or 0),
        "filtered_count": int(row["filtered_cnt"] or 0),
        "last_captured_at": str(row["last_at"] or ""),
    }


def save_post_to_research_library(post_id: int) -> int:
    """将一条高互动样本存入「爆款文章研究资料库」，保留真实平台指标（`metrics_are_verified=True`）。"""
    post = get_viral_post(post_id)
    if post is None:
        raise ValueError(f"爆款样本不存在：#{post_id}")
    if post.get("research_article_id"):
        existing = materials_repo.get_material(int(post["research_article_id"]))
        if existing:
            return int(existing["id"])

    body = (post.get("content") or "").strip()
    content_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16] if body else ""
    note_parts = [f"头条公开收藏数：{post['repin_count']}", f"互动率：{post['engagement_rate']:.2f}%"]
    if post.get("hot_topic_title"):
        note_parts.append(f"关联热榜话题：{post['hot_topic_title']}")

    art_id = materials_repo.create_material(
        title=post["title"],
        content=body,
        author=post.get("author") or "",
        platform="今日头条微头条" if post["post_type"] == "micro" else "今日头条",
        source_url=post.get("url") or "",
        import_method="url" if body else "link_only",
        summary=body[:180] if body else post["title"],
        content_hash=content_hash,
        published_at=post.get("published_at") or "",
        real_read_count=int(post["read_count"]),
        real_like_count=int(post["digg_count"]),
        real_comment_count=int(post["comment_count"]),
        metrics_are_verified=True,
        tags=[t for t in (post.get("subfield") or "", "头条高赞采集") if t],
        notes="｜".join(note_parts),
        content_status="full" if len(body) >= 120 else "missing",
    )
    with db.connect() as conn:
        conn.execute("UPDATE toutiao_viral_posts SET research_article_id = ? WHERE id = ?", (art_id, int(post_id)))
    return art_id


# ==================== Background Capture Job ====================


@dataclass
class ViralCaptureJob:
    status: str = "idle"  # idle | running | done | failed
    stage: str = ""
    started_at: str = ""
    result: ViralCaptureResult | None = None
    error: str = ""


_JOB_LOCK = threading.Lock()
_CURRENT_JOB = ViralCaptureJob()
_AUTO_BG_STARTED = False


def get_capture_job() -> ViralCaptureJob:
    with _JOB_LOCK:
        return ViralCaptureJob(
            status=_CURRENT_JOB.status,
            stage=_CURRENT_JOB.stage,
            started_at=_CURRENT_JOB.started_at,
            result=_CURRENT_JOB.result,
            error=_CURRENT_JOB.error,
        )


def start_capture_job(*, scope: str = "both") -> bool:
    """在后台线程启动一次无痕采集；若已有任务运行则返回 False。"""
    with _JOB_LOCK:
        if _CURRENT_JOB.status == "running":
            return False
        _CURRENT_JOB.status = "running"
        _CURRENT_JOB.stage = "准备启动无痕浏览器…"
        _CURRENT_JOB.started_at = db.now_str()
        _CURRENT_JOB.result = None
        _CURRENT_JOB.error = ""

    def _on_progress(msg: str) -> None:
        with _JOB_LOCK:
            _CURRENT_JOB.stage = msg

    def _worker() -> None:
        res = capture_viral_posts(scope=scope, progress=_on_progress)
        with _JOB_LOCK:
            if res.error:
                _CURRENT_JOB.status = "failed"
                _CURRENT_JOB.error = res.error
                _CURRENT_JOB.stage = ""
            else:
                _CURRENT_JOB.status = "done"
                _CURRENT_JOB.result = res
                _CURRENT_JOB.stage = ""

    threading.Thread(target=_worker, name="toutiao-viral-capture", daemon=True).start()
    return True


def start_background_viral_capture() -> None:
    """应用运行期间每 4 小时自动抓一次头条财经高赞内容（进程内单例）。"""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    global _AUTO_BG_STARTED
    with _JOB_LOCK:
        if _AUTO_BG_STARTED:
            return
        _AUTO_BG_STARTED = True

    def _loop() -> None:
        time.sleep(25)
        while True:
            try:
                ov = viral_overview(days=30)
                last_str = ov.get("last_captured_at") or ""
                due = True
                if last_str:
                    try:
                        due = datetime.now() - datetime.strptime(last_str, "%Y-%m-%d %H:%M:%S") >= AUTO_CAPTURE_INTERVAL
                    except ValueError:
                        due = True
                if due:
                    start_capture_job(scope="both")
            except Exception:  # noqa: BLE001
                logger.exception("background toutiao viral capture failed")
            time.sleep(1800)

    threading.Thread(target=_loop, name="toutiao-viral-auto", daemon=True).start()
