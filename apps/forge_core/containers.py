"""Discover, start and stop the container attached to a workspace folder."""
import huginn_container as hc
import huginn_remote as hr
from .background import background
from .process import Process
from .timer import Timer

POLL_MS = 1500


def inspect_project(root, demo=False):
    """Keep all engine queries together so a frontend can move them off-loop."""
    if not root:
        return "Open the project's folder first."
    try:
        cfg = hc.read(root)
    except ValueError as err:
        return str(err)
    eng = hc.engine()
    if not eng:
        return "Containers need Docker or Podman (the podman package is the simple one)."
    if demo:
        return cfg, eng, None, ""
    box = hc.where(eng, cfg)
    return cfg, eng, box, hc.state(box)


class Containers:
    def _init_containers(self):
        self._box, self._box_cfg, self._box_tries = None, None, 0
        self._box_poll = Timer(self.loop, POLL_MS, self._box_check, repeat=True)
        self._box_pending = None
        self._box_threaded = False
        self._box_generation = 0
        self._stopping_boxes = set()
        self.containerClosed.connect(self._clear_box)

    def _clear_box(self):
        self._box_generation += 1
        self._box = None

    def _inspect_async(self, callback):
        root, demo = self._root, self._demo
        self._box_generation += 1
        generation = self._box_generation

        def ready(result):
            if generation == self._box_generation and root == self._root:
                callback(str(result) if isinstance(result, Exception) else result)

        background(self.loop, lambda: inspect_project(root, demo), ready)

    def _place(self) -> tuple:
        """(the door, what is behind it, the folder here) when the project runs somewhere else: huginn_remote and a
        computer reached over SSH, or huginn_container and a started dev container. Else (None, None, None)."""
        remote, mount = self._remote_of()
        if remote:
            return hr, remote, mount
        if self._box and self._root and self._box.get("root") == str(self._root):
            return hc, self._box, str(self._root)
        return None, None, None

    def _box_found(self, *, threaded=False):
        self._clear_box()
        if not self._root or self._demo or not hc.engine() or not hc.find_config(self._root) or self._remote_of()[0]:
            return

        def found(result):
            if isinstance(result, tuple) and result[3] == "running":
                self._box = result[2]
                if threaded:
                    self._changed()

        if threaded:
            self._inspect_async(found)
        else:
            found(inspect_project(self._root))

    def containerOpen_async(self, callback):
        self._inspect_async(lambda result: callback(self._start_box(result, threaded=True)))

    def containerOpen(self) -> str:
        return self._start_box(inspect_project(self._root, self._demo), threaded=False)

    def _start_box(self, result, threaded):
        if isinstance(result, str):
            return result
        cfg, eng, box, now = result
        root = self._root
        if self._demo:
            self.said.emit(f"Would start the container “{cfg['title']}” with {eng}.", False)
            return ""
        if now == "running":
            self._box = box
            self._changed()
            return ""
        term = self.terminal_sender()
        if term is None:
            return "The terminal couldn't be opened, and that is where the container is started."
        status = hc.status_file(root)
        try:
            status.parent.mkdir(parents=True, exist_ok=True)
            status.unlink(missing_ok=True)
        except OSError:
            status = None
        for line in hc.start_lines(eng, cfg, exists=now == "stopped", status=status):
            term((line + "\r").encode())
        self._box_cfg, self._box_tries, self._box_status = box, 0, status
        self._box_threaded = threaded
        self._box_poll.start()
        self._changed()
        return ""

    def _box_check(self) -> None:
        box = self._box_cfg
        self._box_tries += 1
        ended = None
        try:
            status = getattr(self, "_box_status", None)
            ended = int(status.read_text().strip() or "1") if status is not None and status.is_file() else None
        except (OSError, ValueError):
            ended = 1
        if box and ended not in (None, 0):                           # the build or the start failed: say so now, not after a long wait
            self._box_poll.stop()
            self._box_cfg = None
            self._changed()
            self.said.emit("The container didn't start. The terminal shows what the engine said.", True)
            return
        if box and ended is None and self._box_tries % 4:           # (still building: the engine is asked only now and then)
            return
        if box and self._box_threaded:
            if self._box_pending is box:
                return
            self._box_pending = box

            def checked(state):
                if self._box_pending is box:
                    self._box_pending = None
                if self._box_cfg is box:
                    self._box_result(box, state)

            background(self.loop, lambda: hc.state(box), checked)
        else:
            self._box_result(box, hc.state(box) if box else "")

    def _box_result(self, box, state):
        if box and state == "running":
            self._box_poll.stop()
            self._box, self._box_cfg = box, None
            self._changed()
            self.said.emit(f"Working in the container “{box['label']}”. Run, Build and the debugger happen inside it; the terminal here is still this computer (Container: Open a Shell for one inside).", False)
        elif not box or self._box_tries > 1200:                      # (a first image can take a long while to fetch)
            self._box_poll.stop()
            self._box_cfg = None
            self._changed()

    def containerStop_async(self, remove=False):
        if self._demo:
            self._stop_box(None, remove)
            return
        if self._box or self._box_cfg or not self._root:
            self.containerStop(remove)
            return
        # Even constructing a Compose command can run a version check.
        self._inspect_async(lambda result: self._stop_box(result[2], remove) if isinstance(result, tuple) else None)

    def containerStop(self, remove: bool = False) -> None:
        """Stop the container (its files are the project's own and stay). With `remove`, it is thrown away too, so
        the next start builds it afresh."""
        box = self._box or self._box_cfg
        self._box_poll.stop()
        if box is None and self._root and hc.engine():
            try:
                box = hc.where(hc.engine(), hc.read(self._root))
            except ValueError:
                box = None
        self._stop_box(box, remove)

    def _stop_box(self, box, remove):
        self._box_generation += 1
        self._box = self._box_cfg = None
        self._changed()
        if box is None or self._demo:
            return
        if self._dbg.active:
            self._dbg.stop()
        proc = Process(self.loop, lines=False)
        self._stopping_boxes.add(proc)

        def done(code):
            self._stopping_boxes.discard(proc)
            action = "removed" if remove else "stopped"
            message = f"The container \u201c{box['label']}\u201d was {action}." if not code else "The engine couldn't stop the container."
            self.said.emit(message, code != 0)

        proc.finished.connect(done)
        try:
            proc.start(hc.stop_command(box, remove))
        except OSError:
            done(127)

    def dispose_containers(self):
        for proc in list(self._stopping_boxes):
            proc.dispose()
        self._stopping_boxes.clear()

    def containerShell(self) -> None:
        """A shell inside the container, in the terminal below."""
        term = self.terminal_sender() if self._box else None
        if term is not None:
            term((hc.shell_command(self._box) + "\r").encode())

    def _container_file(self):
        root = self._root
        path = hc.find_config(root) if root and not self._remote_of()[0] else None
        if path is None:
            return None, None
        try:
            return path, (str(path), path.stat().st_mtime_ns)
        except OSError:
            return None, None

    def container_info_async(self, callback):
        root = self._root
        path, stamp = self._container_file()
        if not path:
            self.loop.post(lambda: callback({"has": False}))
            return

        def ready(info):
            if self._container_file()[1] == stamp:
                if isinstance(info, Exception):
                    callback(info)
                else:
                    self._box_seen = stamp, info
                    callback(self._box_view(info))

        background(self.loop, lambda: describe_container(root, path), ready)

    def _box_view(self, info):
        return dict(info, running=bool(self._box and self._box.get("root") == str(self._root)), starting=self._box_poll.isActive())

    def _get_container(self):
        path, stamp = self._container_file()
        if not path:
            return {"has": False}
        if getattr(self, "_box_seen", (None,))[0] != stamp:
            self._box_seen = stamp, describe_container(self._root, path)
        return self._box_view(self._box_seen[1])


def describe_container(root, path):
    seen = {"has": True, "file": str(path), "engine": hc.engine(), "title": "", "asks": [], "problem": ""}
    try:
        cfg = hc.read(root)
        seen.update(title=cfg["title"], asks=hc.asks(cfg), workspace=cfg["workspace"], compose=cfg["kind"] == "compose", features=len(cfg["features"]))
        if cfg["kind"] == "compose" and seen["engine"] and not hc.compose_argv(seen["engine"]):
            seen["problem"] = ("This project's container is started with Docker Compose, which isn't installed for " + seen["engine"].title()
                               + (": the docker-compose-v2 package (in App Store) adds it." if seen["engine"] == "docker" else ": the podman-compose package (in App Store) adds it."))
    except ValueError as err:
        seen["problem"] = str(err)
    if not seen["engine"] and not seen["problem"]:
        seen["problem"] = "Containers need Docker or Podman. Podman is the simple one (the podman package, in App Store): it needs no background service."
    return seen
