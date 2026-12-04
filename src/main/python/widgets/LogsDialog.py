"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2024
See the file LICENCE for full license details.

Log window ("Help > Logs", and "Show the log" in the window at the end of a run):
the log of the last run as a readable text (commons/run_log.py) and its file, in the
Snooz log folder (Documents/Snooz/logs). It does not block the other windows, so it can stay open while the
tool is set again, and it is updated after each file of a run (RUN_LOG_TOPIC).

The text is the one of the log file. "Technical details" adds the modules of each
file with their time and the Python error; "Problems only" keeps the files with a
warning, an error or a stop. "Report this problem" copies the whole log and opens
the feedback form, where the user pastes it.
Its look is in the RUN RESULT section of the style sheet.
"""
import os

from qtpy import QtCore, QtGui, QtWidgets
from qtpy.QtCore import Qt

from commons.fonts import set_text_style, text_label
from Managers.LogManager import RUN_LOG_TOPIC, LogManager, snooz_log_folder
from Managers.StyleManager import theme_tokens
from widgets.RunResultDialog import PathLabel, open_folder

FEEDBACK_URL = "https://form.jotform.com/240234589570258"


def open_log_folder():
    """ Show the Snooz log folder in the file explorer (created if it does not exist yet). """
    folder = snooz_log_folder()
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        pass
    open_folder(folder)
# Time a confirmation stays under the buttons ("The log is copied."), in ms
_STATUS_TIME = 6000

# States of the lines of the text, for the colors (_LogHighlighter)
_NORMAL, _PYTHON_ERROR, _STOP, _WARNING = 0, 1, 2, 3
# Indent of the next lines of a labelled line of a file (run_log._row): 2 + label width
_CONTINUATION_INDENT = 14


class _LogHighlighter(QtGui.QSyntaxHighlighter):
    """ Colors of the log: a stop and its reason in the danger color, the warnings
    in the warning color, the titles of the files in bold, the Python error muted. """

    def __init__(self, document):
        super().__init__(document)
        tokens = theme_tokens()

        def text_format(color=None, bold=False):
            fmt = QtGui.QTextCharFormat()
            if color:
                fmt.setForeground(QtGui.QColor(tokens[color]))
            if bold:
                fmt.setFontWeight(QtGui.QFont.Weight.Bold)
            return fmt

        self._bold = text_format(bold=True)
        self._stop = text_format("danger")
        self._stop_title = text_format("danger", bold=True)
        self._warning = text_format("warning")
        self._muted = text_format("text_muted")

    def highlightBlock(self, text):
        stripped = text.lstrip()
        indent = len(text) - len(stripped)
        previous = self.previousBlockState()
        state = _NORMAL
        if not stripped:
            state = _NORMAL
        elif indent == 0:
            if stripped.startswith(("File ", "Run ·", "Snooz run log")):
                self.setFormat(0, len(text), self._stop_title if "· stopped" in text else self._bold)
            elif stripped.startswith("Result") and "Stopped" in stripped:
                self.setFormat(0, len(text), self._stop)
        elif previous == _PYTHON_ERROR and indent >= 4:
            self.setFormat(0, len(text), self._muted)
            state = _PYTHON_ERROR
        elif stripped.startswith("Python error"):
            self.setFormat(0, len(text), self._muted)
            state = _PYTHON_ERROR
        elif stripped.startswith(("Stopped in", "Why", "Error ")):
            self.setFormat(0, len(text), self._stop)
            state = _STOP
        elif stripped.startswith("Warning "):
            self.setFormat(0, len(text), self._warning)
            state = _WARNING
        elif stripped.startswith("What to do"):
            self.setFormat(indent, len("What to do"), self._bold)
        elif indent == _CONTINUATION_INDENT and previous in (_STOP, _WARNING):
            # Next line of a reason or of a warning
            self.setFormat(0, len(text), self._stop if previous == _STOP else self._warning)
            state = previous
        self.setCurrentBlockState(state)


class LogsDialog(QtWidgets.QDialog):
    """ The log of the last run, kept by the LogManager. """

    def __init__(self, log_manager:LogManager, pub_sub_manager=None, *args, **kwargs):
        super(LogsDialog, self).__init__(*args, **kwargs)
        self._log_manager = log_manager
        self._pub_sub_manager = pub_sub_manager
        self.setObjectName("LogsDialog")
        self.setWindowTitle("Log of the last run")
        self.setModal(False)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint
                            | Qt.WindowType.WindowMaximizeButtonHint)
        self.resize(860, 620)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(0)
        layout.addWidget(text_label("Log of the last run", "h2"))
        layout.addSpacing(6)
        self.info_label = QtWidgets.QLabel()
        self.info_label.setObjectName("logs_muted")
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)
        layout.addSpacing(8)

        path_row = QtWidgets.QHBoxLayout()
        path_row.setSpacing(8)
        self.path_title = QtWidgets.QLabel("Saved in")
        self.path_title.setObjectName("logs_muted")
        path_row.addWidget(self.path_title)
        self.path_label = PathLabel()
        set_text_style(self.path_label, "small")
        path_row.addWidget(self.path_label, 1)
        self.folder_button = QtWidgets.QPushButton("Open the log folder")
        self.folder_button.setObjectName("logs_folder_button")
        self.folder_button.clicked.connect(self.on_open_folder)
        path_row.addWidget(self.folder_button)
        layout.addLayout(path_row)
        layout.addSpacing(12)

        options = QtWidgets.QHBoxLayout()
        options.setSpacing(20)
        self.problems_checkbox = QtWidgets.QCheckBox("Problems only")
        self.problems_checkbox.setToolTip("Show only the files with a warning, an error or a stop.")
        self.problems_checkbox.toggled.connect(self.refresh)
        options.addWidget(self.problems_checkbox)
        self.technical_checkbox = QtWidgets.QCheckBox("Technical details")
        self.technical_checkbox.setToolTip(
            "Add the modules of each file with their time, and the Python error of a stop.")
        self.technical_checkbox.toggled.connect(self.refresh)
        options.addWidget(self.technical_checkbox)
        options.addStretch(1)
        layout.addLayout(options)
        layout.addSpacing(8)

        self.logs_textedit = QtWidgets.QPlainTextEdit()
        self.logs_textedit.setObjectName("logs_text")
        self.logs_textedit.setReadOnly(True)
        self.logs_textedit.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        set_text_style(self.logs_textedit, "mono")
        self._highlighter = _LogHighlighter(self.logs_textedit.document())
        layout.addWidget(self.logs_textedit, 1)
        layout.addSpacing(6)
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("logs_muted")
        set_text_style(self.status_label, "small")
        layout.addWidget(self.status_label)
        layout.addSpacing(8)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(8)
        self.copy_pushbutton = QtWidgets.QPushButton("Copy")
        self.copy_pushbutton.setObjectName("copy_pushbutton")
        self.copy_pushbutton.setToolTip("Copy the whole log, with the technical details.")
        self.copy_pushbutton.clicked.connect(self.on_copy)
        buttons.addWidget(self.copy_pushbutton)
        self.save_pushbutton = QtWidgets.QPushButton("Save as...")
        self.save_pushbutton.setObjectName("save_pushbutton")
        self.save_pushbutton.clicked.connect(self.on_save)
        buttons.addWidget(self.save_pushbutton)
        self.report_pushbutton = QtWidgets.QPushButton("Report this problem")
        self.report_pushbutton.setObjectName("report_pushbutton")
        self.report_pushbutton.setToolTip("Copy the log and open the feedback form, to paste it there.")
        self.report_pushbutton.clicked.connect(self.on_report)
        buttons.addWidget(self.report_pushbutton)
        buttons.addStretch(1)
        self.clear_pushbutton = QtWidgets.QPushButton("Clear")
        self.clear_pushbutton.setObjectName("clear_pushbutton")
        self.clear_pushbutton.setToolTip("Clear the log of the last run from this window (its file is kept).")
        self.clear_pushbutton.clicked.connect(self.on_clear)
        buttons.addWidget(self.clear_pushbutton)
        self.close_pushbutton = QtWidgets.QPushButton("Close")
        self.close_pushbutton.setObjectName("close_pushbutton")
        self.close_pushbutton.clicked.connect(self.close)
        buttons.addWidget(self.close_pushbutton)
        layout.addLayout(buttons)

        self._status_timer = QtCore.QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(lambda: self.status_label.setText(""))

        if self._pub_sub_manager is not None:
            self._pub_sub_manager.subscribe(self, RUN_LOG_TOPIC)
        self.refresh()

    def on_topic_update(self, topic, message, sender):
        if topic == RUN_LOG_TOPIC:
            self.refresh()

    def refresh(self, *args):
        """ Show the log of the last run. """
        run = self._log_manager.run
        has_run = run is not None
        if has_run:
            self.info_label.setText(f"{run.title}  ·  started at {run.started:%H:%M} on "
                                    f"{run.started:%Y-%m-%d}  ·  {run.result_text()}")
        else:
            self.info_label.setText("No run yet. The log of a run is shown here, and saved in the "
                                    "Snooz log folder.")
        if has_run and run.log_path:
            self.path_title.setText("Saved in")
            self.path_label.set_path(run.log_path)
        elif has_run and run.save_error:
            self.path_title.setText("Not saved in a file")
            self.path_label.set_path(run.save_error)
        else:
            self.path_title.setText("Saved in")
            self.path_label.set_path("")
        self.path_title.setVisible(has_run)
        self.path_label.setVisible(has_run)
        for button in (self.copy_pushbutton, self.save_pushbutton, self.clear_pushbutton,
                       self.problems_checkbox, self.technical_checkbox):
            button.setEnabled(has_run)
        self.logs_textedit.setPlainText(self._log_manager.text(
            technical=self.technical_checkbox.isChecked(),
            problems_only=self.problems_checkbox.isChecked()))

    def on_open_folder(self):
        # The folder of the log of the last run: the default one when the folder of the
        # settings could not be written
        run = self._log_manager.run
        if run is not None and run.log_path and os.path.isdir(os.path.dirname(run.log_path)):
            open_folder(os.path.dirname(run.log_path))
        else:
            open_log_folder()

    def on_copy(self):
        QtWidgets.QApplication.clipboard().setText(self._log_manager.text())
        self._show_status("The log is copied, with the technical details.")

    def on_save(self):
        run = self._log_manager.run
        if run is None:
            return
        folder = os.path.dirname(run.log_path) if run.log_path else snooz_log_folder()
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save the log", os.path.join(folder, run.default_file_name()), "Text files (*.txt)")
        if not filename:
            return
        try:
            self._log_manager.write(filename)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self, "Log not saved", f"The log could not be saved in {filename}.\n\n{exc}")
            return
        self._show_status(f"The log is saved in {filename}.")

    def on_report(self):
        run = self._log_manager.run
        url = QtCore.QUrl(FEEDBACK_URL)
        if run is not None:
            QtWidgets.QApplication.clipboard().setText(self._log_manager.text())
            query = QtCore.QUrlQuery()
            query.addQueryItem("toolname", f"{run.title} v{run.version}".strip())
            url.setQuery(query)
            self._show_status("The log is copied. Paste it into the form (Ctrl+V, or Cmd+V on macOS).")
        QtGui.QDesktopServices.openUrl(url)

    def on_clear(self):
        self._log_manager.clear_run()
        self.refresh()

    def _show_status(self, text):
        self.status_label.setText(text)
        self._status_timer.start(_STATUS_TIME)
