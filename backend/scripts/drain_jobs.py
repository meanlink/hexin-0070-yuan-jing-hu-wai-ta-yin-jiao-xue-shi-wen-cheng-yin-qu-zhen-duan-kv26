"""一次性排空判分任务队列并计时。

一天三个班 120 张扫描交齐后，可用本脚本在单进程、单连接内把排队的
``match_rubbing_texture`` 任务全部判完；字典按纸材只训练一次、石板配置与
参考格进程内缓存，跨任务复用。生产环境由 ``python -m core.queue_worker``
常驻消费（同样使用长连接），本脚本适合批处理与验收。
"""

import time

from core.queue_worker import connect, perform_one


def drain() -> tuple[int, float]:
    conn = connect()
    count = 0
    started = time.perf_counter()
    try:
        while perform_one(conn):
            count += 1
    finally:
        conn.close()
    return count, time.perf_counter() - started


def main():
    count, elapsed = drain()
    print(f"graded {count} queued job(s) in {elapsed:.3f}s")
    if count and elapsed > 6:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
