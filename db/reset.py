#!/usr/bin/env python3
"""
Restore gymbook.db from the pristine snapshot in db/seed.db.

Use this when the application is not running; the manager account has the same
action as a button on the dashboard.

    python3 db/reset.py
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(HERE, "seed.db")
DST = os.path.join(ROOT, "gymbook.db")

if not os.path.exists(SRC):
    sys.exit("db/seed.db not found — run: python3 db/generate_data.py")

for suffix in ("", "-wal", "-shm"):
    path = DST + suffix
    if os.path.exists(path):
        os.remove(path)
shutil.copy(SRC, DST)
print(f"restored {DST} from db/seed.db")
print("start the app again; the credential table is recreated on start-up")
