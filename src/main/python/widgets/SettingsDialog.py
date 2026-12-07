"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2024
See the file LICENCE for full license details.
"""
import os
import tempfile

from qtpy import QtCore
from qtpy import QtGui
from qtpy import QtWidgets
from qtpy.QtWidgets import QMessageBox, QHeaderView
from pathlib import Path

from config import settings
from Managers.EndpointManager import MenuEndpointHandler
from Managers.LogManager import chosen_log_folder, default_log_folder, snooz_log_folder
from ui.Ui_SettingsDialog import Ui_SettingsDialog

class PathItemDelegate(QtWidgets.QStyledItemDelegate):
    """Render package paths with wrapping based on the current column width."""

    _break_chars = "\\/-"

    @classmethod
    def _wrap_path_text(cls, text, font_metrics, width):
        if not text or width <= 0:
            return text

        tokens = []
        token_start = 0
        for index, character in enumerate(text):
            if character in cls._break_chars:
                tokens.append(text[token_start:index + 1])
                token_start = index + 1
        if token_start < len(text):
            tokens.append(text[token_start:])

        lines = []
        current_line = ""
        for token in tokens:
            candidate = current_line + token
            if current_line and font_metrics.horizontalAdvance(candidate) > width:
                lines.append(current_line)
                current_line = token
            else:
                current_line = candidate

            while current_line and font_metrics.horizontalAdvance(current_line) > width:
                split_index = len(current_line)
                while split_index > 1 and font_metrics.horizontalAdvance(current_line[:split_index]) > width:
                    split_index -= 1
                lines.append(current_line[:split_index])
                current_line = current_line[split_index:]

        if current_line:
            lines.append(current_line)

        return "\n".join(lines)

    def paint(self, painter, option, index):
        if index.column() != 3:
            super().paint(painter, option, index)
            return

        path_option = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(path_option, index)
        text = path_option.text
        path_option.text = ""
        path_option.textElideMode = QtCore.Qt.ElideNone

        style = path_option.widget.style() if path_option.widget else QtWidgets.QApplication.style()
        style.drawControl(QtWidgets.QStyle.CE_ItemViewItem, path_option, painter, path_option.widget)

        text_rect = path_option.rect.adjusted(4, 2, -4, -2)
        text_option = QtGui.QTextOption()
        text_option.setWrapMode(QtGui.QTextOption.NoWrap)
        wrapped_text = self._wrap_path_text(text, path_option.fontMetrics, text_rect.width())

        document = QtGui.QTextDocument()
        document.setDefaultFont(path_option.font)
        document.setDefaultTextOption(text_option)
        document.setPlainText(wrapped_text)
        document.setTextWidth(text_rect.width())

        if path_option.state & QtWidgets.QStyle.State_Selected:
            painter.setPen(path_option.palette.highlightedText().color())
        else:
            painter.setPen(path_option.palette.text().color())

        painter.save()
        painter.translate(text_rect.topLeft())
        document.drawContents(painter, QtCore.QRectF(0, 0, text_rect.width(), text_rect.height()))
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if index.column() != 3:
            return size

        tree = self.parent()
        width = tree.columnWidth(3) - 8 if tree is not None else option.rect.width()
        width = max(width, 120)
        text = index.data(QtCore.Qt.DisplayRole)
        if not text:
            return size

        font_metrics = QtGui.QFontMetrics(option.font)
        text_option = QtGui.QTextOption()
        text_option.setWrapMode(QtGui.QTextOption.NoWrap)
        wrapped_text = self._wrap_path_text(str(text), font_metrics, width)
        document = QtGui.QTextDocument()
        document.setDefaultFont(option.font)
        document.setDefaultTextOption(text_option)
        document.setPlainText(wrapped_text)
        document.setTextWidth(width)

        size.setHeight(max(size.height(), int(document.size().height()) + 6))
        return size

class SettingsDialog(QtWidgets.QDialog, Ui_SettingsDialog):
    """
    SettingsDialog
    Contains all user settings for the application.
    Left side is made of a listWidget and is used to select the category of 
    settings. Right side is made of a stackedWidget. When a settings is selected 
    in the listWidget the corresponding stack is shown to the user.
    """

    def __init__(self, managers, main_window, *args, **kwargs):
        super(SettingsDialog, self).__init__(*args, **kwargs)
        self._managers = managers
        self._settings_manager = managers.settings_manager
        self._main_window = main_window

        self.setupUi(self)
        self.resize(1100, 600)
        self.setMinimumWidth(1000)
        self._add_theme_setting()
        self._add_log_folder_setting()
        self._configure_package_tree()
        self._load_package_list()

    def _add_theme_setting(self):
        """ General Settings: the theme of Snooz (light or dark). Snooz restarts to
        change its theme, after asking the user (MainWindow.request_theme).
        """
        style_manager = self._managers.style_manager
        layout = QtWidgets.QHBoxLayout()
        layout.addWidget(QtWidgets.QLabel("Theme"))
        note = QtWidgets.QLabel("Snooz restarts to change its theme.")
        note.setObjectName("settings_note")
        layout.addStretch(1)
        layout.addWidget(note)
        self.theme_comboBox = QtWidgets.QComboBox()
        self.theme_comboBox.setAccessibleName("Theme")
        self.theme_comboBox.addItems(list(style_manager.styles))
        self.theme_comboBox.setCurrentText(style_manager.get_current_style().name)
        self.theme_comboBox.setMinimumWidth(self.reset_to_default_pushButton.sizeHint().width())
        self.theme_comboBox.currentTextChanged.connect(self._on_theme_changed)
        layout.addWidget(self.theme_comboBox)
        # Under the title of the page, above "Reset all settings to default"
        self.verticalLayout_2.insertLayout(1, layout)

    def _add_log_folder_setting(self):
        """ General Settings: the folder of the log files of the runs (Managers/LogManager.py),
        Documents/Snooz/logs by default. A chosen folder must be writable. It is used from
        the next run on.
        """
        layout = QtWidgets.QHBoxLayout()
        layout.addWidget(QtWidgets.QLabel("Log folder"))
        self.log_folder_lineEdit = QtWidgets.QLineEdit()
        self.log_folder_lineEdit.setObjectName("log_folder_lineEdit")
        self.log_folder_lineEdit.setAccessibleName("Log folder")
        self.log_folder_lineEdit.setReadOnly(True)
        layout.addWidget(self.log_folder_lineEdit, 1)
        self.log_folder_choose_pushButton = QtWidgets.QPushButton("Choose...")
        self.log_folder_choose_pushButton.setObjectName("log_folder_choose_pushButton")
        self.log_folder_choose_pushButton.clicked.connect(self._on_choose_log_folder)
        layout.addWidget(self.log_folder_choose_pushButton)
        self.log_folder_default_pushButton = QtWidgets.QPushButton("Default")
        self.log_folder_default_pushButton.setObjectName("log_folder_default_pushButton")
        self.log_folder_default_pushButton.setToolTip(f"Use the default folder, {default_log_folder()}")
        self.log_folder_default_pushButton.clicked.connect(self._on_default_log_folder)
        layout.addWidget(self.log_folder_default_pushButton)
        note = QtWidgets.QLabel("The log of each run is saved in this folder. "
                                "The default folder is Snooz/logs in your documents.")
        note.setObjectName("settings_note")
        note.setWordWrap(True)
        # Under the theme, above "Reset all settings to default"
        self.verticalLayout_2.insertLayout(2, layout)
        self.verticalLayout_2.insertWidget(3, note)
        self._show_log_folder()

    def _show_log_folder(self):
        self.log_folder_lineEdit.setText(snooz_log_folder())
        self.log_folder_lineEdit.setToolTip(snooz_log_folder())
        self.log_folder_lineEdit.setCursorPosition(0)
        self.log_folder_default_pushButton.setEnabled(bool(chosen_log_folder()))

    def _on_choose_log_folder(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose the log folder", snooz_log_folder())
        if not folder:
            return
        folder = os.path.normpath(folder)
        try:
            # A folder where Snooz can write
            with tempfile.TemporaryFile(dir=folder):
                pass
        except OSError:
            QMessageBox.warning(self, "Log folder",
                                f"Snooz cannot write in {folder}.\n\nChoose another folder.")
            return
        self._settings_manager.set_setting(settings.log_folder, "" if folder == default_log_folder() else folder)
        self._show_log_folder()

    def _on_default_log_folder(self):
        self._settings_manager.set_setting(settings.log_folder, "")
        self._show_log_folder()

    def _on_theme_changed(self, name):
        if not self._main_window.request_theme(name):
            # Not changed (the user canceled): the theme Snooz is shown in
            current = self._managers.style_manager.get_current_style().name
            if self.theme_comboBox.currentText() != current:
                blocked = self.theme_comboBox.blockSignals(True)
                self.theme_comboBox.setCurrentText(current)
                self.theme_comboBox.blockSignals(blocked)

    def _configure_package_tree(self):
        """Use a wider package panel so long paths can be read without Qt shortening them."""
        self.splitter.setSizes([200, 900])
        self.settings_list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)

        self.packages_treewidget.setColumnCount(4)
        self.packages_treewidget.setHeaderLabels(["Name", "Version", "Type", "Path"])
        self.packages_treewidget.setWordWrap(True)
        self.packages_treewidget.setTextElideMode(QtCore.Qt.ElideNone)
        self.packages_treewidget.setUniformRowHeights(False)
        self.packages_treewidget.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.packages_treewidget.setAlternatingRowColors(True)
        self._path_item_delegate = PathItemDelegate(self.packages_treewidget)
        self.packages_treewidget.setItemDelegateForColumn(3, self._path_item_delegate)

        header = self.packages_treewidget.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(80)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Interactive)

        self._update_package_tree_column_widths()

    def _update_package_tree_column_widths(self):
        """Keep the path column wide enough to show the full path in the available space."""
        tree_width = max(self.packages_treewidget.viewport().width(), 500)
        header = self.packages_treewidget.header()

        name_width = max(180, min(260, int(tree_width * 0.30)))
        version_width = max(90, min(120, int(tree_width * 0.12)))
        type_width = max(90, min(120, int(tree_width * 0.12)))
        remaining = max(260, tree_width - name_width - version_width - type_width - 20)

        header.resizeSection(0, name_width)
        header.resizeSection(1, version_width)
        header.resizeSection(2, type_width)
        header.resizeSection(3, max(remaining, 300))
        self.packages_treewidget.scheduleDelayedItemsLayout()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.packages_treewidget is not None:
            self._update_package_tree_column_widths()

    def _load_package_list(self):
        activated_package_items = self._settings_manager.get_setting(settings.activated_package_items, None)

        for package in self._managers.package_manager.packages:
            for package_version in package.package_versions:
                if package_version.name in activated_package_items and package_version.version in activated_package_items[package_version.name]:
                    self._add_package_to_package_ui(package_version, activated_package_items[package_version.name][package_version.version])
                else:
                    self._add_package_to_package_ui(package_version, [])

        self.packages_treewidget.sortByColumn(0, QtCore.Qt.AscendingOrder)

    def plugins_on_add_from_folder(self):
        """"
            plugins_on_add_from_folder
            Ask the user for a package path. Load the package with the package 
            manager and add it to the list of packages if done successfully.
        """
        package_path = str(QtWidgets.QFileDialog.getExistingDirectory(self, "Select Your Plugin Directory"))

        if package_path is None or package_path == '':
            return
        
        package_path = self._normalize_user_package_path(package_path)
        if package_path is None:
            return
        
        try:
            package_version = self._managers.package_manager.register_package(package_path, is_native=False)
            if package_version is None:
                return
            package_version.register_hooks()
        except Exception as err:
            msg = QMessageBox()
            msg.setIcon(QMessageBox.Critical)
            msg.setText(f"{err}")
            msg.setWindowTitle("Import package error")
            msg.exec()
            return

        # Update the UI and user settings if the package was loaded successfully
        self._add_package_to_package_ui(package_version, None)
        self._settings_manager.append_setting(settings.packages, package_path)
        
    def _normalize_user_package_path(self, package_path):
        """Return a corrected package path when the user selected a parent directory by mistake.
        
        Scans subdirectories for a folder containing a {folderName}.json descriptor file.
        """
        selected_path = Path(package_path)

        # Check if selected path itself is a valid package (contains {folderName}.json)
        descriptor_file = selected_path / f"{selected_path.name}.json"
        if descriptor_file.exists():
            return str(selected_path)

        # Scan immediate subdirectories for valid packages
        candidate_paths = []
        try:
            for subfolder in selected_path.iterdir():
                if subfolder.is_dir():
                    descriptor_file = subfolder / f"{subfolder.name}.json"
                    if descriptor_file.exists():
                        candidate_paths.append(subfolder)
        except (OSError, PermissionError):
            # If we can't scan, return original path and let register_package handle it
            return str(selected_path)

        if len(candidate_paths) == 1:
            return str(candidate_paths[0])

        if len(candidate_paths) > 1:
            msg = QMessageBox()
            msg.setIcon(QMessageBox.Warning)
            msg.setText("Multiple valid package folders were found.")
            msg.setInformativeText(
                "Please select one of the package folders directly."
            )
            msg.setWindowTitle("Select package folder")
            msg.exec()
            return None

        return str(selected_path)
    
    
    def plugins_on_remove(self):
        for selected_item in self.packages_treewidget.selectedItems():
            self.packages_treewidget.removeItemWidget(selected_item, 1)
            package_name = selected_item.text(0)
            package_version_number = selected_item.text(1)
            package_path = selected_item.text(3)

            # Remove from package manager
            self._managers.package_manager.unregister_package(package_name, package_version_number)

            # Remove from UI
            row_to_remove = self.packages_treewidget.currentIndex().row()
            self.packages_treewidget.takeTopLevelItem(row_to_remove)

            # Remove from user settings
            packages = self._settings_manager.get_setting(settings.packages, [])
            if isinstance(packages, str):
                self._settings_manager.set_setting(settings.packages, [])
            else:
                if package_path in packages:
                    packages.remove(package_path)
                    self._settings_manager.set_setting(settings.packages, packages)
    
    def reset_to_default(self):
        # Show a confirmation dialog
        confirm_dialog = QMessageBox()
        confirm_dialog.setIcon(QMessageBox.Question)
        confirm_dialog.setText("Are you sure you want to reset to default? This will automatically close the settings window.")
        confirm_dialog.setWindowTitle("Reset to Default")
        confirm_dialog.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        confirm_dialog.setDefaultButton(QMessageBox.No)
        confirm_result = confirm_dialog.exec()

        # If the user confirms, clear the settings
        if confirm_result == QMessageBox.Yes:
            # list of settings to reset
            self._settings_manager.set_setting(settings.packages, [])
            self._settings_manager.set_setting(settings.skip_beta_disclaimer, None)
            self._settings_manager.set_setting(settings.recent_files, [])
            #self._settings_manager.set_setting(settings.activated_package_items, None)
            self._settings_manager.set_setting(settings.activated_package_items, [])
            self._settings_manager.set_setting(settings.module_library_visible, True)
            self._settings_manager.set_setting(settings.log_folder, "")
            self._settings_manager.set_setting(settings.skip_welcome, False)

            # Update the current packages
            # TODO Need to properly handle the case when a tool or module is in used when we 
            # remove its package.
            self._managers.package_manager.deactivate_all_package()
            self._managers.package_manager.unregister_all_packages()

            self._managers.endpoint_manager.get_handler(MenuEndpointHandler.ENDPOINT_NAME).clear()
            self._managers.package_manager.activate_latest_packages()
            self._managers.package_manager.activate_packages_from_settings()
            # Remove from package manager

            # TODO instead of closing the settings dialog which can be confusing to the user, update it all
            # with default values while keeping it open.
            self.close()

    def apply_package_changes(self):
        # For each item within the tree^, check if it's checked.
        activated_package_items = {}
        for i in range(self.packages_treewidget.topLevelItemCount()):
            top_item = self.packages_treewidget.topLevelItem(i)
            package_name = top_item.text(0)
            package_version = top_item.text(1)

            selected_items = []
            for j in range(top_item.childCount()):
                tree_item = top_item.child(j)
                item_name = tree_item.text(0)
                check_state = tree_item.checkState(0)
                if check_state == QtCore.Qt.CheckState.Checked:
                    selected_items.append(item_name)

            if len(selected_items) > 0:
                # Strip any keyword after the package name like (pre-installed)
                package_name = package_name.split(" ")[0]
                if package_name not in activated_package_items:
                    activated_package_items[package_name] = {}

                activated_package_items[package_name][package_version] = selected_items
        
        self._settings_manager.set_setting(settings.activated_package_items, activated_package_items)
        
        self._managers.endpoint_manager.get_handler(MenuEndpointHandler.ENDPOINT_NAME).clear()
        self._managers.module_manager.unregister_all_modules()
        self._managers.package_manager.activate_packages_from_settings()
            
    def _add_package_to_package_ui(self, package_version, activated_items):
        '''
            Add a package to the UI

            Parameters:
                package_description (object): The package description object.

            Returns:
        '''
        # check if the package version is already loaded.
        package_name = package_version.name
        package_version_number = package_version.version
        package_path = package_version.package_path
        is_native = package_version.is_native

        # Add the package to the list
        if is_native:
            package_name = package_name + " (pre-installed)"
            package_item = QtWidgets.QTreeWidgetItem([package_name, package_version_number, None, package_path])
            package_item.setFlags(package_item.flags() | QtCore.Qt.ItemIsAutoTristate | QtCore.Qt.ItemIsUserCheckable)
        else:
            package_item = QtWidgets.QTreeWidgetItem([package_name, package_version_number, None, package_path])
            package_item.setFlags(package_item.flags() | QtCore.Qt.ItemIsAutoTristate | QtCore.Qt.ItemIsUserCheckable)

        package_item.setToolTip(3, package_path)

        # Add each of its module as children.
        for item in package_version.items:
            item_name = item.name
            item_type = item.description["item_type"].capitalize()
            item_version = item.version
            
            module_item = QtWidgets.QTreeWidgetItem([item_name, item_version, item_type, None])
            module_item.setFlags(module_item.flags() | QtCore.Qt.ItemIsAutoTristate | QtCore.Qt.ItemIsUserCheckable)

            if activated_items is not None and item.name in activated_items:
                module_item.setCheckState(0, QtCore.Qt.Checked)
            else:
                module_item.setCheckState(0, QtCore.Qt.Unchecked)

            module_item.setData(0, QtCore.Qt.UserRole, item)
            package_item.addChild(module_item)

        # Add the package item to the tree
        self.packages_treewidget.addTopLevelItems([package_item])