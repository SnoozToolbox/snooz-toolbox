"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2026
See the file LICENCE for full license details.

Welcome window, shown when Snooz starts (MainWindow) until the user asks not to see it
again: what a first analysis needs, and the way to the guide "Your first analysis" and
to the example data.

open_first_analysis() opens the guide; the "New to Snooz?" buttons of the tools and of
the home page and the Help menu use it too.
Its look is in the WELCOME section of the style sheet.
"""
from qtpy import QtCore, QtGui, QtWidgets
from qtpy.QtCore import Qt

import config
from commons.fonts import text_label
from commons.theme_helpers import SnoozLogo
from Managers.StyleManager import is_dark_theme

# The three things to know before a first analysis: (title, text)
_STEPS = (
    ("Prepare your files",
     "Each PSG file needs its annotation file, with the sleep stages, in the Snooz format. "
     "The Preprocessing tools import or convert them."),
    ("Run a tool",
     "Each tool guides you step by step. “New to Snooz?” and “Tool documentation” "
     "are at the bottom of its page."),
    ("Read the result",
     "The window at the end of a run tells what to do when a file stopped. The log of the run "
     "is in “Help > Logs”."),
)
_WIDTH = 560


def open_first_analysis():
    """ Open the guide "Your first analysis" in the browser. """
    QtGui.QDesktopServices.openUrl(QtCore.QUrl(config.FIRST_ANALYSIS_URL))


class WelcomeDialog(QtWidgets.QDialog):
    """ Welcome window: closed with "Read the guide" or "Close". The check box (checked
    by default) keeps it from showing again at startup. """

    def __init__(self, settings_manager, parent=None):
        super().__init__(parent)
        self._settings_manager = settings_manager
        self.setObjectName("welcome")
        self.setWindowTitle("Welcome to Snooz")
        self.setFixedWidth(_WIDTH)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(0)
        layout.addWidget(SnoozLogo(170, on_dark=is_dark_theme()), 0, Qt.AlignmentFlag.AlignLeft)
        layout.addSpacing(18)
        layout.addWidget(text_label("Welcome to Snooz", "h2"))
        layout.addSpacing(6)
        intro = QtWidgets.QLabel("Snooz analyzes sleep recordings (polysomnography, PSG) with "
                                 "tools that guide you step by step.")
        intro.setObjectName("welcome_muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addSpacing(20)

        for number, (title, text) in enumerate(_STEPS, start=1):
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(14)
            badge = QtWidgets.QLabel(str(number))
            badge.setObjectName("welcome_badge")
            badge.setFixedSize(28, 28)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            texts = QtWidgets.QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(text_label(title, "h3"))
            label = QtWidgets.QLabel(text)
            label.setWordWrap(True)
            texts.addWidget(label)
            row.addLayout(texts, 1)
            layout.addLayout(row)
            layout.addSpacing(14)

        guide = QtWidgets.QLabel("“Your first analysis” shows all of this on example data, "
                                 "from the files to the results.")
        guide.setWordWrap(True)
        layout.addSpacing(4)
        layout.addWidget(guide)
        layout.addSpacing(18)

        self.skip_checkbox = QtWidgets.QCheckBox("Do not show this window again at startup")
        self.skip_checkbox.setChecked(True)
        layout.addWidget(self.skip_checkbox)
        layout.addSpacing(16)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(8)
        self.data_button = QtWidgets.QPushButton("Download example data")
        self.data_button.setObjectName("welcome_data_button")
        self.data_button.clicked.connect(self._show_example_data)
        buttons.addWidget(self.data_button)
        buttons.addStretch(1)
        self.close_button = QtWidgets.QPushButton("Close")
        self.close_button.setObjectName("welcome_close_button")
        self.close_button.clicked.connect(self.reject)
        buttons.addWidget(self.close_button)
        self.guide_button = QtWidgets.QPushButton("Read the guide")
        self.guide_button.setObjectName("welcome_guide_button")
        self.guide_button.setProperty("variant", "primary")
        self.guide_button.setDefault(True)
        self.guide_button.clicked.connect(self._read_guide)
        buttons.addWidget(self.guide_button)
        layout.addLayout(buttons)

    def done(self, result):
        """ Closed in any way (a button, Escape, the title bar): the choice of the check box
        is kept. """
        self._settings_manager.set_setting(config.settings.skip_welcome, self.skip_checkbox.isChecked())
        super().done(result)

    def _read_guide(self):
        open_first_analysis()
        self.accept()

    def _show_example_data(self):
        from widgets.DataDialog import DataDialog
        DataDialog(self).exec()


def should_show_welcome(settings_manager):
    """ True when the welcome window is shown at startup (the user did not ask to skip it). """
    value = settings_manager.get_setting(config.settings.skip_welcome, False)
    # QSettings gives back the text "true" or "false" on some systems
    if isinstance(value, str):
        value = value.lower() == "true"
    return not value
