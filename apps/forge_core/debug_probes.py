"""Off-loop forms of the blocking adapter checks used by launch and attach.

The window still asks synchronously. A frontend that cannot wait passes only the
probe inputs to the worker, then starts its session on the loop in the callback.
"""
from copy import deepcopy
from functools import partial

import huginn_debug as hd
import huginn_remote as hr

from .background import background


def remote_probe(door, where, tool):
    command = "command -v gdb >/dev/null" if tool == "gdb" else "python3 -c 'import debugpy'"
    return door.probe(where, command)


def remote_probe_async(loop, door, where, tool, callback):
    background(loop, partial(remote_probe, door, deepcopy(where), tool), callback)


def remote_home_async(loop, where, callback):
    background(loop, partial(hr.probe, deepcopy(where), "pwd"), callback)


def adapter_for_async(loop, *args, callback, **kwargs):
    background(loop, partial(hd.adapter_for, *args, **kwargs), callback)


def has_debugpy_async(loop, python, callback):
    background(loop, partial(hd.has_debugpy, python), callback)


def native_for_async(loop, *args, callback, **kwargs):
    background(loop, partial(hd.native_for, *deepcopy(args), **deepcopy(kwargs)), callback)


def attach_for_async(loop, *args, callback, **kwargs):
    background(loop, partial(hd.attach_for, *deepcopy(args), **deepcopy(kwargs)), callback)


def unreal_for_async(loop, *args, callback, **kwargs):
    background(loop, partial(hd.unreal_for, *args, **kwargs), callback)


def godot_for_async(loop, *args, callback, **kwargs):
    background(loop, partial(hd.godot_for, *args, **kwargs), callback)
