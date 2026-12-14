import copy
import gc
import traceback

from commons.error_hints import explain
from commons.NodeRuntimeException import NodeRuntimeException
from commons.run_log import RUN_DONE, RUN_PROBLEMS, RUN_STOPPED
from flowpipe import Graph
from flowpipe.ActivationState import ActivationState
from flowpipe.utilities import import_class
from Managers.LogManager import LogManager

import config

# Import Qt modules - config.py provides stubs in headless mode
from qtpy import QtCore
from qtpy.QtCore import QCoreApplication

# Set base class based on mode
if not config.HEADLESS_MODE:
    BaseClass = QtCore.QObject
else:
    BaseClass = object

DEBUG = False

# Common methods for both GUI and headless modes
class ProcessWorkerMixin:
    def _init_graph(self, graph_json):
        graph = Graph()
        master_node = None
        for node_json in graph_json["process_params"]["nodes"]:
            if node_json[ActivationState.KEY] == ActivationState.DEACTIVATED:
                continue

            node = import_class(node_json["module"], node_json["cls"])(
                    graph=None
                )
            node_json["name"] = node_json["name"] + node_json["identifier"]
            node.post_deserialize(node_json)
            node.set_pub_sub_manager(self._managers.pub_sub_manager)
            node.set_cache_manager(self._managers.cache_manager)
            node.set_log_manager(self._managers.log_manager)
            
            # Check if a master node is within the process
            if node.is_master:
                master_node = node

            graph.add_node(node)

        nodes = {n.identifier: n for n in graph.nodes}
        activated_nodes = [n for n in graph_json["process_params"]['nodes'] if n[ActivationState.KEY] != ActivationState.DEACTIVATED]

        for node in activated_nodes:
            this = nodes[node['identifier']]
            for name, input_ in node['inputs'].items():
                for identifier, plug in input_['connections'].items():
                    # Handle the case when an upstream node has been deactivated
                    if identifier in nodes:
                        upstream = nodes[identifier]
                        upstream.outputs[plug] >> this.inputs[name]

        return graph, master_node

    def _set_run_result(self, interruptions, *, passed, was_interrupted):
        """Store headless/GUI-readable outcome of the process run."""
        self.interruptions = interruptions if interruptions is not None else []
        self.passed = passed
        self.was_interrupted = was_interrupted

    def run(self):
        """ Run the process
            The graph will be evaluated once if no master node has been found.
            If a master node is found, the graph will be evaluated until the master
            node is done or until the worker received a stop command.
         """
        if DEBUG: print("Starting run()")

        # WARNING
        # ALWAYS ACTIVATED NOW : Enable garbage collection      
        #gc.enable()

        log_manager = self._managers.log_manager
        log_manager.clear()
        # The log of the run (Managers/LogManager.py): each file, each module, why a
        # file stopped. It is shown at the end of the run (ProcessManager).
        log_manager.start_run(self._graph_json)
        self._set_run_result([], passed=False, was_interrupted=False)
        is_master_done = False
        iteration_interruption = []
        master_node = None
        # Name of each module as written on its box in the process, to tell the user
        # which module stopped an iteration
        module_labels = {node.get("identifier"): node.get("module_label", "")
            for node in self._graph_json["process_params"]["nodes"]}
        try:
            # Initialize the list of interruption
            iteration = 0
            while not is_master_done and not self._should_stop:
                log_manager.start_file()
                graph, master_node = self._init_graph(self._graph_json)
                try:
                    if master_node is not None:
                        master_node.iteration_counter = iteration
                    if self._use_multithread:
                        graph.evaluate(mode="threading", max_workers=4, data_persistence=False)
                    else:
                        graph.evaluate(mode="linear", max_workers=None, data_persistence=False)
                except NodeRuntimeException as err:
                    if master_node is not None:
                        # Append to the list of interruptions and continue with the next
                        # iteration of the master node.
                        iteration_interruption.append({
                            "identifier":master_node.iteration_identifier,
                            "module":module_labels.get(err.node_identifier, ""),
                            "type":err.param_name,
                            "message":err
                        })
                        log_manager.end_file(master_node.iteration_identifier,
                                             master_node.iteration_count, err)
                    else:
                        # Useful when the pipeline does not have a master node. The
                        # window at the end of the run tells why it stopped.
                        if config.HEADLESS_MODE:
                            print(f"ERROR: {err.message}")
                            _, hint = explain(err)
                            if hint:
                                print(f"What to do: {hint}")
                        self._set_run_result(
                            iteration_interruption, passed=False, was_interrupted=True)
                        raise err
                else:
                    if master_node is not None:
                        log_manager.end_file(master_node.iteration_identifier, master_node.iteration_count)
                    else:
                        log_manager.end_file()
                # The file done is added to the log file: kept if Snooz stops
                log_manager.save()

                iteration += 1

                if master_node is None:
                    is_master_done = True
                else:
                    is_master_done = master_node.is_done

                if not is_master_done:
                    # Set the master node to dirty to compute this node first
                    # before going to the nodes downstream.
                    self.progression_update.emit(master_node.iteration_count, 
                                                    iteration)
                    # Update the UI (to make sure the event are not analyzed only after completion)
                    if not config.HEADLESS_MODE:
                        QCoreApplication.processEvents()

                outputs = {}
                for name, plug in graph.outputs.items():
                    if self._deepcopy_outputs:
                        outputs[name] = copy.deepcopy(plug.value)
                    else:
                        outputs[name] = plug.value

            passed = (not self._should_stop) and (len(iteration_interruption) == 0)
            self._set_run_result(
                iteration_interruption,
                passed=passed,
                was_interrupted=bool(self._should_stop))
            if self._should_stop:
                result = RUN_STOPPED
            else:
                result = RUN_PROBLEMS if iteration_interruption else RUN_DONE
            log_manager.end_run(result)
            # The whole log, with its summary: successful or not, the time of each file
            log_manager.save(final=True)

            if self._should_stop:
                self.interrupted.emit(outputs, iteration_interruption)
            else:
                self.finished.emit(outputs, iteration_interruption)
            if not config.HEADLESS_MODE:
                QCoreApplication.processEvents()
        except Exception as exc:
            # The run stops: a RuntimeError (a known error of Qt objects: the hint is
            # to restart Snooz), an error that a module did not expect, or the error
            # of a process without a master module.
            if DEBUG: print(f"General Exception occured {exc}")
            path = master_node.iteration_identifier if master_node is not None else None
            log_manager.end_run(RUN_STOPPED, path, exc, traceback.format_exc())
            log_manager.save(final=True)
            self._set_run_result(
                iteration_interruption, passed=False, was_interrupted=True)
            self.interrupted.emit([], iteration_interruption)

    def stop(self):
        """ Stop the worker from running iterating over the next graph """
        self._should_stop = True

