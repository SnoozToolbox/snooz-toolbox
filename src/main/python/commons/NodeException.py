"""
@ Valorisation Recherche HSCM, Societe en Commandite – 2023
See the file LICENCE for full license details.
"""
"""
    NodeException

    NodeException are generated within the compute function of a module
    (PSGReader, FIRSignal, etc.) when there's a problem (input or runtime).

    hint (optional): what the user can do, written by the author of the module next to the
    message, where the cause is known. Snooz shows it as "What to do" in the window at the end
    of the run, the log and the file list. Without it, Snooz gives a general hint when the
    message matches a common problem (commons/error_hints.py), or none.
"""

class NodeException(Exception):
    def __init__(self, node_identifier, param_name, message, hint=None):
        super().__init__(message)
        self.node_identifier = node_identifier
        self.param_name = param_name
        self.hint = hint
