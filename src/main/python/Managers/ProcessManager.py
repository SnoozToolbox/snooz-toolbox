"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2024
See the file LICENCE for full license details.
"""
import copy
import datetime as dt
import json
import pandas as pd
import os
import time

import config

# Import Qt and shiboken6 - config.py provides stubs in headless mode
import shiboken6
from qtpy import QtCore
from qtpy.QtCore import Qt
from qtpy.QtWidgets import QMessageBox
from qtpy.QtWidgets import QFileDialog
from qtpy.QtWidgets import QProgressDialog
from commons.NodeRuntimeException import NodeRuntimeException
from commons.run_log import SHOW_ALL, SHOW_PROBLEMS
from flowpipe import Graph
from flowpipe.ActivationState import ActivationState
from flowpipe.utilities import import_class 
from Managers.Manager import Manager
from ProcessWorker import ProcessWorker

# Import GUI components only if not in headless mode
# These files contain real Qt code and cannot be imported in headless mode
if not config.HEADLESS_MODE:
    from ProcessUI.ProcessView import ProcessView
    from ProcessUI.ProgressDialog import ProgressDialog
    from qtpy.QtWidgets import QApplication
    from widgets.TableDialog import TableDialog
    from widgets.MissingPackagesDialog import MissingPackagesDialog
    from widgets.RunResultDialog import SHOW_LOG, RunResultDialog
else:
    # Minimal stubs for headless mode - allow instantiation but do nothing
    class ProcessView:
        def __init__(self, *args, **kwargs):
            pass
        def __getattr__(self, name):
            # Return a dummy callable for any attribute access
            return lambda *args, **kwargs: None
    class ProgressDialog:
        def __init__(self, *args, **kwargs):
            pass
        def show(self):
            pass
        def close(self):
            pass
    class TableDialog:
        def __init__(self, *args, **kwargs):
            pass
        def exec_(self):
            pass
    class MissingPackagesDialog:
        def __init__(self, *args, **kwargs):
            pass
        def exec_(self):
            pass

# Topic to show the log window (MainWindow), published by "Show the log" at the end of a run
SHOW_LOGS_TOPIC = "show_logs"

class processState:
    LOADED_FROM_FILE = "loaded_from_file"
    LOADED_FROM_PACKAGE = "LOADED_FROM_PACKAGE"
    NEW_PROCESS = "new_process"
    NONE = "none"

class ProcessManager(Manager):
    graph_outputs = QtCore.Signal(dict)

    def __init__(self, managers):
        super().__init__(managers)
        self._current_state = processState.NONE
        self._is_loaded = False
        self._load_from_package = False
        self._current_filepath = None
        self._current_package_item = None
        self._progress_dialog = None

        # WARNING Multithreading currently does not work well with our libraries that use PyBind11.
        # See this for more information: https://pybind11.readthedocs.io/en/stable/advanced/misc.html#global-interpreter-lock-gil
        self._use_multithread = False

    def initialize(self):
        self._managers.pub_sub_manager.subscribe(self, "process_activation_request")

    # Properties
    @property
    def use_multithread(self):
        return self._use_multithread
    
    @use_multithread.setter
    def use_multithread(self, value):
        self._use_multithread = value

    @property
    def current_state(self):
        return self._current_state
    
    @current_state.setter
    def current_state(self, value):
        self._current_state = value

    # Slots
    @QtCore.Slot()
    def progression_update(self, total_count, counter):
        if self._progress_dialog is not None:
            self._progress_dialog.progression_update(total_count, counter)
    
    @QtCore.Slot()
    def process_finished(self, outputs, interruptions):
        if self._progress_dialog is not None:
            self._progress_dialog.close()
        # The result, the files that could not be processed and why, and where the
        # results and the log are
        self._show_run_result(interruptions)

        self.graph_outputs.emit(outputs)

    @QtCore.Slot()
    def process_interrupted(self, outputs, interruptions):
        if self._progress_dialog is not None:
            self._progress_dialog.close()

        self._is_running = False
        self._show_run_result(interruptions)

    # Public functions    
    def save_scene_to_file(self, filepath):
        with open(filepath, 'w') as f:
            json.dump(self._process_view.scene.serialize(), f, indent=4)

    def process_activation_request(self, sender):
        # Ask the permission to load content, the content manager will ask the user if
        # there is something to be saved.
        is_allowed = self._managers.content_manager.ask_permission_to_load_process()
        if not is_allowed:
            return False
        
        # removed temporarily as there is a duplicate loading dialog in the ToolManager. 
        # self._open_loading_dialog() 
        # Unload the content of any process or tool if needed, the content manager will
        # figure out if it's necessary or not.
        self._managers.content_manager.unload_app_content()
        self._managers.content_manager.unload_process_content()
        self._managers.content_manager.unload_tool_content()

        with open(sender.item_description_file, 'r') as f:
            data = json.load(f)

            missing_packages = self._managers.package_manager.check_missing_packages(data["dependencies"])
            if len(missing_packages) > 0:
                if config.HEADLESS_MODE:
                    print("ERROR: Missing required packages:")
                    for pkg in missing_packages:
                        print(f"  - {pkg.get('package_name', 'Unknown')} (version: {pkg.get('package_version', 'Unknown')})")
                    print("Please install missing packages before running the process.")
                else:
                    missing_package_dialog = MissingPackagesDialog(missing_packages, 
                                                                   self._managers.package_manager)
                    missing_package_dialog.exec_()
                    self._close_loading_dialog()
                return False

            success = self.load_dependencies_from_description(data)
            if not success:
                message = f"ProcessManager could not load process"
                self._managers.pub_sub_manager.publish(self, "show_error_message", message)
                self._close_loading_dialog()
                return False

            success = self.load_content_from_file(data, sender.item_description_file)
            if not success:
                message = f"ProcessManager could not load process"
                self._managers.pub_sub_manager.publish(self, "show_error_message", message)
                self._managers.content_manager.unload_process_content()
                self._managers.content_manager.unload_tool_content()
                self._close_loading_dialog()
                return False

            self._load_from_package = True
            self._current_package_item = sender
            self._current_state = processState.LOADED_FROM_PACKAGE
            
            filename = os.path.basename(sender.item_description_file)
            self._managers.pub_sub_manager.publish(self, "change_process_title", filename)
            # See comment above in same method.
            # self._close_loading_dialog()
        return True

    def new_process(self):
        # Ask the permission to load content, the content manager will ask the user if
        # there is something to be saved.
        is_allowed = self._managers.content_manager.ask_permission_to_load_process()
        if not is_allowed:
            return
        
        # Unload the content of any process or tool if needed, the content manager will
        # figure out if it's necessary or not.
        self._open_loading_dialog()
        self._managers.content_manager.unload_process_content()
        self._managers.content_manager.unload_tool_content()
        self._managers.module_manager.load_latest_modules_dependencies()
        
        self._process_view = ProcessView(self._managers)
        self._managers.content_manager.load_process_content(self._process_view)
        self._is_loaded = True
        self._load_from_package = False
        self._current_filepath = None
        self._current_state = processState.NEW_PROCESS

        title = f"New process"
        self._managers.pub_sub_manager.publish(self, "change_process_title", title)
        self._close_loading_dialog()

        self._managers.navigation_manager.show_process_button()
        
    def open_process_file(self, filepath):
        # Unload the content of any process or tool if needed, the content manager will
        # figure out if it's necessary or not.
        self._open_loading_dialog()
        self._managers.content_manager.unload_process_content()
        self._managers.content_manager.unload_tool_content()
        
        with open(filepath, 'r') as f:
            try:
                data = json.load(f)
            except Exception as e:
                message = f"ProcessManager could not load process: {e}"
                self._managers.pub_sub_manager.publish(self, "show_error_message", message)
                self._close_loading_dialog()
                return False

            success = self.load_dependencies_from_description(data)
            if not success:
                message = f"ProcessManager could load process"
                self._managers.pub_sub_manager.publish(self, "show_error_message", message)
                self._close_loading_dialog()
                return False

            success = self.load_content_from_file(data, filepath)
            if not success:
                message = f"ProcessManager could load process"
                self._managers.pub_sub_manager.publish(self, "show_error_message", message)
                self._managers.content_manager.unload_process_content()
                self._managers.content_manager.unload_tool_content()
                self._close_loading_dialog()
                return False
                
            self._current_filepath = filepath
            self._load_from_package = False
            self._current_package_item = None
            self._current_state = processState.LOADED_FROM_FILE

            # Get filename from path
            filename = os.path.basename(filepath)
            self._managers.pub_sub_manager.publish(self, "change_process_title", filename)

        self._managers.pub_sub_manager.publish(self, "file_opened", filepath)
        self._close_loading_dialog()
        return True
    
    def open_process(self):
        # Ask the permission to load content, the content manager will ask the user if
        # there is something to be saved.
        is_allowed = self._managers.content_manager.ask_permission_to_load_process()
        if not is_allowed:
            return False

        filepath, _ = QFileDialog.getOpenFileName(
            None, 
            "Open Process JSON File",
            None, 
            "JSON Files (*.json)")
        if not filepath:
            return False
        
        return self.open_process_file(filepath)
    
    def save_process(self):
        if self._current_state == processState.NEW_PROCESS:
            self.save_process_as()
        else:
            self._save_process()

    def save_process_as(self):
        self._current_filepath, _ = QFileDialog.getSaveFileName(None, 'Save process as', filter='*.json')
        if self._current_filepath == '':
            self._current_filepath = None
            return
        if not self._current_filepath.endswith(".json"):
            self._current_filepath = self._current_filepath + ".json"

        graph = self._process_view.scene.serialize()

        # Save JSON to file
        with open(self._current_filepath, 'w') as f:
            json.dump(graph, f, indent=4)

        self._process_view.scene.take_snapshot()
        message = f"Process saved"
        self._managers.pub_sub_manager.publish(self, "show_info_message", message)
        self._current_state = processState.LOADED_FROM_FILE

        filename = os.path.basename(self._current_filepath)
        self._managers.pub_sub_manager.publish(self, "change_process_title", filename)
        self._managers.pub_sub_manager.publish(self, "file_opened", self._current_filepath)
    
    def close_process(self):
        # Ask the permission to load content, the content manager will ask the user if
        # there is something to be saved.
        is_allowed = self._managers.content_manager.ask_permission_to_load_process()
        if not is_allowed:
            return
        
        # Unload the content of any process or tool if needed, the content manager will
        # figure out if it's necessary or not.
        self._managers.content_manager.unload_process_content()
        self._managers.content_manager.unload_tool_content()
        self._current_state = processState.NONE
    
    def run_current_process(self):
        if self._is_loaded:
            # The modules that failed during the last run are no longer drawn red
            for node in self._process_view.nodes:
                node.clear_failed()
            graph_json = self._process_view.scene.serialize()
            self.run(graph_json)

    def on_topic_update(self, topic, message, sender):
        if topic == "process_activation_request":
            self.process_activation_request(sender)

    def ask_unsaved(self):
        if not self._is_loaded:
            return True
        
        if not self._process_view.scene.is_dirty():
            return True
        
        # TODO Check if dirty and ask the user for save
        # Ask yes no answer
        dialog = QMessageBox()
        dialog.setWindowTitle("Unsaved work")
        dialog.setText("The current process has unsaved changes, do you want to save them before closing the process?")
        dialog.setStandardButtons(QMessageBox.Cancel |QMessageBox.Yes | QMessageBox.No)
        dialog.setDefaultButton(QMessageBox.No)
        result = dialog.exec_()
        if result == QMessageBox.Yes:
            self._save_process()
        return result != QMessageBox.Cancel

    def unload_content(self):
        if self._is_loaded:
            if self._process_view is not None:
                self._process_view.unsubscribe_all_topics()
                self._process_view.cleanup() # Added in an effort to have a more concise cleanup
            self._managers.pub_sub_manager.clear_temp_topics()
            self._unload_dependencies()
            self._current_package_item = None
            self._process_view._process_graphics_view.setScene(None)
            if self._process_view._process_graphics_scene is not None:
                if self._process_view._process_graphics_scene.items() is not None:
                    for item in self._process_view._process_graphics_scene.items():
                        self._process_view._process_graphics_scene.removeItem(item)
                        shiboken6.delete(item)
            self._process_view._process_graphics_view = None
            self._process_view._process_graphics_scene = None
            #self._process_view.deleteLater()
            self._process_view = None
            self._is_loaded = False
        
            self._managers.navigation_manager.hide_process_button()

    def load_content_from_file(self, description, filepath):
        self._process_view = ProcessView(self._managers)
        # Really important to keep otherwise the save/load workspace does not work properly for tools.
        self._process_view.scene.data = copy.deepcopy(description) # To possibly remove, as the deepcopy idea was not retained.
        self._process_view.scene.data["process_params"]["nodes"] = []

        try : 
            # Add nodes to scenes
            for node in description["process_params"]["nodes"]:
                # Find the module item in its package
                module_name = node["name"]
                package_name = node["package"]["package_name"]
                package_version = self._get_package_version(description, package_name)

                module_item = self._managers.package_manager.get_package_item(package_name, package_version, module_name)
                if module_item is None:
                    message = f"ProcessManager could not find module {module_name} in package {package_name}"
                    self._managers.pub_sub_manager.publish(self, "show_error_message", message)
                    return False
                
                node["package"]["package_version"] = package_version
                node["module_version"] = module_item.version
                self._process_view.create_node(module_item, node)
            
            self._process_view.connection_manager.update_connections()
            self._process_view.scene.take_snapshot()
            self._managers.content_manager.load_process_content(self._process_view)

            filename = os.path.basename(filepath)
            self._managers.pub_sub_manager.publish(self, "change_process_title", filename)

            self._is_loaded = True
            self._managers.navigation_manager.show_process_button()
        except Exception as e:
            message = f"ProcessManager could not load process: {e}"
            self._managers.pub_sub_manager.publish(self, "show_error_message", message)
            return False

        return True

    def load_dependencies_from_description(self, description):
        try:
            for package in description["dependencies"]:
                package_name = package["package_name"]
                package_version = package["package_version"]
                success = self._managers.package_manager.activate_package(package_name, package_version)
                if not success:
                    return False
        except Exception as e:
            message = f"ProcessManager could not load dependencies: {e}"
            self._managers.pub_sub_manager.publish(self, "show_error_message", message)
            return False
        return True
    
    def get_node_by_id(self, identifier):
        return self._process_view.get_node_by_id(identifier)
    
    def run(self, graph_json):

        if len(graph_json["process_params"]["nodes"]) == 0:
            message = f"Nothing to run."
            self._managers.pub_sub_manager.publish(self, 'show_info_message', message)
            return

        if self._load_from_package:
            self.worker = ProcessWorker(graph_json, 
                                        self._current_package_item.deepcopy_outputs, 
                                        self._managers, self._use_multithread)
        else:
            self.worker = ProcessWorker(graph_json, False, self._managers, self._use_multithread)

        self.worker.finished.connect(self.process_finished)
        self.worker.progression_update.connect(self.progression_update)
        self.worker.interrupted.connect(self.process_interrupted)

        # TODO Avoid showing the progress dialog when called from the console
        if not config.HEADLESS_MODE:
            # Name of each module that runs, as written on its box in the process
            module_labels = {node.get("identifier"): node.get("module_label", "")
                for node in graph_json["process_params"]["nodes"]}
            if self._progress_dialog is not None:
                # The window of the previous run, closed
                self._progress_dialog.deleteLater()
            # Over the main window, which keeps its size: the messages shown at the end
            # of the run are seen at once
            self._progress_dialog = ProgressDialog(module_labels, self._managers.pub_sub_manager,
                                                   QApplication.activeWindow())
            self._progress_dialog.show()
        else:
            self._progress_dialog = None

        if self._use_multithread:
            if not config.HEADLESS_MODE:
                self.thread = QtCore.QThread()
                self.worker.moveToThread(self.thread)
                self.thread.started.connect(self.worker.run)
                self.worker.finished.connect(self.thread.quit)
                self.worker.finished.connect(self.worker.deleteLater)
                self.worker.interrupted.connect(self.thread.quit)
                self.worker.interrupted.connect(self.worker.deleteLater)
                self.worker.interrupted.connect(self.process_interrupted)
                self.thread.finished.connect(self.thread.deleteLater)
                self.thread.start()
            else:
                # In headless mode, multithreading is not supported, run directly
                self.worker.run()
        else:
            self.worker.run()

    def run_console(self, graph_json):
        """Execute process in console/headless mode without Qt dependencies.

        Returns:
            tuple: (passed, interruptions) where passed is True when the analysis
            completed with no interrupted iterations, and interruptions is the list
            of per-iteration failures (empty when none).
        """
        if len(graph_json["process_params"]["nodes"]) == 0:
            print("Nothing to run.")
            return True, []

        self.worker = ProcessWorker(graph_json, False, self._managers, self._use_multithread)
        try:
            self.worker.run()
        except Exception:
            # Non-master NodeRuntimeException re-raises; still report FAIL and allow
            # the caller to write the log.
            self.worker.passed = False
            self.worker.was_interrupted = True
            if getattr(self.worker, "interruptions", None) is None:
                self.worker.interruptions = []

        passed = bool(getattr(self.worker, "passed", False))
        interruptions = getattr(self.worker, "interruptions", None) or []
        return passed, interruptions

    @staticmethod
    def print_headless_analysis_result(passed, interruptions):
        """Print a one-line PASS/FAIL summary for headless runs."""
        if passed:
            print("Analysis PASSED.")
            return

        if interruptions:
            n = len(interruptions)
            label = "iteration" if n == 1 else "iterations"
            print(f"Analysis FAILED: {n} interrupted {label}. The log file tells why.")
        else:
            print("Analysis FAILED: process interrupted. The log file tells why.")

    # Private functions
    def _open_loading_dialog(self):
        self._progress = QMessageBox()
        self._progress.setText("Loading ...\nPlease wait a moment.")
        self._progress.setWindowTitle("Loading ... Please wait a moment.      ")
        self._progress.setStandardButtons(QMessageBox.NoButton)
        self._progress.show()

    def _close_loading_dialog(self):
        if self._progress is not None:
            self._progress.close()
            self._progress = None

    def _show_run_result(self, interruptions):
        """ The window at the end of a run, from the log of the run (LogManager). """
        run = self._managers.log_manager.run
        if config.HEADLESS_MODE or run is None:
            self._show_iteration_interruption_dialog(interruptions)
            return
        dialog = RunResultDialog(run)
        if dialog.exec_() == SHOW_LOG:
            # With stopped files, the log shows the problems first (a run can have
            # hundreds of files); otherwise all of them
            show = SHOW_PROBLEMS if run.stopped_files else SHOW_ALL
            self._managers.pub_sub_manager.publish(self, SHOW_LOGS_TOPIC, show)

    def _show_iteration_interruption_dialog(self, interruptions):
        # create DataFrame from a list of dictionary
        interruption_df = pd.DataFrame(interruptions)
        
        if len(interruptions) > 0:
            # create a pandas DataFrame with only the selected columns, in this order:
            # the file, the module that stopped it, then its message (the keys come
            # sorted by name when the worker sends them)
            keys = list(interruptions[0].keys())
            order = ["identifier", "module", "type", "message"]
            columns = [key for key in order if key in keys] + [key for key in keys if key not in order]
            interruption_df = pd.DataFrame(interruptions, columns=columns)
            
            if config.HEADLESS_MODE:
                print("WARNING: The process could not be completed for these iterations:")
                print(interruption_df.to_string())
            else:
                interruption_dialog = TableDialog(interruption_df,
                    "WARNING!",
                    "The process could not be completed for these iterations:",
                    True)
                interruption_dialog.exec_()

    def _save_process(self):
        # We only allow to save over a package item if the user is in dev mode. We do not want regular
        # user to change the package items.
        if self._current_state == processState.LOADED_FROM_PACKAGE and not config.is_dev:
            message = f"ToolManager could save process"
            self._managers.pub_sub_manager.publish(self, "show_error_message", message)
            return

        if not self._process_view.scene.is_dirty():
            return
        else:
            
            graph = self._process_view.scene.serialize()

            if self._current_state == processState.LOADED_FROM_PACKAGE:
                self._current_filepath = self._current_package_item.item_description_file
            elif self._current_state == processState.NEW_PROCESS:
                self._current_filepath, _ = QFileDialog.getSaveFileName(None, 'Save process', filter='*.json')
                if self._current_filepath == '':
                    self._current_filepath = None
                    return
                if not self._current_filepath.endswith(".json"):
                    self._current_filepath = self._current_filepath + ".json"
                self._current_state = processState.LOADED_FROM_FILE

            # Save JSON to file
            with open(self._current_filepath, 'w') as f:
                json.dump(graph, f, indent=4)

            self._process_view.scene.take_snapshot()
            message = f"Process saved"
            self._managers.pub_sub_manager.publish(self, "show_info_message", message)

    def _unload_dependencies(self):
        self._managers.module_manager.unload_all_modules_dependencies()

    def _get_package_version(self, description, package_name):
        for package in description["dependencies"]:
            if package["package_name"] == package_name:
                return package["package_version"]
        return None