# Initialize signals as class attributes based on mode
if not config.HEADLESS_MODE:
    # In Qt mode, signals are class attributes
    class ProcessWorker(BaseClass, ProcessWorkerMixin):
        """
            Worker objects runs the process inside a thread to avoid blocking the main
            thread.
        """
        finished = QtCore.Signal(list, list)
        interrupted = QtCore.Signal(list, list)
        progression_update = QtCore.Signal(int, int)
        
        def __init__(self, graph_json, deepcopy_outputs, managers, use_multithread=True):
            """ Initialize member variables """
            super(ProcessWorker, self).__init__()
            self._managers = managers
            self._deepcopy_outputs = deepcopy_outputs
            self._should_stop = False
            self._graph_json = graph_json
            self._use_multithread = use_multithread
else:
    # In headless mode, ProcessWorker doesn't inherit from QObject
    class ProcessWorker(ProcessWorkerMixin):
        """
            Worker objects runs the process inside a thread to avoid blocking the main
            thread.
        """
        
        def __init__(self, graph_json, deepcopy_outputs, managers, use_multithread=True):
            """ Initialize member variables """
            # In headless mode, signals are StubBase instances from config.py
            self.finished = QtCore.Signal()
            self.interrupted = QtCore.Signal()
            self.progression_update = QtCore.Signal()
            self._managers = managers
            self._deepcopy_outputs = deepcopy_outputs
            self._should_stop = False
            self._graph_json = graph_json
            self._use_multithread = use_multithread
