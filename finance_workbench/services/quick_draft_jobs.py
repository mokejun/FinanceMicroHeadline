"""一键出稿后台任务：在独立线程里运行，页面重跑、切换页面或刷新浏览器都不会中断。

本应用是单用户本地工具，任务状态保存在进程内存中；应用重启后进行中的任务会丢失，
但已生成的稿件都已写入数据库，可在「定稿发布」找回。
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field

from finance_workbench.logging_utils import get_logger
from finance_workbench.models import hot_topics_repo
from finance_workbench.services import quick_draft_service

logger = get_logger(__name__)


@dataclass
class QuickDraftJob:
    id: str
    topic_id: int
    topic_title: str
    status: str = "running"  # running / done / failed
    current_step: str = "准备中"
    finished_steps: list[str] = field(default_factory=list)
    result: quick_draft_service.QuickDraftResult | None = None
    error: str = ""
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    @property
    def elapsed_seconds(self) -> int:
        return int((self.finished_at or time.time()) - self.started_at)


_LOCK = threading.Lock()
_JOBS: dict[str, QuickDraftJob] = {}
_ORDER: list[str] = []
_THREADS: dict[str, threading.Thread] = {}


def _run(job: QuickDraftJob, kwargs: dict) -> None:
    def progress(label: str, state: str) -> None:
        with _LOCK:
            if state == "running":
                job.current_step = label
            elif label not in job.finished_steps:
                job.finished_steps.append(label)

    try:
        res = quick_draft_service.run_quick_draft(job.topic_id, progress=progress, **kwargs)
        with _LOCK:
            job.result, job.status = res, "done"
    except quick_draft_service.QuickDraftError as exc:
        with _LOCK:
            job.error, job.status = str(exc), "failed"
    except Exception as exc:  # noqa: BLE001
        logger.exception("quick draft job crashed")
        with _LOCK:
            job.error, job.status = f"出稿意外中断：{exc}", "failed"
    finally:
        with _LOCK:
            job.finished_at = time.time()


def running_job() -> QuickDraftJob | None:
    with _LOCK:
        return next((_JOBS[i] for i in reversed(_ORDER) if _JOBS[i].status == "running"), None)


def start_job(topic_id: int, **kwargs) -> QuickDraftJob:
    """启动出稿；同一时间只跑一个任务，已有任务在跑时直接返回它。"""
    current = running_job()
    if current is not None:
        return current
    topic = hot_topics_repo.get_hot_topic(int(topic_id))
    job = QuickDraftJob(id=uuid.uuid4().hex[:12], topic_id=int(topic_id), topic_title=(topic or {}).get("title", f"#{topic_id}"))
    thread = threading.Thread(target=_run, args=(job, kwargs), name=f"quick-draft-{job.id}", daemon=True)
    with _LOCK:
        _JOBS[job.id] = job
        _ORDER.append(job.id)
        _THREADS[job.id] = thread
        del _ORDER[:-20]
    thread.start()
    return job


def get_job(job_id: str) -> QuickDraftJob | None:
    with _LOCK:
        return _JOBS.get(job_id)


def latest_job() -> QuickDraftJob | None:
    with _LOCK:
        return _JOBS[_ORDER[-1]] if _ORDER else None


def wait(job_id: str, timeout: float | None = None) -> QuickDraftJob | None:
    thread = _THREADS.get(job_id)
    if thread is not None:
        thread.join(timeout)
    return get_job(job_id)
