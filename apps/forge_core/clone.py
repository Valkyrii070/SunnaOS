"""Non-interactive Git clone for the Forge setup checklist."""
import codecs
import os
import re

from .loop import Event
from .process import Process

OUTPUT_CHARS = 6000
AUTH = re.compile(r"Authentication failed|could not read Username|terminal prompts disabled|Permission denied \(publickey|Host key verification failed|"
                  r"HTTP Basic: Access denied|returned error: 40[13]", re.I)

# Git reports a separate percentage for each phase. Reserve the last fifth for LFS and checkout.
PHASES = {
    "Receiving objects": (0, 70, "Downloading"),
    "Resolving deltas": (70, 10, "Unpacking"),
    "Filtering content": (80, 15, "Fetching the large files (Git LFS)"),
    "Updating files": (95, 5, "Writing the files"),
}
PROGRESS = re.compile(r"(Receiving objects|Resolving deltas|Filtering content|Updating files):\s+(\d{1,3})%")


class CloneProcess(Process):
    def __init__(self, loop):
        super().__init__(loop, lines=False)
        self.progress = Event()
        self.output = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.stdout_bytes.connect(self._output)

    def clone(self, url, dest):
        # The checklist has no interactive prompt. People can retry in Terminal for sign-in.
        env = os.environ.copy()
        env.update(GIT_TERMINAL_PROMPT="0", GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new")
        self.start(["git", "clone", "--progress", "--", url, str(dest)], env=env, merge_stderr=True)

    def _output(self, data):
        # Git can split a progress message across writes and updates it with carriage returns.
        text = self._decoder.decode(data)
        previous = len(self.output)
        combined = self.output + text
        self.output = combined[-OUTPUT_CHARS:]
        latest = None
        for match in PROGRESS.finditer(combined):
            if match.end() > previous:
                latest = match
        if latest:
            stage, pct = latest.groups()
            start, weight, label = PHASES[stage]
            self.progress.emit(label, start + weight * int(pct) // 100)

    def cancel(self):
        self.kill(group=True)
