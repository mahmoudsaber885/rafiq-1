# -*- coding: utf-8 -*-
"""Run by an external scheduler (e.g. PythonAnywhere scheduled task).

Sends the state report only if it is due (enabled + right time/frequency + not sent today).
Example cron / scheduled task command:
    /home/USER/.virtualenvs/rafiq/bin/python /home/USER/rafiq/run_report_task.py
"""
import json

import report

if __name__ == "__main__":
    res = report.maybe_send_scheduled()
    print(json.dumps(res, ensure_ascii=False) if res else "not due")
