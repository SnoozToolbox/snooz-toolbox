"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2026
See the file LICENCE for full license details.

Window shown at the end of a run (ProcessManager): the result in plain words, why
each file stopped and what to do, and the log file of the run (Snooz log folder).
It replaces the messages "The process completed successfully. See the logs for more
details." and "An exception interrupted the process. See the logs for more
details.", which did not say where the logs are.

"Show the log" closes the window and opens the log window ("Help > Logs"): this
window blocks the others while it is open.
Its look is in the RUN RESULT section of the style sheet.
"""
import html
import os

from qtpy import QtCore, QtGui, QtWidgets
from qtpy.QtCore import Qt

import config
from commons.error_hints import HINT_LINKS, short
from commons.fonts import set_text_style, text_label
from commons.run_log import LEVEL_WARNING, RUN_DONE, RUN_PROBLEMS, duration_text
from Managers.StyleManager import theme_tokens

# Result of exec() when the user asks to see the log
SHOW_LOG = 2
_MIN_WIDTH = 560
_MAX_WIDTH = 820
# The stopped files are shown as cards, one per reason, up to this number of reasons;
# more are shown in a table, in a wider window
_MAX_CARDS = 3
_TABLE_WIDTH = 760
_TABLE_MAX_HEIGHT = 240
# Names of files written in a card, the others are counted
_MAX_NAMES = 4


def _plural(count, word):
    return f"{count} {word}{'s' if count != 1 else ''}"


def _hint_label(label, hint):
    """ Show what to do in a label: for a hint about the annotation files, a link to the page of the
    documentation follows it (HINT_LINKS). """
    link = HINT_LINKS.get(hint)
    if link is None:
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setText(hint)
        return
    text, page = link
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setOpenExternalLinks(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    label.setText(f'{html.escape(hint, quote=False)} See <a href="{config.DOCUMENTATION_URL}{page}">{text}</a> '
                  "in the documentation.")


def _breakable(text):
    """ A text whose paths can be wrapped after their separators (a label wraps only
    at spaces otherwise, and a long path would widen the window). """
    return text.replace("/", "/​").replace("\\", "\\​")


def open_folder(folder):
    """ Show a folder in the file explorer of the system. """
    QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))


def main_window():
    """ The main window of Snooz, the parent of the windows shown at the end of a run. """
    active = QtWidgets.QApplication.activeWindow()
    if isinstance(active, QtWidgets.QMainWindow):
        return active
    for widget in QtWidgets.QApplication.topLevelWidgets():
        if isinstance(widget, QtWidgets.QMainWindow):
            return widget
    return active


class _ResultIcon(QtWidgets.QWidget):
    """ A circle in the color of the result: a check, an exclamation mark or a cross. """

    def __init__(self, kind, parent=None):
        super().__init__(parent)
        self._kind = kind
        self.setFixedSize(40, 40)

    def paintEvent(self, event):
        tokens = theme_tokens()
        colors = {"done": tokens["success"], "problems": tokens["warning"], "stopped": tokens["danger"]}
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(colors[self._kind]))
        painter.drawEllipse(QtCore.QRectF(1, 1, self.width() - 2, self.height() - 2))
        size = float(self.width())
        pen = QtGui.QPen(QtGui.QColor(tokens["surface"]), size * 0.085, Qt.PenStyle.SolidLine,
                         Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        point = lambda x, y: QtCore.QPointF(size * x, size * y)
        if self._kind == "done":
            painter.drawPolyline([point(0.29, 0.52), point(0.44, 0.66), point(0.71, 0.37)])
        elif self._kind == "stopped":
            painter.drawLine(point(0.35, 0.35), point(0.65, 0.65))
            painter.drawLine(point(0.65, 0.35), point(0.35, 0.65))
        else:
            painter.drawLine(point(0.5, 0.27), point(0.5, 0.56))
            painter.drawPoint(point(0.5, 0.72))


class PathLabel(QtWidgets.QLabel):
    """ A path on one line, cut in the middle when it is too long. The whole path is
    its tooltip and is copied by a selection of the text. """

    def __init__(self, path="", parent=None):
        super().__init__(parent)
        self._path = ""
        self.setMinimumWidth(1)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.set_path(path)

    def set_path(self, path):
        self._path = path or ""
        self.setToolTip(self._path)
        self._elide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(self._path, Qt.TextElideMode.ElideMiddle, self.width()))


class RunResultDialog(QtWidgets.QDialog):
    """ The result of a run, from its log (commons/run_log.RunLog).

    exec() returns SHOW_LOG when the user asks to see the log.
    """

    def __init__(self, run, parent=None):
        super().__init__(parent if parent is not None else main_window())
        self._run = run
        self.setObjectName("run_result")
        self.setWindowTitle(run.title)
        self.setMinimumWidth(_MIN_WIDTH)
        self.setMaximumWidth(_MAX_WIDTH)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(0)

        kind, title, summary = self._texts()
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(_ResultIcon(kind), 0, Qt.AlignmentFlag.AlignTop)
        texts = QtWidgets.QVBoxLayout()
        texts.setSpacing(6)
        self.title_label = text_label(title, "h2")
        self.title_label.setWordWrap(True)
        texts.addWidget(self.title_label)
        self.summary_label = QtWidgets.QLabel(summary)
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        texts.addWidget(self.summary_label)
        head.addLayout(texts, 1)
        layout.addLayout(head)

        # The files that stopped for the same reason, in the same module, share a card
        groups = {}
        for record in run.stopped_files:
            if record.failure is None:
                continue
            module = record.stopped_module
            key = (module.label if module is not None else "", record.failure.why, record.failure.hint)
            groups.setdefault(key, []).append(record)
        if 0 < len(groups) <= _MAX_CARDS:
            for records in groups.values():
                layout.addSpacing(14)
                layout.addWidget(self._failure_card(records))
        elif groups:
            # Many reasons: a table of the files, what to do for the selected one under it
            self.setMinimumWidth(_TABLE_WIDTH)
            records = [record for record in run.stopped_files if record.failure is not None]
            table = self._failure_table(records)
            layout.addSpacing(18)
            layout.addWidget(table)
            hint_row = QtWidgets.QHBoxLayout()
            hint_row.setSpacing(16)
            hint_field = QtWidgets.QLabel("What to do")
            hint_field.setObjectName("run_result_field")
            hint_row.addWidget(hint_field, 0, Qt.AlignmentFlag.AlignTop)
            self.hint_label = QtWidgets.QLabel()
            self.hint_label.setWordWrap(True)
            self.hint_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            hint_row.addWidget(self.hint_label, 1)
            layout.addSpacing(10)
            layout.addLayout(hint_row)

            def show_hint(row):
                # What to do for the file selected in the table
                hint = records[row].failure.hint if 0 <= row < len(records) else None
                _hint_label(self.hint_label, hint or "Read the log of this file.")

            table.currentCellChanged.connect(lambda row, *args: show_hint(row))
            table.selectRow(0)
            show_hint(0)

        layout.addSpacing(20)
        layout.addLayout(self._location())
        layout.addSpacing(22)
        layout.addLayout(self._buttons())

    def showEvent(self, event):
        super().showEvent(event)
        # The height of the window comes from the size hints, which give a label that wraps its text
        # too few lines (two cards with long hints): the last line of a card was cut. The window takes
        # the height its labels need at its width.
        layout = self.layout()
        if layout is not None and layout.hasHeightForWidth():
            needed = layout.totalHeightForWidth(self.width())
            screen = self.screen()
            if screen is not None:
                needed = min(needed, screen.availableGeometry().height())
            if needed > self.height():
                self.resize(self.width(), needed)

    # ----- Texts -----

    def _texts(self):
        """ (kind of icon, title, summary) of the result. """
        run = self._run
        tool = f"“{run.title}”"
        done, total = len(run.done_files), run.total_files
        if run.result == RUN_DONE:
            kind, title = "done", "The run is finished"
            if run.has_files:
                summary = f"{_plural(done, 'file')} done in {duration_text(run.duration)}."
            else:
                summary = f"{tool} is done, in {duration_text(run.duration)}."
        elif run.result == RUN_PROBLEMS:
            kind, title = "problems", "The run finished with problems"
            stopped = len(run.stopped_files)
            summary = (f"{done} of {_plural(total, 'file')} done. "
                       f"{'This file was' if stopped == 1 else 'These files were'} not processed.")
        else:
            kind, title = "stopped", "The run stopped"
            records = run.stopped_files
            name = records[-1].name if records else None
            summary = f"{tool} stopped on {name}." if name else f"{tool} stopped."
            if run.has_files and done:
                summary += f" {done} of {_plural(total, 'file')} {'was' if done == 1 else 'were'} done before."
        warnings = run.count(LEVEL_WARNING)
        if warnings:
            summary += f" The log has {_plural(warnings, 'warning')}."
        return kind, title, summary

    # ----- Stopped files -----

    def _failure_card(self, records):
        """ Why the files stopped, the same reason in the same module, and what to do. """
        card = QtWidgets.QFrame()
        card.setObjectName("run_result_card")
        grid = QtWidgets.QGridLayout(card)
        grid.setContentsMargins(16, 12, 16, 14)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        failure = records[0].failure
        module = records[0].stopped_module
        names = [record.name for record in records if record.name]
        rows = []
        if names:
            shown = ", ".join(names[:_MAX_NAMES])
            if len(names) > _MAX_NAMES:
                shown += f" and {len(names) - _MAX_NAMES} more"
            paths = "\n".join(record.path for record in records if record.path)
            rows.append(("File" if len(names) == 1 else "Files", shown, paths))
        if module is not None:
            rows.append(("Module", module.label, None))
        rows.append(("Why", _breakable(short(failure.why)), failure.why))
        if failure.hint:
            rows.append(("What to do", failure.hint, None))
        for row, (field, value, tooltip) in enumerate(rows):
            field_label = QtWidgets.QLabel(field)
            field_label.setObjectName("run_result_field")
            grid.addWidget(field_label, row, 0, Qt.AlignmentFlag.AlignTop)
            value_label = QtWidgets.QLabel(value)
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            if field == "What to do":
                _hint_label(value_label, value)
            if tooltip and tooltip != value:
                value_label.setToolTip(tooltip)
            grid.addWidget(value_label, row, 1)
        grid.setColumnStretch(1, 1)
        return card

    def _failure_table(self, records):
        """ The stopped files, when they stopped for many reasons. What to do for the
        selected file is shown under the table. """
        table = QtWidgets.QTableWidget(len(records), 3)
        table.setObjectName("run_result_table")
        table.setHorizontalHeaderLabels(["File", "Module", "Why"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        table.setWordWrap(True)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for row, record in enumerate(records):
            module = record.stopped_module
            values = [(record.name or f"File {record.index}", record.path),
                      (module.label if module is not None else "", None),
                      (_breakable(short(record.failure.why)), record.failure.why)]
            for column, (value, tooltip) in enumerate(values):
                item = QtWidgets.QTableWidgetItem(value)
                item.setToolTip(tooltip or value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
                table.setItem(row, column, item)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        table.resizeRowsToContents()
        table.setMaximumHeight(_TABLE_MAX_HEIGHT)
        QtCore.QTimer.singleShot(0, table.resizeRowsToContents)
        return table

    # ----- Where the log is -----

    def _location(self):
        run = self._run
        layout = QtWidgets.QVBoxLayout()
        layout.setSpacing(4)
        if run.log_path:
            label = QtWidgets.QLabel("The log of the run is saved in the Snooz log folder.")
            label.setObjectName("run_result_muted")
            layout.addWidget(label)
            self.path_label = PathLabel(run.log_path)
            set_text_style(self.path_label, "small")
            layout.addWidget(self.path_label)
        else:
            label = QtWidgets.QLabel(
                f"The log could not be saved in a file ({run.save_error}). It stays in "
                "“Help > Logs” until the next run.")
            label.setObjectName("run_result_muted")
            label.setWordWrap(True)
            layout.addWidget(label)
        return layout

    def _buttons(self):
        run = self._run
        layout = QtWidgets.QHBoxLayout()
        layout.setSpacing(8)
        log_button = QtWidgets.QPushButton("Show the log")
        log_button.setObjectName("run_result_log_button")
        log_button.clicked.connect(lambda checked=False: self.done(SHOW_LOG))
        layout.addWidget(log_button)
        if run.log_path:
            folder_button = QtWidgets.QPushButton("Open the log folder")
            folder_button.setObjectName("run_result_folder_button")
            folder = os.path.dirname(run.log_path)
            folder_button.clicked.connect(lambda checked=False, folder=folder: open_folder(folder))
            layout.addWidget(folder_button)
        layout.addStretch(1)
        ok_button = QtWidgets.QPushButton("OK")
        ok_button.setObjectName("run_result_ok_button")
        ok_button.setProperty("variant", "primary")
        ok_button.setDefault(True)
        ok_button.setAutoDefault(True)
        ok_button.clicked.connect(self.accept)
        layout.addWidget(ok_button)
        self.ok_button = ok_button
        return layout
