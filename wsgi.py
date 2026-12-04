"""Ponto de entrada para hospedagens WSGI (gunicorn, PythonAnywhere etc.).

Use um único processo (por exemplo, `gunicorn --workers 1 --threads 4 wsgi:application`).
"""
from calendario.inicio import montar

application = montar()
