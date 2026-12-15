"""Exit notification must cost no repeating timer while a language server is idle."""
import os
import signal
import sys
from pathlib import Path
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.loop_headless import HeadlessLoop
from forge_core.process import Process


def check(loop, dispose=False, fallback=False):
    child = Process(loop)
    with patch.object(loop, "every", wraps=loop.every) as every:
        child.start([sys.executable, "-c", "import signal; signal.pause()"])
        try:
            if fallback:
                every.assert_called_once()
            else:
                every.assert_not_called()
                fd = child._pidfd
                assert fd is not None and os.fstat(fd)
            if dispose:
                child.dispose()
            else:
                child.kill()
                assert loop.run_until(lambda: child.returncode is not None, 3)
            assert child.returncode == -signal.SIGKILL
            if not fallback:
                assert not Path(f"/proc/self/fd/{fd}").exists()
        finally:
            child.dispose()


loop = HeadlessLoop()
try:
    try:
        probe = os.pidfd_open(os.getpid())
    except (AttributeError, OSError):
        print("No pidfd support here, checking fallback only.")
    else:
        os.close(probe)
        check(loop)
        check(loop, dispose=True)
        print("Idle children use no repeating timers. Exit and disposal release the pidfd.")
    for error in (OSError(), AttributeError()):
        with patch.object(os, "pidfd_open", create=True, side_effect=error):
            check(loop, fallback=True)
    print("Both pidfd fallback paths reap the child.")
finally:
    loop.close()
