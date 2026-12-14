"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2026
See the file LICENCE for full license details.

Why a module stopped and what to do, in plain words, for the log of the run
(commons/run_log.py) and the window shown at the end of the run.

A module stops in two ways:
    - it raises a NodeException (NodeRuntimeException, NodeInputException) with a
      message written for the user: the message tells why;
    - a Python error that the module did not expect (KeyError, IndexError...): the
      message is technical, the user is told it was not expected.
The hint (what to do) is the one written by the module with its error (the hint of the
NodeException), where the module knows the cause. Without it, the hint is found from
the kind of error and words of its message, for the common problems. There is no hint
when nothing is known: the message of the module is then the only explanation.
Nothing here depends on Qt: the headless runs use it too.
"""
import re

from commons.NodeException import NodeException

# Longest message kept for the window at the end of the run: some errors hold a
# whole table. The log keeps the full message.
SHORT_MESSAGE_LENGTH = 400

# What to do, by problem. The names of the tools and menus are those of Snooz.
HINT_FILE_IN_USE = ("Close the file if it is open in another program (Excel, a PSG viewer), "
                    "check that the folder can be written, then run the tool again.")
HINT_FILE_NOT_FOUND = ("Check that the file was not moved, renamed or deleted after it was added "
                       "to the tool, and that its drive is connected.")
HINT_ENCODING = ("Open the text file in a text editor and save it again with the UTF-8 encoding, "
                 "then run the tool again.")
HINT_MEMORY = "Close the other programs, or run the tool on fewer files at a time."
HINT_STAGES = ("Check that the annotation file of this recording has its sleep stages, with "
               "“Validate Snooz Annotation File” (Preprocessing). Sleep stages saved in "
               "another format are imported first with a Preprocessing tool, such as "
               "“Import Sleep Stage Text Vector”.")
HINT_CHANNEL = ("A channel chosen in the tool is missing or empty in this recording. Check its "
                "montage and its channels in the “Input Files” step.")
HINT_RESTART = ("Restart Snooz and run the tool again. If it happens again, use "
                "“Report this problem” in the log window (“Help > Logs”).")
HINT_UNEXPECTED = ("Check the annotation file of this recording with “Validate Snooz "
                   "Annotation File” (Preprocessing). If it is valid, use “Report this "
                   "problem” in the log window (“Help > Logs”) to send us the log.")

# The page of the documentation to read for a hint about the annotation files: (text of the link,
# page under config.DOCUMENTATION_URL). The window at the end of the run shows it as a link after
# the hint, the log keeps the text of the hint only.
HINT_LINKS = {
    HINT_STAGES: ("the sleep stages of Snooz", "user_guide/accepted_format.html#sleep-staging"),
    HINT_UNEXPECTED: ("the Snooz annotation file format", "user_guide/accepted_format.html#annotation-file-format"),
}

# Words that start a message and say its level: they are shown as the level instead. Only the word in
# capitals (ERROR, WARNING) or followed by a colon or a dash: in "Error while saving the figure", the word
# starts the sentence and is kept.
_LEVEL_PREFIX = re.compile(r"^\s*(?:(?:WARNING|WARN|ERROR)\b\s*[:\-]?|(?i:warning|warn|error)\s*[:\-])\s*")


def strip_level_prefix(text):
    """ The message without the "WARNING :" or "ERROR :" written at its start, from a
    capital letter. """
    stripped = _LEVEL_PREFIX.sub("", text, count=1)
    if not stripped.strip():
        return text
    if stripped != text and stripped[:1].islower():
        stripped = stripped[:1].upper() + stripped[1:]
    return stripped


def _has(text, *words):
    return any(word in text for word in words)


def hint_for(error_type, message, param_name=""):
    """ What to do for an error, None when nothing is known.

    error_type (str): name of the class of the error (PermissionError...).
    message (str): message of the error.
    param_name (str): input of the module that the error is about, if any.
    """
    text = f"{message} {param_name}".lower()
    if error_type in ("PermissionError",) or _has(
            text, "permission denied", "errno 13", "being used by another process",
            "not already open", "is not open", "make sure it is not open",
            "can not write", "cannot write", "could not write"):
        return HINT_FILE_IN_USE
    if error_type in ("UnicodeDecodeError", "UnicodeEncodeError") or _has(
            text, "codec can't", "utf-8", "utf8", "encoding"):
        return HINT_ENCODING
    if error_type == "MemoryError" or _has(text, "unable to allocate", "out of memory"):
        return HINT_MEMORY
    if _has(text, "sleep stage", "sleep_stage", "stages_file", "no stage", "hypnogram", "unscored",
            "annotation file"):
        return HINT_STAGES
    if _has(text, "channel", "montage"):
        return HINT_CHANNEL
    if error_type in ("FileNotFoundError",) or _has(
            text, "no such file", "file not found", "does not exist", "errno 2", "not found:"):
        return HINT_FILE_NOT_FOUND
    if error_type == "RuntimeError":
        return HINT_RESTART
    return None


def explain(exception):
    """ Why a module stopped and what to do: (why, hint).

    The message of a NodeException is written for the user, and so is its hint when the
    module gives one. Any other error was not expected by the module: it is named as such,
    and a hint is always given.
    """
    error_type = type(exception).__name__
    if isinstance(exception, NodeException):
        message = str(getattr(exception, "message", "") or exception).strip()
        why = strip_level_prefix(message) if message else "The module stopped without a message."
        module_hint = " ".join(str(getattr(exception, "hint", None) or "").split())
        hint = module_hint or hint_for(error_type, message, getattr(exception, "param_name", "") or "")
        return why, hint
    message = str(exception).strip()
    detail = f"{error_type}: {message}" if message else error_type
    why = f"An error that the module did not expect ({detail})."
    return why, hint_for(error_type, message) or HINT_UNEXPECTED


def short(text, length=SHORT_MESSAGE_LENGTH):
    """ A message cut to a length that a window can show. """
    text = " ".join(str(text).split())
    return text if len(text) <= length else text[:length - 1].rstrip() + "…"
