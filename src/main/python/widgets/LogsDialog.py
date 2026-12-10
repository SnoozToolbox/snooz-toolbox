"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2024
See the file LICENCE for full license details.

Log window ("Help > Logs", and "Show the log" in the window at the end of a run):
the log of the last run as a readable text (commons/run_log.py) and its file, in the
Snooz log folder (Documents/Snooz/logs by default). It does not block the other
windows, so it can stay open while the tool is set again, and it is updated after each
file of a run (RUN_LOG_TOPIC) while it is shown.

The text is the one of the log file: the result of the run first, in the success or
danger color, one part per file, and a summary at the end (the total time and one
line per file). A run can have hundreds of files: "Show" keeps the files of a result
(stopped, with warnings, done), and the search box at the right finds words in the log
like the search of any program: every match is marked, Enter goes to the next one and
Shift+Enter to the one before. The number of matches ("3 of 14"), the arrows and the
button that clears the search are inside the box, at its right. "Technical details" adds
the modules of each file with their time, the Python error, and the versions of the
run. "Save the file list..." writes one row per file (.tsv), for a spreadsheet.
"Report this problem" copies the whole log and opens the feedback form, where the user
pastes it.
Its look is in the RUN RESULT section of the style sheet.
"""
import os
import re

from qtpy import QtCore, QtGui, QtWidgets
from qtpy.QtCore import Qt

from commons.fonts import set_text_style, text_label
from commons.run_log import SHOW_ALL, SHOW_CHOICES
from commons.theme_helpers import glyph_pixmap
from Managers.LogManager import RUN_LOG_TOPIC, LogManager, snooz_log_folder
from Managers.StyleManager import theme_tokens
from widgets.RunResultDialog import PathLabel, open_folder

FEEDBACK_URL = "https://form.jotform.com/240234589570258"
# Time a confirmation stays under the buttons ("The log is copied."), in ms
_STATUS_TIME = 6000
# Pause after the last key typed in the search before the matches are marked, in ms
_SEARCH_DELAY = 200
# Width of the search box, in pixels (the number of matches and its buttons inside)
_SEARCH_WIDTH = 300
# Size of the buttons inside the search box, and of their icons, in pixels
_SEARCH_BUTTON = 22
_SEARCH_ICON = 14
# Matches marked at most (the current one always is): a word found in every file of a
# run of thousands of files would slow down the window
_MAX_MARKED = 5000

# States of the lines of the text, for the colors (_LogHighlighter)
_NORMAL, _PYTHON_ERROR, _STOP, _WARNING, _SUMMARY = 0, 1, 2, 3, 4
# Indent of the next lines of a labelled line of a file (run_log._row): 2 + label width
_CONTINUATION_INDENT = 14
# Characters that count twice in the positions of a Qt text (outside the BMP)
_WIDE_CHARACTER = re.compile("[\U00010000-\U0010ffff]")


def open_log_folder():
    """ Show the Snooz log folder in the file explorer (created if it does not exist yet). """
    folder = snooz_log_folder()
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        pass
    open_folder(folder)


def find_matches(text, search):
    """ (start, end) of each place of the text that holds the search, without regard to
    case, in the positions of a Qt text (a character outside the BMP counts twice). """
    if not search.strip():
        return []
    spans = [match.span() for match in re.finditer(re.escape(search), text, re.IGNORECASE)]
    if spans and _WIDE_CHARACTER.search(text):
        def qt_position(index):
            return index + len(_WIDE_CHARACTER.findall(text, 0, index))
        spans = [(qt_position(start), qt_position(end)) for start, end in spans]
    return spans


class _LogHighlighter(QtGui.QSyntaxHighlighter):
    """ Colors of the log: the result of the run in the success or danger color, a stop
    and its reason in the danger color, the warnings in the warning color, the titles of
    the files in bold and the Python error muted. """

    def __init__(self, document):
        super().__init__(document)
        self.set_theme(theme_tokens())

    def set_theme(self, tokens):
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
        self._success = text_format("success", bold=True)
        self._failure = text_format("danger", bold=True)

    def _result_format(self, text):
        if text.startswith("Successful"):
            return self._success
        if text.startswith("Not successful"):
            return self._failure
        return self._bold

    def highlightBlock(self, text):
        stripped = text.lstrip()
        indent = len(text) - len(stripped)
        previous = self.previousBlockState()
        state = _NORMAL
        if self.currentBlock().blockNumber() == 0:
            # The result of the run
            self.setFormat(0, len(text), self._result_format(text))
        elif not stripped:
            # An empty line ends a part of a file; the summary goes on to the end
            state = _SUMMARY if previous == _SUMMARY else _NORMAL
        elif indent == 0:
            if stripped.startswith(("File ", "Run ·")):
                self.setFormat(0, len(text), self._stop_title if "· stopped" in text else self._bold)
            elif stripped in ("Summary", "Run details"):
                self.setFormat(0, len(text), self._bold)
                state = _SUMMARY if stripped == "Summary" else _NORMAL
            elif stripped.startswith("Result"):
                rest = stripped[len("Result"):].lstrip()
                self.setFormat(len(text) - len(rest), len(rest), self._result_format(rest))
            elif stripped.startswith(("Error ", "Warning ")):
                # A message about the run, before the files
                self.setFormat(0, len(text), self._stop if stripped.startswith("Error") else self._warning)
            if previous == _SUMMARY and stripped.startswith(("Result", "Total time")):
                state = _SUMMARY
        elif previous == _SUMMARY:
            # The table of the files at the end
            if stripped.startswith("#"):
                self.setFormat(0, len(text), self._bold)
            elif re.search(r"\bstopped\b", text):
                self.setFormat(0, len(text), self._stop)
            elif re.search(r"\bwarnings?\b", text):
                self.setFormat(0, len(text), self._warning)
            state = _SUMMARY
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
        # The places of the text that hold the search, and the current one
        self._matches = []
        self._match_index = -1
        self.setObjectName("LogsDialog")
        self.setWindowTitle("Log of the last run")
        self.setModal(False)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint
                            | Qt.WindowType.WindowMaximizeButtonHint)
        self.resize(940, 660)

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

        # At the left, the files shown and the details; at the right, the search
        filters = QtWidgets.QHBoxLayout()
        filters.setSpacing(8)
        show_label = QtWidgets.QLabel("Show")
        filters.addWidget(show_label)
        self.show_combobox = QtWidgets.QComboBox()
        self.show_combobox.setObjectName("logs_show")
        self.show_combobox.setAccessibleName("Show")
        for value, text in SHOW_CHOICES:
            self.show_combobox.addItem(text, value)
        self.show_combobox.setToolTip("The files to show, by their result. \"Problems\" are the files "
                                      "stopped and the files with warnings.")
        show_label.setBuddy(self.show_combobox)
        filters.addWidget(self.show_combobox)
        self.count_label = QtWidgets.QLabel("")
        self.count_label.setObjectName("logs_muted")
        set_text_style(self.count_label, "small")
        filters.addWidget(self.count_label)
        filters.addSpacing(10)
        self.technical_checkbox = QtWidgets.QCheckBox("Technical details")
        self.technical_checkbox.setToolTip("Add the modules of each file with their time, the Python "
                                           "error of a stop, and the versions of the run.")
        filters.addWidget(self.technical_checkbox)
        filters.addStretch(1)

        self.search_lineedit = QtWidgets.QLineEdit()
        self.search_lineedit.setObjectName("logs_search")
        self.search_lineedit.setPlaceholderText("Search the log")
        self.search_lineedit.setAccessibleName("Search the log")
        self.search_lineedit.setToolTip("Find words in the log (a file, a module, a message). Enter goes "
                                        "to the next match, Shift+Enter to the one before.")
        self.search_lineedit.setFixedWidth(_SEARCH_WIDTH)
        self._search_action = self.search_lineedit.addAction(
            QtGui.QIcon(), QtWidgets.QLineEdit.ActionPosition.LeadingPosition)
        self.search_lineedit.installEventFilter(self)
        filters.addWidget(self.search_lineedit)
        # Inside the box, at its right: the number of matches, the arrows and the button
        # that clears the search, shown once a search is typed (the text stops before them)
        self._search_tools = QtWidgets.QWidget(self.search_lineedit)
        self._search_tools.setCursor(Qt.CursorShape.ArrowCursor)
        tools_layout = QtWidgets.QHBoxLayout(self._search_tools)
        tools_layout.setContentsMargins(0, 0, 0, 0)
        tools_layout.setSpacing(0)
        self.match_label = QtWidgets.QLabel("")
        self.match_label.setObjectName("logs_muted")
        set_text_style(self.match_label, "small")
        self.match_label.setContentsMargins(4, 0, 4, 0)
        tools_layout.addWidget(self.match_label)
        self.previous_button = self._find_button("Previous match (Shift+Enter)", lambda: self.find_next(True))
        tools_layout.addWidget(self.previous_button)
        self.next_button = self._find_button("Next match (Enter)", lambda: self.find_next(False))
        tools_layout.addWidget(self.next_button)
        self.clear_search_button = self._find_button("Clear the search (Esc)", self._clear_search)
        tools_layout.addWidget(self.clear_search_button)
        self._search_tools.hide()
        layout.addLayout(filters)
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
        self.save_pushbutton.setToolTip("Save the whole log, with the technical details.")
        self.save_pushbutton.clicked.connect(self.on_save)
        buttons.addWidget(self.save_pushbutton)
        self.list_pushbutton = QtWidgets.QPushButton("Save the file list...")
        self.list_pushbutton.setObjectName("list_pushbutton")
        self.list_pushbutton.setToolTip("Save one row per file (.tsv): its result, its time and why it "
                                        "stopped. A spreadsheet sorts and filters it.")
        self.list_pushbutton.clicked.connect(self.on_save_list)
        buttons.addWidget(self.list_pushbutton)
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
        # Enter in the search goes to the next match: it does not press a button
        for button in self.findChildren(QtWidgets.QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)

        self._status_timer = QtCore.QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(lambda: self.status_label.setText(""))
        self._search_timer = QtCore.QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(_SEARCH_DELAY)
        self._search_timer.timeout.connect(self._apply_search)
        self.search_lineedit.textChanged.connect(lambda text: self._search_timer.start())
        self.show_combobox.currentIndexChanged.connect(self.refresh)
        self.technical_checkbox.toggled.connect(self.refresh)
        for keys, slot in ((QtGui.QKeySequence.StandardKey.Find, self._focus_search),
                           (QtGui.QKeySequence.StandardKey.FindNext, lambda: self.find_next(False)),
                           (QtGui.QKeySequence.StandardKey.FindPrevious, lambda: self.find_next(True))):
            shortcut = QtGui.QShortcut(QtGui.QKeySequence(keys), self)
            shortcut.activated.connect(slot)

        if self._pub_sub_manager is not None:
            self._pub_sub_manager.subscribe(self, RUN_LOG_TOPIC)
        self._set_theme()
        self.refresh()

    def _find_button(self, tooltip, slot):
        button = QtWidgets.QToolButton()
        button.setAccessibleName("logs_find_button")
        button.setToolTip(tooltip)
        button.setAutoRaise(True)
        # The focus stays in the search box: Enter goes on to the next match
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setFixedSize(_SEARCH_BUTTON, _SEARCH_BUTTON)
        button.setIconSize(QtCore.QSize(_SEARCH_ICON, _SEARCH_ICON))
        button.clicked.connect(slot)
        return button

    def _place_search_tools(self):
        """ The number of matches and the buttons at the right inside the search box; the
        text typed stops before them. """
        tools = self._search_tools
        if tools.isHidden():
            self.search_lineedit.setTextMargins(0, 0, 0, 0)
            return
        size = tools.sizeHint()
        box = self.search_lineedit.rect()
        # 3 px from the right border of the box
        tools.setGeometry(box.width() - size.width() - 3, (box.height() - size.height()) // 2,
                          size.width(), size.height())
        self.search_lineedit.setTextMargins(0, 0, size.width(), 0)

    def _clear_search(self):
        """ Clear the search at once (no pause as when typing): the marks go away. """
        self.search_lineedit.clear()
        self._apply_search()
        self.search_lineedit.setFocus(Qt.FocusReason.OtherFocusReason)

    def _set_theme(self):
        """ The colors of the theme of the session (the window is kept between runs). """
        tokens = theme_tokens()
        self._highlighter.set_theme(tokens)
        muted = tokens["text_muted"]
        self._search_action.setIcon(QtGui.QIcon(glyph_pixmap("search", muted, 16)))
        self.previous_button.setIcon(QtGui.QIcon(glyph_pixmap("up", muted, _SEARCH_ICON)))
        self.next_button.setIcon(QtGui.QIcon(glyph_pixmap("down", muted, _SEARCH_ICON)))
        self.clear_search_button.setIcon(QtGui.QIcon(glyph_pixmap("close", muted, _SEARCH_ICON)))
        self._match_format = QtGui.QTextCharFormat()
        match_color = QtGui.QColor(tokens["warning"])
        match_color.setAlpha(80)
        self._match_format.setBackground(match_color)
        self._current_format = QtGui.QTextCharFormat()
        self._current_format.setBackground(QtGui.QColor(tokens["selection"]))
        self._current_format.setForeground(QtGui.QColor(tokens["on_selection"]))

    def on_topic_update(self, topic, message, sender):
        # Written again only when it is seen: a long run is not slowed down
        if topic == RUN_LOG_TOPIC and self.isVisible():
            self.refresh(keep_position=True)

    def showEvent(self, event):
        super().showEvent(event)
        self._set_theme()
        self.refresh()

    def eventFilter(self, watched, event):
        if watched is self.search_lineedit and event.type() == QtCore.QEvent.Type.Resize:
            self._place_search_tools()
        if watched is self.search_lineedit and event.type() == QtCore.QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.find_next(bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                return True
            if event.key() == Qt.Key.Key_Escape and self.search_lineedit.text():
                self._clear_search()
                return True
        return super().eventFilter(watched, event)

    def set_show(self, show):
        """ Show the files of a result (run_log.SHOW_...), all of them for None. """
        index = self.show_combobox.findData(show or SHOW_ALL)
        if index >= 0:
            self.show_combobox.setCurrentIndex(index)

    def refresh(self, *args, keep_position=False):
        """ Show the log of the last run, the files of the result chosen in "Show".
        keep_position: the text stays where it is (a run going on adds its next files). """
        run = self._log_manager.run
        has_run = run is not None
        if has_run:
            self.info_label.setText(f"{run.title} {run.version}".strip())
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
        for widget in (self.copy_pushbutton, self.save_pushbutton, self.list_pushbutton, self.clear_pushbutton,
                       self.search_lineedit, self.show_combobox, self.technical_checkbox):
            widget.setEnabled(has_run)

        show = self.show_combobox.currentData() or SHOW_ALL
        if has_run and run.files and show != SHOW_ALL:
            self.count_label.setText(f"{len(run.shown_files(show))} of {len(run.files)} files")
        else:
            self.count_label.setText("")
        scroll_bars = (self.logs_textedit.verticalScrollBar(), self.logs_textedit.horizontalScrollBar())
        positions = [bar.value() for bar in scroll_bars]
        self.logs_textedit.setPlainText(self._log_manager.text(
            technical=self.technical_checkbox.isChecked(), show=show))
        if keep_position:
            for bar, position in zip(scroll_bars, positions):
                bar.setValue(position)
        # The search is found again in the new text, at the same match
        self._find_all(self._match_index, scroll=not keep_position)

    # ----- Search -----

    def _focus_search(self):
        self.search_lineedit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_lineedit.selectAll()

    def _apply_search(self):
        """ The search was changed: its matches are marked, the first one is shown. """
        self._search_timer.stop()
        self._find_all(0, scroll=True)

    def _find_all(self, index, scroll):
        """ Mark the matches of the search in the text, the one at index as the current. """
        text = self.logs_textedit.document().toPlainText()
        self._matches = find_matches(text, self.search_lineedit.text())
        self._match_index = min(max(index, 0), len(self._matches) - 1) if self._matches else -1
        self._show_matches(scroll)

    def find_next(self, backward=False):
        """ Go to the next match of the search (the one before if backward), back to the
        first one after the last. """
        if self._search_timer.isActive():
            # Enter right after typing: the matches of the new search first
            self._apply_search()
            return
        if not self._matches:
            return
        step = -1 if backward else 1
        self._match_index = (self._match_index + step) % len(self._matches)
        self._show_matches(scroll=True)

    def _match_cursor(self, start, end):
        cursor = QtGui.QTextCursor(self.logs_textedit.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QtGui.QTextCursor.MoveMode.KeepAnchor)
        return cursor

    def _show_matches(self, scroll):
        selections = []
        for position, (start, end) in enumerate(self._matches[:_MAX_MARKED]):
            if position != self._match_index:
                selection = QtWidgets.QTextEdit.ExtraSelection()
                selection.cursor = self._match_cursor(start, end)
                selection.format = self._match_format
                selections.append(selection)
        if self._match_index >= 0:
            start, end = self._matches[self._match_index]
            selection = QtWidgets.QTextEdit.ExtraSelection()
            selection.cursor = self._match_cursor(start, end)
            selection.format = self._current_format
            selections.append(selection)
            if scroll:
                # The whole match visible, its line in the middle of the text
                cursor = QtGui.QTextCursor(self.logs_textedit.document())
                cursor.setPosition(end)
                self.logs_textedit.setTextCursor(cursor)
                self.logs_textedit.centerCursor()
                cursor.setPosition(start)
                self.logs_textedit.setTextCursor(cursor)
                self.logs_textedit.ensureCursorVisible()
        self.logs_textedit.setExtraSelections(selections)

        searched = bool(self.search_lineedit.text().strip())
        if self._matches:
            self.match_label.setText(f"{self._match_index + 1} of {len(self._matches)}")
        else:
            self.match_label.setText("No match" if searched else "")
        for button in (self.previous_button, self.next_button):
            button.setEnabled(len(self._matches) > 0)
        self._search_tools.setVisible(bool(self.search_lineedit.text()))
        self._place_search_tools()

    # ----- Buttons -----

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

    def _save_folder(self, run):
        return os.path.dirname(run.log_path) if run.log_path else snooz_log_folder()

    def on_save(self):
        run = self._log_manager.run
        if run is None:
            return
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save the log", os.path.join(self._save_folder(run), run.default_file_name()),
            "Text files (*.txt)")
        if not filename:
            return
        try:
            self._log_manager.write(filename)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self, "Log not saved", f"The log could not be saved in {filename}.\n\n{exc}")
            return
        self._show_status(f"The log is saved in {filename}.")

    def on_save_list(self):
        run = self._log_manager.run
        if run is None:
            return
        name = run.default_file_name().replace("_log.txt", "_files.tsv")
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save the file list", os.path.join(self._save_folder(run), name), "TSV files (*.tsv)")
        if not filename:
            return
        try:
            # UTF-16: Excel opens the list in columns, with the accents of the names (see TableDialog)
            with open(filename, "w", encoding="utf-16", newline="") as list_file:
                list_file.write(run.files_tsv())
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self, "File list not saved",
                                          f"The file list could not be saved in {filename}.\n\n{exc}")
            return
        self._show_status(f"The file list is saved in {filename}.")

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
