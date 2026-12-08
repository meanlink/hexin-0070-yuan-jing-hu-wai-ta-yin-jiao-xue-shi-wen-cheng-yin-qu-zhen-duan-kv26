"""按当前灰度规则重算全部未签拓片：

    python -m scripts.recompute_grades            # 用激活规则
    python -m scripts.recompute_grades --version 2

只依赖库里已存的整张扫描像素与开单登记读数，不需要重新扫描。
"""

import argparse
import json

from core.bootstrap import migrate
from core.db import transaction
from domain import recompute


def main():
    parser = argparse.ArgumentParser(description="Recompute unsigned rubbings under a grayscale rule")
    parser.add_argument("--version", type=int, default=None, help="grading_rules.version to use")
    parser.add_argument("--session", type=int, default=None, help="recompute one unsigned session")
    args = parser.parse_args()

    migrate()
    with transaction() as conn:
        summary = recompute.recompute(
            conn, rule_version=args.version, session_id=args.session,
            note="scripts.recompute_grades",
        )
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
