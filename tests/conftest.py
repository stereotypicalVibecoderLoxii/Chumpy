"""Pytest session defaults for headless Qt test execution."""

import os

# Ensure Qt tests use offscreen QPA unless caller explicitly selected one.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtQuickControls2

QtQuickControls2.QQuickStyle.setStyle("Basic")

