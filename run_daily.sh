#!/bin/sh
# 収集→応募を1回実行。cron例: 0 9 * * * cd /path/to/kensho && ./run_daily.sh >> log.txt 2>&1
python3 discover.py && python3 entry.py run
