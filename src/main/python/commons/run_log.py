"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2026
See the file LICENCE for full license details.

Log of a run: what each module did for each file, kept by the LogManager while the
process runs. It is written as a readable text, in the log window ("Help > Logs")
and in the log file of the run, in the Snooz log folder (LogManager), and it is
summarized in the window shown at the end of the run (widgets/RunResultDialog.py).
The text starts with the result of the run (successful or not, and the number of
files), then one part per file, and ends with a summary: the total time and one line
per file. The versions and the times of the run are in the technical details, at the
end.

A run goes over the files of the master module (PSGReader...) one at a time. A
process without a master module runs once, on no particular file: its record has
no file.

Nothing here depends on Qt: the headless runs use it too.
"""
import datetime as dt
import os
import re
import textwrap

from commons.error_hints import explain, short, strip_level_prefix

STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_STOPPED = "stopped"

# Result of a run
RUN_RUNNING = "running"
RUN_DONE = "done"          # every file done
RUN_PROBLEMS = "problems"  # some files stopped, the others done
RUN_STOPPED = "stopped"    # the run stopped before the end

LEVEL_INFO = "info"
LEVEL_WARNING = "warning"
LEVEL_ERROR = "error"

# The files shown in the log ("Show" of the log window), by their result
SHOW_ALL = "all"
SHOW_PROBLEMS = "problems"  # stopped, or with a warning or an error
SHOW_STOPPED = "stopped"
SHOW_WARNINGS = "warnings"
SHOW_DONE = "done"
SHOW_CHOICES = ((SHOW_ALL, "All files"), (SHOW_PROBLEMS, "Problems"),
                (SHOW_STOPPED, "Stopped files"), (SHOW_WARNINGS, "Files with warnings"),
                (SHOW_DONE, "Done files"))

# Characters that a file name cannot hold on Windows
_UNSAFE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
# Width of the labels of the text ("Started", "What to do"...), and of its lines: a
# longer text goes on the next lines (the Python error is kept as it is)
_LABEL_WIDTH = 12
_LINE_WIDTH = 100
# Widest file name of the table of the summary (a longer one pushes its note right)
_NAME_WIDTH = 40
_LEVEL_NAMES = {LEVEL_INFO: "Info", LEVEL_WARNING: "Warning", LEVEL_ERROR: "Error"}


def message_level(text):
    """ The level of a message logged by a module, from the word it starts with. """
    start = text.lstrip(" :-*!").lower()
    if start.startswith("warn"):
        return LEVEL_WARNING
    if start.startswith("error"):
        return LEVEL_ERROR
    return LEVEL_INFO


def duration_text(seconds):
    """ A duration as the user reads it: "0.4 s", "45 s", "3 min 05 s", "2 h 10 min". """
    if seconds is None:
        return ""
    if seconds < 10:
        return f"{seconds:.1f} s"
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min {seconds:02d} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"


def safe_file_name(text):
    """ A text that can be used in a file name. """
    return _UNSAFE_NAME.sub("_", text).strip(" .") or "Snooz"


class Message:
    """ A message logged by a module, or about the run. """

    def __init__(self, text, level=None, time=None):
        self.text = str(text).strip("\n")
        self.level = level or message_level(self.text)
        self.time = time or dt.datetime.now()

    @property
    def shown_text(self):
        """ The text without the level written at its start (the level is shown). """
        return strip_level_prefix(self.text) if self.level != LEVEL_INFO else self.text


class Failure:
    """ Why a file stopped: in plain words, what to do, and the Python error. """

    def __init__(self, why, hint=None, details=None):
        self.why = why
        self.hint = hint
        self.details = details

    @classmethod
    def from_exception(cls, exception, details=None):
        why, hint = explain(exception)
        return cls(why, hint, details)


class ModuleRecord:
    """ A module that ran for a file. """

    def __init__(self, identifier, label):
        self.identifier = identifier
        self.label = label
        self.started = dt.datetime.now()
        self.duration = None
        self.status = STATUS_RUNNING
        self.messages = []
        self.failure = None


class FileRecord:
    """ One pass of the process: a file of the master module, or the whole run. """

    def __init__(self, index):
        self.index = index
        # Number of files of the run and the file, told by the master module
        self.total = None
        self.path = None
        self.started = dt.datetime.now()
        self.duration = None
        self.status = STATUS_RUNNING
        self.modules = []
        # Messages that are not from a module
        self.messages = []
        # Why it stopped, when no module said it
        self._failure = None

    @property
    def name(self):
        return os.path.basename(self.path) if self.path else None

    @property
    def stopped_module(self):
        """ The module that stopped the file, None if none did. """
        for module in self.modules:
            if module.failure is not None:
                return module
        return None

    @property
    def failure(self):
        module = self.stopped_module
        return module.failure if module is not None else self._failure

    @failure.setter
    def failure(self, value):
        self._failure = value

    def all_messages(self):
        """ (module label, message) of the file, in their order. """
        items = [(module.label, message) for module in self.modules for message in module.messages]
        items.extend(("", message) for message in self.messages)
        items.sort(key=lambda item: item[1].time)
        return items

    def count(self, level):
        return sum(1 for _, message in self.all_messages() if message.level == level)

    @property
    def has_warnings(self):
        """ True when a module wrote a warning or an error message for the file. """
        return any(message.level in (LEVEL_WARNING, LEVEL_ERROR) for _, message in self.all_messages())


class RunLog:
    """ Log of a run of a tool or a process. """

    def __init__(self, title="Process", version="", snooz_version="", packages=None,
                 module_labels=None):
        self.title = title
        self.version = version
        self.snooz_version = snooz_version
        # (name, version) of the packages of the process
        self.packages = list(packages or [])
        self.module_labels = dict(module_labels or {})
        self.started = dt.datetime.now()
        self.ended = None
        self.result = RUN_RUNNING
        self.files = []
        self.messages = []
        # The log file, once saved
        self.log_path = None
        # Why the log file could not be saved, if it could not
        self.save_error = None

    @classmethod
    def from_process(cls, graph_json, snooz_version=""):
        """ The log of a run of a process description (a tool or a process). """
        tool = graph_json.get("tool_params", {})
        packages = [(package.get("package_name", ""), package.get("package_version", ""))
                    for package in graph_json.get("dependencies", [])]
        labels = {}
        for node in graph_json.get("process_params", {}).get("nodes", []):
            labels[node.get("identifier")] = node.get("module_label") or node.get("name", "")
        return cls(tool.get("tool_label") or "Process", tool.get("tool_version", ""), snooz_version,
                   packages, labels)

    # ----- While the process runs -----

    @property
    def current_file(self):
        return self.files[-1] if self.files and self.files[-1].status == STATUS_RUNNING else None

    def start_file(self):
        record = FileRecord(len(self.files) + 1)
        self.files.append(record)
        return record

    def set_file(self, path, total=None):
        """ The master module told the file of the pass and the number of files. """
        record = self.current_file or (self.files[-1] if self.files else None)
        if record is None:
            return
        if path:
            record.path = str(path)
        if total:
            record.total = int(total)

    def module_started(self, identifier):
        record = self.current_file or self.start_file()
        module = ModuleRecord(identifier, self.module_labels.get(identifier) or "Module")
        record.modules.append(module)
        return module

    def _module(self, identifier):
        record = self.current_file
        if record is None:
            return None
        for module in reversed(record.modules):
            if module.identifier == identifier:
                return module
        return None

    def module_done(self, identifier, duration):
        module = self._module(identifier)
        if module is not None:
            module.duration = duration
            module.status = STATUS_DONE

    def module_failed(self, identifier, exception, details=None):
        module = self._module(identifier) or self.module_started(identifier)
        module.duration = (dt.datetime.now() - module.started).total_seconds()
        module.status = STATUS_STOPPED
        module.failure = Failure.from_exception(exception, details)

    def add_message(self, identifier, text):
        """ A message logged by a module (or about the run, identifier not a module). """
        message = Message(text)
        module = self._module(identifier)
        if module is not None:
            module.messages.append(message)
        elif self.current_file is not None:
            self.current_file.messages.append(message)
        else:
            self.messages.append(message)

    def end_file(self, path=None, total=None, exception=None, details=None, stopped=False):
        """ The pass is over: done, or stopped (by the exception, if there is one). """
        record = self.current_file
        if record is None:
            return
        self.set_file(path, total)
        record.duration = (dt.datetime.now() - record.started).total_seconds()
        if exception is None and not stopped:
            record.status = STATUS_DONE
            return
        record.status = STATUS_STOPPED
        if record.failure is None:
            record.failure = Failure.from_exception(exception, details) if exception is not None \
                else Failure("The run was stopped before this file was done.")

    def end_run(self, result, path=None, exception=None, details=None):
        """ The run is over. A file still running stopped with it. """
        if self.current_file is not None:
            self.end_file(path, exception=exception, details=details,
                          stopped=result == RUN_STOPPED)
        self.ended = dt.datetime.now()
        self.result = result

    # ----- Summary -----

    @property
    def duration(self):
        end = self.ended or dt.datetime.now()
        return (end - self.started).total_seconds()

    @property
    def has_files(self):
        """ True when the run went over files (a master module). """
        return any(record.path or (record.total or 0) > 1 for record in self.files)

    @property
    def total_files(self):
        """ The number of files of the run, told by the master module. Never less than
        the files already gone over: a master module that does not tell it says 1. """
        totals = [record.total for record in self.files if record.total]
        return max(totals + [len(self.files)])

    @property
    def done_files(self):
        return [record for record in self.files if record.status == STATUS_DONE]

    @property
    def stopped_files(self):
        return [record for record in self.files if record.status == STATUS_STOPPED]

    def count(self, level):
        return sum(record.count(level) for record in self.files) + \
            sum(1 for message in self.messages if message.level == level)

    def result_text(self):
        """ The result in one line, successful or not: "Not successful, 1 of 3 files
        stopped, 2 done". """
        warnings = self.count(LEVEL_WARNING)
        warning_text = f", {warnings} warning{'s' if warnings != 1 else ''}" if warnings else ""
        done, stopped, total = len(self.done_files), len(self.stopped_files), self.total_files
        if self.result == RUN_RUNNING:
            return f"Running, {done} of {total} files done" if self.has_files else "Running"
        if not self.has_files:
            return ("Successful" if self.result == RUN_DONE else "Not successful, the run stopped") + warning_text
        if self.result == RUN_DONE:
            return f"Successful, {done} of {total} files done{warning_text}"
        if self.result == RUN_PROBLEMS:
            return f"Not successful, {stopped} of {total} files stopped, {done} done{warning_text}"
        return f"Not successful, the run stopped before the end, {done} of {total} files done{warning_text}"

    def matches(self, record, show=SHOW_ALL):
        """ True when the file is shown: its result is the one asked (show). """
        problem = record.status == STATUS_STOPPED or record.has_warnings
        if show == SHOW_STOPPED and record.status != STATUS_STOPPED:
            return False
        if show == SHOW_DONE and record.status != STATUS_DONE:
            return False
        if show == SHOW_WARNINGS and not record.has_warnings:
            return False
        if show == SHOW_PROBLEMS and not problem:
            return False
        return True

    def shown_files(self, show=SHOW_ALL):
        """ The files shown for a choice of results. """
        return [record for record in self.files if self.matches(record, show)]

    def files_tsv(self):
        """ The list of the files of the run as a table (.tsv): one row per file, its
        result, its time and why it stopped. A spreadsheet sorts and filters it. """
        import csv
        import io
        out = io.StringIO()
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(["index", "file", "folder", "result", "warnings", "time_s", "time", "started",
                         "stopped_in", "why", "what_to_do"])
        for record in self.files:
            module = record.stopped_module
            failure = record.failure if record.status == STATUS_STOPPED else None
            writer.writerow([record.index, record.name or "", os.path.dirname(record.path) if record.path else "",
                             record.status, record.count(LEVEL_WARNING) + record.count(LEVEL_ERROR),
                             f"{record.duration:.1f}" if record.duration is not None else "",
                             duration_text(record.duration), f"{record.started:%Y-%m-%d %H:%M:%S}",
                             module.label if module is not None and failure is not None else "",
                             " ".join(failure.why.split()) if failure else "",
                             failure.hint if failure and failure.hint else ""])
        return out.getvalue()

    def default_file_name(self):
        """ The name of the log file: the tool, the date and the time of the run. """
        return f"{safe_file_name(self.title)}_{self.started:%Y-%m-%d_%H%M%S}_log.txt"

    # ----- Text -----

    def text(self, technical=True, problems_only=False, show=SHOW_ALL, summary=True):
        """ The log as a readable text. It starts with the result of the run.

        technical: with the modules of each file and their time, the Python error, and
            after the summary the tool, the versions and the times of the run.
        show: only the files of these results (problems_only: the files with a warning,
            an error or a stop).
        summary: with the summary at the end: successful or not, the total time and one
            line per file, its result and its time (the files shown).
        """
        if problems_only:
            show = SHOW_PROBLEMS
        shown = self.shown_files(show)
        lines = [self.result_text()]
        quiet = show in (SHOW_PROBLEMS, SHOW_STOPPED, SHOW_WARNINGS)
        for message in self.messages:
            if quiet and message.level == LEVEL_INFO:
                continue
            lines.append(_row(_LEVEL_NAMES[message.level], message.shown_text))

        for record in shown:
            lines.append("")
            lines.extend(self._file_lines(record, technical, quiet))
        if show != SHOW_ALL and not shown and self.files:
            lines.extend(["", "No file matches."])
        if summary:
            lines.append("")
            lines.extend(self._summary_lines(shown))
        # The details end the log: not in the log file while the run goes on (the next
        # files are added after its text)
        if technical and summary:
            lines.append("")
            lines.extend(self._details_lines())
        return "\n".join(lines) + "\n"

    def _details_lines(self):
        """ The tool, the versions and the times of the run (technical details). """
        lines = ["Run details"]
        lines.append(_row("Tool", f"{self.title} {self.version}".strip()))
        versions = [f"Snooz {self.snooz_version}".strip()]
        versions.extend(f"{name} {version}".strip() for name, version in self.packages)
        lines.append(_row("Versions", " · ".join(versions)))
        lines.append(_row("Started", f"{self.started:%Y-%m-%d %H:%M:%S}"))
        if self.ended is not None:
            lines.append(_row("Ended", f"{self.ended:%Y-%m-%d %H:%M:%S}"))
        return lines

    def file_text(self, record, technical=True):
        """ The text of one file of the log (added to the log file after each file). """
        return "\n".join(self._file_lines(record, technical, False))

    def _summary_lines(self, records):
        """ The end of the log: successful or not, the total time, and one line per file
        with its result, its time, and the module that stopped it or its warnings. """
        lines = ["Summary"]
        lines.append(_row("Result", self.result_text()))
        total = duration_text(self.duration)
        lines.append(_row("Total time", total if self.ended is not None else f"{total} so far"))
        if not self.has_files or not records:
            return lines
        index_width = len(str(max(record.index for record in records)))
        name_width = min(max(len(record.name or "") for record in records), _NAME_WIDTH)
        lines.append("")
        lines.append(f"  {'#'.rjust(index_width)}  {'Result'.ljust(7)}  {'Time'.ljust(11)}  "
                     f"{'File'.ljust(name_width)}  Note")
        for record in records:
            status = {STATUS_DONE: "done", STATUS_STOPPED: "stopped"}.get(record.status, "running")
            if record.status == STATUS_STOPPED and record.failure is not None:
                module = record.stopped_module
                note = f"{module.label} · " if module is not None else ""
                note += short(record.failure.why, 90)
            else:
                count = record.count(LEVEL_WARNING) + record.count(LEVEL_ERROR)
                note = f"{count} warning{'s' if count != 1 else ''}" if count else ""
            name = record.name or ""
            lines.append(f"  {str(record.index).rjust(index_width)}  {status.ljust(7)}  "
                         f"{duration_text(record.duration).ljust(11)}  {name.ljust(name_width)}  {note}".rstrip())
        return lines

    def _file_lines(self, record, technical, problems_only):
        if record.status == STATUS_STOPPED:
            state = f"stopped after {duration_text(record.duration)}"
        elif record.status == STATUS_DONE:
            state = f"done in {duration_text(record.duration)}"
        else:
            state = "running"
        if self.has_files:
            # The number of files of the run: a master module that stops on its file
            # may not have told it yet
            title = f"File {record.index} of {self.total_files}"
            if record.name:
                title += f" · {record.name}"
        else:
            title = "Run"
        lines = [f"{title} · {state}"]
        folder = os.path.dirname(record.path) if record.path else ""
        if folder:
            lines.append(_row("Folder", os.path.normpath(folder), indent=2, wrap=False))

        for label, message in record.all_messages():
            if problems_only and message.level == LEVEL_INFO:
                continue
            text = _without_folder(message.shown_text, folder)
            text = f"{label} · {text}" if label else text
            lines.append(_row(_LEVEL_NAMES[message.level], text, indent=2))

        failure = record.failure
        if record.status == STATUS_STOPPED and failure is not None:
            module = record.stopped_module
            if module is not None:
                lines.append(_row("Stopped in", module.label, indent=2))
            lines.append(_row("Why", failure.why, indent=2))
            if failure.hint:
                lines.append(_row("What to do", failure.hint, indent=2))

        if technical:
            if record.modules:
                lines.append("  Modules")
                width = max(len(module.label) for module in record.modules)
                for module in record.modules:
                    if module.status == STATUS_STOPPED:
                        state = "stopped"
                    elif module.status == STATUS_DONE:
                        state = duration_text(module.duration)
                    else:
                        state = "not finished"
                    lines.append(f"    {module.started:%H:%M:%S}  {module.label.ljust(width)}  {state}")
            if failure is not None and failure.details:
                lines.append("  Python error")
                lines.extend("    " + line for line in failure.details.rstrip().splitlines())
        return lines


def _without_folder(text, folder):
    """ A message of a module without the folder of the file (shown once, as "Folder"):
    "E:/psg/learn-nsrr01.edf has been read." becomes "learn-nsrr01.edf has been read." """
    if not folder:
        return text
    shortened = text
    for variant in {folder, folder.replace("\\", "/"), folder.replace("/", "\\"), os.path.normpath(folder)}:
        for separator in ("/", "\\"):
            shortened = shortened.replace(variant.rstrip("/\\") + separator, "")
    return shortened.strip() if shortened != text else text


def _row(label, text, indent=0, wrap=True):
    """ A labelled line of the text. A long text is wrapped (not a path: wrap False),
    its next lines are aligned with its first one; the words are not cut. """
    head = " " * indent + label.ljust(_LABEL_WIDTH)
    width = max(_LINE_WIDTH - len(head), 40)
    text_lines = []
    for line in str(text).splitlines() or [""]:
        if not wrap:
            text_lines.append(line)
            continue
        text_lines.extend(textwrap.wrap(line, width, break_long_words=False, break_on_hyphens=False) or [""])
    rows = [head + text_lines[0]]
    rows.extend(" " * len(head) + line for line in text_lines[1:])
    return "\n".join(rows)
