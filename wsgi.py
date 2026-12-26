# -*- coding: utf-8 -*-
"""WSGI entry point — fallback for hosts that only support WSGI (not ASGI).

Requires: pip install a2wsgi
"""
from a2wsgi import ASGIMiddleware

from server import app as asgi_app

application = ASGIMiddleware(asgi_app)
