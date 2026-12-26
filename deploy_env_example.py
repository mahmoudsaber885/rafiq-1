# -*- coding: utf-8 -*-
"""Copy this file to `deploy_env.py` on the hosting server and set your values.

`deploy_env.py` is read automatically by server.py at startup (never upload it to GitHub).
"""
import os


def apply():
    os.environ.setdefault("RAFIQ_ACCESS_PASSWORD", "ضع-باسورد-دخول-قوي-هنا")
    os.environ.setdefault("RAFIQ_GUEST_CODE", "ضع-كود-رابط-الضيوف-هنا")
    os.environ.setdefault("RAFIQ_SECRET", "ضع-نص-عشوائي-طويل-هنا")
