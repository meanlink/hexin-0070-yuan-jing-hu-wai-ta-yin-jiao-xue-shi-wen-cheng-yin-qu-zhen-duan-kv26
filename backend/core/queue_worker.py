import logging
import signal
import threading
import time

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from core.config import DATABASE_URL
from core.errors import DomainError
from core.readiness import heartbeat
from domain.tasks import run

log = logging.getLogger(__name__)
stop = threading.Event()


def connect():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=5)


def publish_heartbeat():
    while not stop.is_set():
        try:
            heartbeat()
        except Exception:
            log.exception("Cannot update heartbeat")
        stop.wait(3)


def perform_one(conn=None) -> bool:
    """领取并处理一个排队任务，全部写入在该连接的单个事务内提交。

    传入长连接时跨任务复用（常驻 worker / 批处理）；不传则自建并关闭连接，
    保留早期 ``perform_one()`` 的调用方式。``SELECT ... FOR UPDATE SKIP LOCKED``
    取得的行锁随成功提交或失败回滚释放，多 worker 并发时不会重复领取。
    """
    own_conn = conn is None
    if own_conn:
        conn = connect()
    try:
        job = conn.execute(
            "SELECT id, kind, payload FROM jobs WHERE status='queued' "
            "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"
        ).fetchone()
        if job is None:
            conn.rollback()
            return False

        try:
            result = Jsonb(run(conn, job["kind"], job["payload"]))
            conn.execute(
                "UPDATE jobs SET status='succeeded', result=%s, completed_at=now() WHERE id=%s",
                (result, job["id"]),
            )
            conn.commit()
        except DomainError as exc:
            conn.rollback()
            conn.execute(
                "UPDATE jobs SET status='failed', error=%s, completed_at=now() WHERE id=%s",
                (exc.detail, job["id"]),
            )
            conn.commit()
        except Exception:
            log.exception("Job %s failed", job["id"])
            conn.rollback()
            conn.execute(
                "UPDATE jobs SET status='failed', error='Internal calculation error', "
                "completed_at=now() WHERE id=%s",
                (job["id"],),
            )
            conn.commit()
        return True
    finally:
        if own_conn:
            conn.close()


def main():
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    logging.basicConfig(level=logging.INFO)
    conn = connect()
    conn.execute("SELECT 1 FROM jobs LIMIT 1")
    conn.commit()
    threading.Thread(target=publish_heartbeat, daemon=True).start()
    while not stop.is_set():
        try:
            if not perform_one(conn):
                stop.wait(0.25)
        except Exception:
            log.exception("Worker could not transact")
            time.sleep(1)
            try:
                conn.close()
            except Exception:
                pass
            conn = connect()


if __name__ == "__main__":
    main()
