"""Dual PyQt6 / PyQt5 Qt compatibility layer for FastMCL.

Imports PyQt6 by default, falling back cleanly to PyQt5 (e.g. Windows 7 / Python 3.8).
Exposes ``QT_API`` (``6`` or ``5``), ``QtCore``, ``QtGui``, ``QtWidgets``, ``Qt``,
and lazy loaders ``import_qt_svg()`` and ``import_qt_webengine()``.
"""
from __future__ import annotations

import os
import sys

QT_API: int = 0
QT_PKG_NAME: str = ""
QtCore = None
QtGui = None
QtWidgets = None
Qt = None

_PREF = (os.environ.get("FASTMCL_QT_API") or "").strip()


def _load_qt():
    global QT_API, QT_PKG_NAME, QtCore, QtGui, QtWidgets, Qt
    order = ("PyQt5", "PyQt6") if _PREF == "5" else (("PyQt6",) if _PREF == "6" else ("PyQt6", "PyQt5"))
    last_err = None
    for pkg in order:
        try:
            if pkg == "PyQt6":
                from PyQt6 import QtCore as _c, QtGui as _g, QtWidgets as _w
                QT_API = 6
                QT_PKG_NAME = "PyQt6"
                QtCore, QtGui, QtWidgets, Qt = _c, _g, _w, _c.Qt
                return
            from PyQt5 import QtCore as _c, QtGui as _g, QtWidgets as _w
            QT_API = 5
            QT_PKG_NAME = "PyQt5"
            QtCore, QtGui, QtWidgets, Qt = _c, _g, _w, _c.Qt
            # Align Qt5 namespace layout with PyQt6 so callers need zero conditional imports.
            if not hasattr(QtGui, "QAction") and hasattr(QtWidgets, "QAction"):
                QtGui.QAction = QtWidgets.QAction
            if not hasattr(QtGui, "QShortcut") and hasattr(QtWidgets, "QShortcut"):
                QtGui.QShortcut = QtWidgets.QShortcut
            # Enable High-DPI scaling automatically on Qt5 when QApplication has not been created yet.
            if _w.QApplication.instance() is None:
                for attr_name in ("AA_EnableHighDpiScaling", "AA_UseHighDpiPixmaps"):
                    attr = getattr(Qt, attr_name, None)
                    if attr is not None:
                        try:
                            _c.QCoreApplication.setAttribute(attr, True)
                        except Exception:
                            pass
            return
        except ImportError as exc:
            last_err = exc
    raise ImportError(f"Neither PyQt6 nor PyQt5 could be imported: {last_err}")


_load_qt()


def import_qt_svg():
    """Lazily import QtSvg (returns module exposing QSvgRenderer)."""
    if QT_API == 6:
        from PyQt6 import QtSvg
        return QtSvg
    from PyQt5 import QtSvg
    return QtSvg


def import_qt_webengine():
    """Lazily import QtWebEngine, returning ``(QtWebEngineCore_like, QtWebEngineWidgets)``."""
    if QT_API == 6:
        from PyQt6 import QtWebEngineCore, QtWebEngineWidgets
        return QtWebEngineCore, QtWebEngineWidgets
    from PyQt5 import QtWebEngineWidgets
    return QtWebEngineWidgets, QtWebEngineWidgets


def supports_windows_wam() -> bool:
    """Return True only on Windows 10+ where WAM broker + pymsalruntime are available."""
    if sys.platform != "win32":
        return False
    try:
        if sys.getwindowsversion().major < 10:
            return False
    except Exception:
        pass
    try:
        import importlib.util
        return importlib.util.find_spec("pymsalruntime") is not None
    except Exception:
        return False
