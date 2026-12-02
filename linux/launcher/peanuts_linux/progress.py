"""How far a Prepare has come, read from its log: the builder's own lines (the ones the Android app's Prepare card reads too: `progress <done> <total> <kind>`,
shader_split.py's `progress: <done>/<total>`, the importer's `<n> / <m> MiB`, `stage: <what it is doing now>`) and the step each first line of a step names."""
import re

# (step, label, share of the bar: roughly its time on the Thor)
STEPS = [('read', 'Reading the game files', 12), ('code', 'Converting the code', 12), ('capture', 'Capturing the shaders the game makes as it runs', 8),
         ('find', 'Finding the shaders', 10), ('build', 'Building the shaders', 54), ('finish', 'Finishing', 4)]

# the first line of each step (a line of an earlier step after a later one has started is the capture's second build reusing its work: the bar stays)
STARTS = [('read', re.compile(r'^probing |^importing into ')),
          ('code', re.compile(r'^\+ .*pack_android\.py |^progress \d+ \d+ code$')),
          ('capture', re.compile(r'^booting .* to capture ')),
          ('find', re.compile(r'^shaders: splitting ')),
          ('build', re.compile(r'^shaders: building the Vulkan library ')),
          ('finish', re.compile(r'^pack ready: |^shaders: .* is current \(game '))]
COUNT = re.compile(r'^progress (\d+) (\d+)(?: \S+)?$')         # pack_android.py's code step, vk_android_build.py's shaders
SPLIT = re.compile(r'^progress: (\d+)/(\d+)')                   # shader_split.py
MIB = re.compile(r'\]\s+\S+\s+(\d+) / (\d+) MiB$')              # nximport_cli's import of each file


class Progress:
    def __init__(self, capture=False):
        self.steps = [s for s in STEPS if capture or s[0] != 'capture']
        self.at = 0          # index into steps
        self.part = None     # 0..1 of the current step when its lines count it, else None
        self.stage = ''      # the builder's last "stage:" text
        self.count = ''      # "<done> of <total>" of the current step's count

    @property
    def fraction(self):
        total = sum(w for _, _, w in self.steps)
        done = sum(w for _, _, w in self.steps[:self.at]) + self.steps[self.at][2] * (self.part or 0)
        return min(1.0, done / total)

    @property
    def label(self):
        return f'Step {self.at + 1} of {len(self.steps)}: {self.steps[self.at][1]}'

    @property
    def detail(self):
        return ' · '.join(x for x in (self.stage, self.count) if x)

    def _go(self, step):
        i = next((n for n, s in enumerate(self.steps) if s[0] == step), None)
        if i is None or i < self.at:
            return False
        if i > self.at:
            self.at, self.part, self.stage, self.count = i, None, '', ''
        return True

    def line(self, s):
        """Takes one log line; returns whether what it shows changed"""
        s = s.strip()
        for step, pat in STARTS:
            if pat.search(s):
                return self._go(step)
        if s.startswith('stage: '):
            self.stage = s[7:].strip()
            return True
        m = COUNT.match(s)
        if m and self._go('code' if s.endswith(' code') else 'build'):
            return self._count(int(m[1]), int(m[2]), s.endswith(' code'))
        m = SPLIT.match(s)
        if m and self._go('find'):
            return self._count(int(m[1]), int(m[2]))
        m = MIB.search(s)
        if m and self.steps[self.at][0] == 'read':   # a count for each file the importer unpacks: shown, but not a share of the step
            self.count = f'{int(m[1]):,} of {int(m[2]):,} MB'
            return True
        return False

    def _count(self, done, total, permille=False):
        if total <= 0:
            return False
        self.part = min(1.0, done / total)
        self.count = '' if permille else f'{done:,} of {total:,}'
        return True
