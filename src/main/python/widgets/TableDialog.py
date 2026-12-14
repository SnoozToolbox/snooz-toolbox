"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2023
See the file LICENCE for full license details.
"""

"""
    TableDialog
    Class to display error message as pandas DataFrame.
    Usage :
        import pandas as pd
        from widgets.TableDialog import TableDialog
        error_msg_pd = pd.DataFrame(data=error_msg_lst,columns=['file', 'group', 'name'])
        table_dialog_msg = TableDialog(df=error_msg_pd, title="Warning Message",message="Those events were not found", showDownloadButton=True)
        table_dialog_msg.exec_()

    Pass showConfirmationButtons=True to return QDialog.Accepted for OK and
    QDialog.Rejected for Cancel, Escape, or closing the window.

    A cell can hold links, written <a href="https://...">text</a> in a text in HTML (the rest of
    the text escaped): the link is shown with its text and opens in the browser when clicked.
    "Download as TSV" writes the text of the link followed by its address.
"""
import html
import os
import re

from pandas.core.frame import DataFrame

from qtpy.QtCore import QCoreApplication, QEvent, QPointF, Qt, QTimer, QUrl
from qtpy.QtGui import QAbstractTextDocumentLayout, QDesktopServices, QPalette, QTextDocument
from qtpy.QtWidgets import QTableWidgetItem, QDialog, QPushButton, QFileDialog, QLabel
from qtpy.QtWidgets import QAbstractItemView, QApplication, QStyledItemDelegate, QStyleOptionViewItem
from qtpy.QtWidgets import QFormLayout, QGroupBox, QHeaderView, QStyle

from ui.Ui_TableDialog import Ui_TableDialog

# The data of a cell that holds links: its text in HTML (the item shows its plain text). Qt.UserRole, or its
# value (256) when Qt is a stub: the headless runs import this module (widgets/__init__.py) without Qt.
_LINK_ROLE = getattr(Qt, 'UserRole', 0x0100) + 10
_LINK = re.compile(r'<a\s+href="([^"]*)"\s*>(.*?)</a>', re.IGNORECASE | re.DOTALL)


def _has_link(value):
    return isinstance(value, str) and "<a href=" in value


def _plain_text(text_html):
    """ The text of a cell with links as the user reads it: the text of each link, without its address. """
    document = QTextDocument()
    document.setHtml(text_html)
    return document.toPlainText()


def _text_with_addresses(text_html):
    """ The text of a cell with links for a file: the text of each link followed by its address. """
    text = _LINK.sub(lambda match: f"{match.group(2)} ({match.group(1)})", text_html)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


class _LinkDelegate(QStyledItemDelegate):
    """ Draws the cells that hold links as rich text, and opens a link when it is clicked. The
    other cells are drawn as usual. """

    def _document(self, option, text_html):
        """ The text of the cell laid out in its rectangle, and where it starts. """
        style = option.widget.style() if option.widget is not None else QApplication.style()
        text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, option.widget)
        document = QTextDocument()
        document.setDefaultFont(option.font)
        document.setDocumentMargin(0)
        document.setHtml(text_html)
        document.setTextWidth(max(1, text_rect.width()))
        top = text_rect.top() + max(0.0, (text_rect.height() - document.size().height()) / 2)
        return document, QPointF(text_rect.left(), top), text_rect

    def paint(self, painter, option, index):
        text_html = index.data(_LINK_ROLE)
        if not text_html:
            super().paint(painter, option, index)
            return
        item_option = QStyleOptionViewItem(option)
        self.initStyleOption(item_option, index)
        item_option.text = ""
        style = item_option.widget.style() if item_option.widget is not None else QApplication.style()
        # The background and the selection, as for the other cells
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, item_option, painter, item_option.widget)
        document, origin, text_rect = self._document(item_option, text_html)
        context = QAbstractTextDocumentLayout.PaintContext()
        selected = bool(item_option.state & QStyle.StateFlag.State_Selected)
        context.palette.setColor(QPalette.ColorRole.Text, item_option.palette.color(
            QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text))
        painter.save()
        painter.setClipRect(text_rect)
        painter.translate(origin)
        document.documentLayout().draw(painter, context)
        painter.restore()

    def anchor_at(self, option, index, position):
        """ The address of the link under a position of the view, or "" """
        text_html = index.data(_LINK_ROLE)
        if not text_html:
            return ""
        item_option = QStyleOptionViewItem(option)
        self.initStyleOption(item_option, index)
        document, origin, _ = self._document(item_option, text_html)
        return document.documentLayout().anchorAt(QPointF(position) - origin)

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            address = self.anchor_at(option, index, event.position() if hasattr(event, "position") else event.pos())
            if address:
                QDesktopServices.openUrl(QUrl(address))
                return True
        return super().editorEvent(event, model, option, index)


class TableDialog(QDialog, Ui_TableDialog):
    """
    Create a custom dialog class based on QDialog and Ui_TableDialog.
    """

    # The cells can hold links (<a href="...">text</a>): a package checks it before giving one
    shows_links = True

    # Define the constructor of the class.
    def __init__(self, df:DataFrame, title:str, message:str, showDownloadButton:bool = False, *args, showConfirmationButtons:bool = False, **kwargs):
        # Call the constructor of the parent class (QDialog) with any arguments 
        # passed to this constructor.
        super(TableDialog, self).__init__(*args, **kwargs)

        # Store the pandas DataFrame in a class attribute for later use.
        self._df = df

        # Call the setupUi method to initialize the user interface.
        self.setupUi(self)

        if showConfirmationButtons:
            self.ok_pushbutton.clicked.disconnect(self.close)
            self.ok_pushbutton.clicked.connect(self.accept)
            self.ok_pushbutton.setText("OK")
            self.ok_pushbutton.setDefault(True)
            self.cancel_pushbutton = QPushButton("Cancel", self)
            self.cancel_pushbutton.clicked.connect(self.reject)
            self.horizontalLayout.addWidget(self.cancel_pushbutton)

        # Set the title and message labels to the values provided in the
        # constructor.
        self.title_label.setText(title)
        self.message_label.setText(message)

        self._expanded_rows = set()
        self._natural_row_heights = {}
        self._details_labels = {}

        self._populate_table(df)

        # Keep the report read-only: users can inspect/export values but not modify them.
        self.tablewidget.setEditTriggers(QAbstractItemView.NoEditTriggers)
                
        # Add a download button if necessary
        if showDownloadButton:
            self.tsv_pushbutton = QPushButton()
            self.tsv_pushbutton.setObjectName(u"tsv_pushbutton")
            self.tsv_pushbutton.setText(QCoreApplication.translate("TableDialog", u"Download as TSV", None))
            self.tsv_pushbutton.clicked.connect(self.download_tsv)

            self.horizontalLayout.insertWidget(0, self.tsv_pushbutton)
            self.horizontalLayout.insertStretch(1,1)

    def _populate_table(self, df):
        """Populate the table while preserving the original column layout and enabling a generic details view."""
        self.resize(900, 560)
        self.tablewidget.setRowCount(len(df))
        self.tablewidget.setColumnCount(len(df.columns))
        self.tablewidget.setHorizontalHeaderLabels(df.columns)
        self.tablewidget.setWordWrap(True)
        self.tablewidget.setSelectionBehavior(QAbstractItemView.SelectRows)

        has_links = False
        for row in range(len(df)):
            for col in range(len(df.columns)):
                value = df.iloc[row, col]
                if _has_link(value):
                    # The item holds the plain text (sizes, tooltip), the delegate draws the links
                    has_links = True
                    item = QTableWidgetItem(_plain_text(value))
                    item.setData(_LINK_ROLE, value)
                    item.setToolTip(_text_with_addresses(value))
                else:
                    item = QTableWidgetItem(str(value))
                    item.setToolTip(str(value))
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                self.tablewidget.setItem(row, col, item)
        if has_links:
            self._link_delegate = _LinkDelegate(self.tablewidget)
            self.tablewidget.setItemDelegate(self._link_delegate)
            # The hand cursor over a link
            self.tablewidget.viewport().setMouseTracking(True)
            self.tablewidget.viewport().installEventFilter(self)

        self._build_details_panel(df.columns)
        self.tablewidget.currentCellChanged.connect(self._show_row_details)
        self.tablewidget.cellDoubleClicked.connect(self._toggle_row_expansion)
        QTimer.singleShot(0, self._resize_columns_to_content)
        QTimer.singleShot(0, self._resize_row_heights)

    def _resize_columns_to_content(self):
        """Give more room to the columns with longer content, without horizontal scrolling."""
        if self.tablewidget.columnCount() == 0:
            return

        self.tablewidget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        header = self.tablewidget.horizontalHeader()
        font_metrics = self.tablewidget.fontMetrics()
        available_width = max(500, self.width() - 80)

        estimated_widths = []
        weights = []
        for col in range(self.tablewidget.columnCount()):
            max_chars = 12
            for row in range(self.tablewidget.rowCount()):
                item = self.tablewidget.item(row, col)
                if item is None:
                    continue
                max_chars = max(max_chars, len(item.text()) if item.text() else 0)

            preferred_width = max(90, min(500, max_chars * font_metrics.averageCharWidth() + 24))
            estimated_widths.append(preferred_width)
            weights.append(max(1, max_chars))

        total_estimated = sum(estimated_widths)
        if total_estimated <= 0:
            return

        if len(estimated_widths) > 1:
            for col in range(self.tablewidget.columnCount()):
                header.setSectionResizeMode(col, QHeaderView.Interactive)

            if total_estimated <= available_width:
                extra_width = available_width - total_estimated
                total_weight = sum(weights)
                widths = estimated_widths[:]
                if total_weight > 0:
                    for idx, _ in enumerate(widths):
                        widths[idx] += int(extra_width * (weights[idx] / total_weight))
                    # Preserve the requested window width exactly while keeping the proportional split.
                    while sum(widths) < available_width:
                        for idx in range(len(widths)):
                            if sum(widths) >= available_width:
                                break
                            widths[idx] += 1
                    while sum(widths) > available_width:
                        for idx in range(len(widths) - 1, -1, -1):
                            if widths[idx] > 90 and sum(widths) > available_width:
                                widths[idx] -= 1
                                if sum(widths) <= available_width:
                                    break
                for col, width in enumerate(widths):
                    header.resizeSection(col, width)
            else:
                scale = available_width / total_estimated
                widths = [max(90, int(width * scale)) for width in estimated_widths]
                for col, width in enumerate(widths):
                    header.resizeSection(col, width)
        else:
            header.setSectionResizeMode(0, QHeaderView.Stretch)

    def _build_details_panel(self, columns):
        """Add a selection details panel that mirrors the current DataFrame columns."""
        self._details_group = QGroupBox("Details", self)
        details_layout = QFormLayout(self._details_group)
        self._details_labels = {}

        for column in columns:
            label = QLabel()
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setWordWrap(True)
            self._details_labels[column] = label
            details_layout.addRow(f"{column}:", label)

        self._details_group.hide()
        self.verticalLayout_2.insertWidget(3, self._details_group)

    def _resize_row_heights(self):
        """Fit wrapped cells while keeping long rows compact by default."""
        maximum_height = 120
        self.tablewidget.resizeRowsToContents()
        for row in range(self.tablewidget.rowCount()):
            natural_height = self.tablewidget.rowHeight(row)
            self._natural_row_heights[row] = natural_height
            self.tablewidget.setRowHeight(row, min(natural_height, maximum_height))

    def _resize_interruption_rows(self):
        """Fit wrapped messages while keeping the initial table compact."""
        maximum_height = 120
        self.tablewidget.resizeRowsToContents()
        for row in range(self.tablewidget.rowCount()):
            natural_height = self.tablewidget.rowHeight(row)
            self._natural_row_heights[row] = natural_height
            self.tablewidget.setRowHeight(row, min(natural_height, maximum_height))

    def _toggle_row_expansion(self, row, _column):
        """Expand or collapse a row whose wrapped message exceeds the height cap."""
        natural_height = self._natural_row_heights.get(row, self.tablewidget.rowHeight(row))
        if natural_height <= 120:
            return
        if row in self._expanded_rows:
            self._expanded_rows.remove(row)
            self.tablewidget.setRowHeight(row, 120)
        else:
            self._expanded_rows.add(row)
            self.tablewidget.setRowHeight(row, natural_height)

    def _show_row_details(self, current_row, _current_column, _previous_row, _previous_column):
        """Display the selected row values in Details while keeping the original DataFrame columns."""
        if current_row < 0:
            self._details_group.hide()
            return

        row_values = self._df.iloc[current_row]
        for column, label in self._details_labels.items():
            value = row_values[column]
            if _has_link(value):
                label.setTextFormat(Qt.TextFormat.RichText)
                label.setOpenExternalLinks(True)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            else:
                label.setTextFormat(Qt.TextFormat.AutoText)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setText(str(value))
        self._details_group.show()

    def eventFilter(self, watched, event):
        # The hand cursor over a link of the table (cells with links only)
        if event.type() == QEvent.Type.MouseMove and watched is self.tablewidget.viewport():
            position = event.position() if hasattr(event, "position") else event.pos()
            index = self.tablewidget.indexAt(position.toPoint() if hasattr(position, "toPoint") else position)
            address = ""
            if index.isValid():
                option = QStyleOptionViewItem()
                option.initFrom(self.tablewidget)
                option.rect = self.tablewidget.visualRect(index)
                option.font = self.tablewidget.font()
                option.widget = self.tablewidget
                address = self._link_delegate.anchor_at(option, index, position)
            if address:
                watched.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                watched.unsetCursor()
        return super().eventFilter(watched, event)

    def download_tsv(self):
        """ Download the list as a TSV file      
        """
        filename, _ = QFileDialog.getSaveFileName(None, 'Save TSV file as',filter="*.tsv")

        # save the DataFrame as a TSV file
        # UTF-16 (with its byte order mark) is the text with tabs that Excel opens in columns, with the
        # quotes and accents of the texts. In UTF-8 Excel shows “ as â€œ, and with a UTF-8 byte order
        # mark it splits the lines at the commas instead of the tabs.
        if filename is not None and filename:
            # The links are written as their text followed by their address
            self._df.map(lambda value: _text_with_addresses(value) if _has_link(value) else value).to_csv(
                filename, index=False, sep='\t', encoding='utf-16')
