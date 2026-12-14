"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2024
See the file LICENCE for full license details.
"""
DEBUG = False

import os

import config
from commons.run_log import SHOW_ALL, STATUS_RUNNING, RunLog
from Managers.Manager import Manager

# Topic published when the log of the run changes (end of a file, end of the run)
RUN_LOG_TOPIC = "run_log_updated"
# Folder of the log files of the runs: the same for all the tools, easy to find ("Open
# the log folder" in the log window, the window at the end of a run and the Help menu).
# By default in the documents of the user; another one can be chosen in the settings
# (File > Settings, General Settings, "Log folder").
SNOOZ_LOG_FOLDER = os.path.join("Snooz", "logs")


def default_log_folder():
    """ The default Snooz log folder: Documents/Snooz/logs of the user. """
    documents = ""
    if not config.HEADLESS_MODE:
        from qtpy.QtCore import QStandardPaths
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    if not documents:
        documents = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.normpath(os.path.join(documents, SNOOZ_LOG_FOLDER))


def chosen_log_folder():
    """ The log folder chosen in the settings, "" when the default one is used. """
    value = config.app_settings.value(config.settings.log_folder, "")
    return os.path.normpath(value) if isinstance(value, str) and value.strip() else ""


def snooz_log_folder():
    """ The Snooz log folder: the one chosen in the settings, or the default one. """
    return chosen_log_folder() or default_log_folder()


def _free_path(path):
    """ The path, or the path with a number when a file already has its name (two runs
    of the same tool in the same second). """
    base, extension = os.path.splitext(path)
    number = 2
    while os.path.exists(path):
        path = f"{base}_{number}{extension}"
        number += 1
    return path


class LogManager(Manager):
    """ LogManager manages logs between the execution of a process and
    the user interface. """

    def __init__(self, managers):
        """ Initialize the log manager.

        Record the logs for each module and also record the logs over a timeline.
        The run being done, or the last one, is also kept as a RunLog
        (commons/run_log.py): the log window and the log file are written from it.

        Parameters
        ----------
            managers : Managers
                The managers
        """
        super().__init__(managers)
        self._logs = {}
        self._timeline_logs = []
        self._run = None
        # Files of the run already written in the log file (save)
        self._saved_files = 0

    @property
    def timeline_logs(self):
        """ Return the logs over a timeline

        Returns
        -------
            Array of logs over a timeline
        """
        return self._timeline_logs

    @property
    def logs(self):
        """ Return the logs for all modules

        Returns
        -------
            Dictionary of logs
        """
        return self._logs

    @property
    def run(self):
        """ The log of the run being done, or of the last one (RunLog), None before. """
        return self._run

    def initialize(self):
        """ Initialize the log manager """
        pass

    def log(self, identifier, entry):
        """ Log an entry

        Parameters
        ----------
            identifier : String
                The identifier of the module
            entry : String
                The entry to log
        """
        if DEBUG: print(f'LogManager.log {identifier}.{entry}')
        if identifier not in self._logs:
            self._logs[identifier] = []

        self._logs[identifier].append(entry)
        self._timeline_logs.append((identifier, entry))
        if self._run is not None:
            self._run.add_message(identifier, entry)

    def get_logs(self, identifier):
        """ Get logs associated with an identifier """
        if DEBUG: print(f'LogManager.get_logs {identifier}')
        if identifier in self._logs:
            return self._logs[identifier]
        else:
            return []

    def clear(self, identifier=None):
        """ Clear the logs
        If an identifier is set, clear the logs of this identifier.
        If not, clear all logs.
        """
        if identifier is not None:
            if identifier in self._logs:
                self._logs[identifier].clear()
        else:
            self._logs.clear()

    def clear_run(self):
        """ Forget the log of the last run (the log file stays). """
        self._run = None
        self._timeline_logs.clear()
        self._publish()

    # ----- The run (ProcessWorker and the modules, flowpipe/node.py) -----

    def start_run(self, graph_json):
        """ A run of the process description starts. """
        self._timeline_logs.clear()
        self._run = RunLog.from_process(graph_json, config.version)
        self._saved_files = 0

    def start_file(self):
        if self._run is not None:
            self._run.start_file()

    def set_file(self, path, total=None):
        """ The master module tells the file being processed and the number of files. """
        if self._run is not None:
            self._run.set_file(path, total)

    def module_started(self, identifier, name=""):
        self._logs.setdefault(identifier, []).append(f"{name}")
        if self._run is not None:
            self._run.module_started(identifier)

    def module_done(self, identifier, start_text, duration_text, seconds):
        self._logs.setdefault(identifier, []).extend(
            [f"Start time:\t{start_text}", f"Process time:\t{duration_text}"])
        if self._run is not None:
            self._run.module_done(identifier, seconds)

    def module_failed(self, identifier, exception, details):
        self._logs.setdefault(identifier, []).append(details)
        if self._run is not None:
            self._run.module_failed(identifier, exception, details)

    def end_file(self, path=None, total=None, exception=None, details=None):
        if self._run is not None:
            self._run.end_file(path, total, exception, details)
            self._publish()

    def end_run(self, result, path=None, exception=None, details=None):
        if self._run is not None:
            self._run.end_run(result, path, exception, details)
            self._publish()

    # ----- Text and file -----

    def text(self, technical=True, problems_only=False, show=SHOW_ALL, summary=True):
        """ The log of the last run as a readable text, "" before the first run
        (RunLog.text). """
        if self._run is None:
            return ""
        return self._run.text(technical, problems_only, show, summary)

    def write(self, path, summary=True):
        """ Write the log of the last run in a file. Raises OSError if it cannot. """
        with open(path, "w", encoding="utf-8") as log_file:
            log_file.write(self.text(summary=summary))

    def _ended_files(self):
        return [record for record in self._run.files if record.status != STATUS_RUNNING]

    def save(self, final=False):
        """ Save the log of the run in its file, in the Snooz log folder.

        Called after each file (final False) and at the end of the run (final True), so
        the log is kept even if Snooz stops. After each file, the files done since the
        last save are added at the end of the file: a run of 1000 files does not write
        its log 1000 times. At the end of the run, the whole log is written again, with
        its summary.
        When the folder chosen in the settings cannot be written (a drive not connected),
        the default folder is used. The headless runs write their log next to the process
        file instead (main.py).
        Returns the path of the file, None if it could not be saved (run.save_error).
        """
        run = self._run
        if run is None or config.HEADLESS_MODE:
            return None
        if run.log_path and not final:
            ended = self._ended_files()
            try:
                with open(run.log_path, "a", encoding="utf-8") as log_file:
                    for record in ended[self._saved_files:]:
                        log_file.write("\n" + run.file_text(record) + "\n")
            except OSError as exc:
                run.save_error = str(exc)
                return None
            self._saved_files = len(ended)
            return run.log_path
        if run.log_path:
            folders = [None]
        else:
            folders = [snooz_log_folder()]
            if default_log_folder() not in folders:
                folders.append(default_log_folder())
        error = None
        for folder in folders:
            try:
                if folder is None:
                    path = run.log_path
                else:
                    os.makedirs(folder, exist_ok=True)
                    path = _free_path(os.path.join(folder, run.default_file_name()))
                # Shown in the log window once the file is written
                run.log_path = path
                # The summary only at the end: the files done next are added after the text
                self.write(path, summary=final)
            except OSError as exc:
                run.log_path = None
                error = exc
                continue
            run.save_error = None
            self._saved_files = len(self._ended_files())
            return path
        run.save_error = str(error)
        return None

    def _publish(self):
        if self._managers is not None and self._managers.pub_sub_manager is not None:
            self._managers.pub_sub_manager.publish(self, RUN_LOG_TOPIC, None)
