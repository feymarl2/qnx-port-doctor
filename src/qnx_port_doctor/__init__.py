"""QNX Port Doctor: audit a C/C++ project for QNX 8.0 portability.

Host-side developer tool (Linux/macOS/Windows, stdlib only). It scans source
trees for Linux-only APIs, real-time hazards, and missing QNX build artefacts,
scores readiness, and can generate the QNX build files a port needs:
a qcc Makefile, a CMake toolchain file, and an mkqnximage build file.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

VERSION = "1.0.0"
SOURCE_EXTS = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"}
SKIP_DIRS = {".git", "build", "node_modules", "__pycache__", ".venv", "vendor"}

# rule_id, severity, pattern, title, qnx guidance
RULES = [
    ("linux-header", "blocker", r"#\s*include\s*<(linux/|asm/|sys/epoll\.h|sys/inotify\.h|sys/eventfd\.h|sys/signalfd\.h|sys/timerfd\.h|sys/mman\.h.*MAP_)",
     "Linux-only header", "Replace with QNX/POSIX equivalent: epoll->select/poll or QNX pulse via MsgReceive; inotify->QNX resource manager / devctl; timerfd->timer_create + SIGEV_PULSE."),
    ("epoll-api", "blocker", r"\b(epoll_create1?|epoll_ctl|epoll_wait|eventfd|signalfd|timerfd_create|inotify_init1?)\s*\(",
     "Linux event API", "QNX native message passing (MsgSend/MsgReceive/MsgReply) or pulses (MsgDeliverEvent) replace epoll/eventfd idiomatically."),
    ("systemd-api", "blocker", r"\b(sd_notify|sd_journal|systemd/)",
     "systemd dependency", "Use QNX slog2 for logging and the QNX service framework / process manager for lifecycle."),
    ("proc-sysfs", "warning", r"\"/(proc|sys)/",
     "Direct /proc or /sys access", "QNX has no Linux procfs/sysfs layout; use devctl(), sysconf(), or a resource manager namespace under /dev."),
    ("fork-exec", "warning", r"\b(fork|vfork)\s*\(",
     "fork() usage", "QNX supports fork but spawn()/posix_spawn() is preferred and cheaper on the microkernel; fork in multithreaded code is unsafe."),
    ("malloc-in-loop", "warning", r"\b(malloc|calloc|realloc|new)\b[^;]*;(?=[^}]*\b(while|for)\s*\()",
     "Possible allocation near loop", "Real-time threads should pre-allocate; unbounded allocation breaks determinism. Verify manually."),
    ("blocking-sleep", "info", r"\b(usleep|sleep|nanosleep)\s*\(",
     "Sleep-based timing", "Prefer periodic timers (timer_create, SIGEV_PULSE) with absolute deadlines (clock_nanosleep TIMER_ABSTIME) to avoid drift."),
    ("pthread-priority", "info", r"pthread_create\s*\(",
     "Thread creation without visible priority", "QNX is priority-scheduled: set SCHED_FIFO + explicit priority via pthread_attr_setschedparam, and consider adaptive partitioning."),
    ("mutex-no-pi", "warning", r"PTHREAD_MUTEX_INITIALIZER|pthread_mutex_init\s*\(",
     "Mutex without priority inheritance", "Use PTHREAD_PRIO_INHERIT mutex protocol on QNX to bound priority inversion in real-time paths."),
    ("glibc-only", "warning", r"\b(getopt_long|strdup|asprintf|getline|program_invocation_name|backtrace)\s*\(",
     "glibc-ism", "Check availability in the QNX C library; provide a small portability shim if absent."),
    ("ioctl-linux", "warning", r"\bioctl\s*\(",
     "ioctl() usage", "QNX drivers expose devctl() with _DCMD_* commands; Linux ioctl numbers do not port."),
    ("mmap-flags", "warning", r"\bMAP_POPULATE\b|\bMAP_NORESERVE\b|\bMAP_GROWSDOWN\b",
     "Linux mmap flag", "Remove Linux-only mmap flags; QNX mmap supports POSIX flags plus MAP_PHYS for device memory."),
]

QNX_SIGNALS = [
    ("qnx-header", r"#\s*include\s*<(sys/neutrino\.h|sys/dispatch\.h|sys/resmgr\.h|sys/iofunc\.h|devctl\.h|hw/)"),
    ("qnx-msgpass", r"\b(MsgSend|MsgReceive|MsgReply|MsgDeliverEvent|ChannelCreate|ConnectAttach)\s*\("),
    ("qnx-pulse", r"\bSIGEV_PULSE\b|struct\s+sigevent"),
    ("qnx-slog", r"\bslog2?\s*\("),
    ("qcc-build", r"\bqcc\b|gcc_nto(x86_64|aarch64le)|mkqnximage"),
]


@dataclass
class Finding:
    rule: str
    severity: str
    title: str
    file: str
    line: int
    snippet: str
    guidance: str


@dataclass
class Report:
    root: str
    files_scanned: int = 0
    lines_scanned: int = 0
    findings: list = field(default_factory=list)
    qnx_signals: list = field(default_factory=list)
    artefacts: dict = field(default_factory=dict)
    score: int = 100
    verdict: str = "ready"

    def to_dict(self):
        d = asdict(self)
        return d


def iter_sources(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if p.suffix.lower() in SOURCE_EXTS:
                yield p


def scan(root: Path) -> Report:
    rep = Report(root=str(root))
    compiled = [(rid, sev, re.compile(pat), title, guide) for rid, sev, pat, title, guide in RULES]
    signals = [(name, re.compile(pat)) for name, pat in QNX_SIGNALS]
    seen_signals = set()
    for path in iter_sources(root):
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        rep.files_scanned += 1
        rel = str(path.relative_to(root))
        for lineno, line in enumerate(text.splitlines(), 1):
            rep.lines_scanned += 1
            for rid, sev, pat, title, guide in compiled:
                if pat.search(line):
                    rep.findings.append(Finding(rid, sev, title, rel, lineno,
                                                line.strip()[:160], guide))
            for name, pat in signals:
                if name not in seen_signals and pat.search(line):
                    seen_signals.add(name)
                    rep.qnx_signals.append(name)
    # build artefacts
    names = {p.name for p in root.rglob("*") if p.is_file() and ".git" not in p.parts}
    rep.artefacts = {
        "qnx_makefile": any("qnx" in n.lower() and "make" in n.lower() for n in names),
        "cmake_toolchain": any("toolchain" in n.lower() and n.endswith(".cmake") for n in names),
        "image_build": any(n.endswith(".build") for n in names),
        "license": any(n.upper().startswith(("LICENSE", "LICENCE", "COPYING")) for n in names),
        "readme": any(n.upper().startswith("README") for n in names),
    }
    weights = {"blocker": 15, "warning": 5, "info": 1}
    score = 100
    for f in rep.findings:
        score -= weights[f.severity]
    score += 4 * len(rep.qnx_signals)
    score += 3 * sum(1 for v in rep.artefacts.values() if v)
    rep.score = max(0, min(100, score))
    blockers = sum(1 for f in rep.findings if f.severity == "blocker")
    rep.verdict = "blocked" if blockers else ("needs-work" if rep.score < 80 else "ready")
    return rep


def render_text(rep: Report) -> str:
    out = []
    out.append(f"QNX Port Doctor {VERSION} — {rep.root}")
    out.append(f"files={rep.files_scanned} lines={rep.lines_scanned} "
               f"score={rep.score}/100 verdict={rep.verdict}")
    out.append(f"QNX signals: {', '.join(rep.qnx_signals) or 'none'}")
    out.append("Artefacts: " + ", ".join(f"{k}={'yes' if v else 'no'}"
                                          for k, v in rep.artefacts.items()))
    if not rep.findings:
        out.append("No portability findings. 🎉")
    for sev in ("blocker", "warning", "info"):
        items = [f for f in rep.findings if f.severity == sev]
        if not items:
            continue
        out.append(f"\n[{sev.upper()}] {len(items)}")
        for f in items:
            out.append(f"  {f.file}:{f.line} {f.title} ({f.rule})")
            out.append(f"    {f.snippet}")
            out.append(f"    -> {f.guidance}")
    return "\n".join(out)


MAKEFILE = """# Generated by QNX Port Doctor — QNX SDP 8.0, target QEMU x86_64
# Build:  source ~/qnx800/qnxsdp-env.sh && make -f Makefile.qnx
TARGET   := {name}
CPU      ?= x86_64
QCC      := qcc -Vgcc_nto$(CPU)
CFLAGS   := -O2 -Wall -Wextra -D_QNX_SOURCE
LDFLAGS  := -lm
SRCS     := $(wildcard src/*.c) $(wildcard *.c)
OBJS     := $(SRCS:.c=.o)

all: $(TARGET)
$(TARGET): $(OBJS)
\t$(QCC) $(OBJS) -o $@ $(LDFLAGS)
%.o: %.c
\t$(QCC) $(CFLAGS) -c $< -o $@
clean:
\trm -f $(OBJS) $(TARGET)
.PHONY: all clean
"""

TOOLCHAIN = """# Generated by QNX Port Doctor — CMake toolchain for QNX SDP 8.0
set(CMAKE_SYSTEM_NAME QNX)
set(CMAKE_SYSTEM_PROCESSOR x86_64)
if(NOT DEFINED ENV{{QNX_HOST}})
  message(FATAL_ERROR "Source qnxsdp-env.sh first (QNX_HOST/QNX_TARGET unset)")
endif()
set(CMAKE_C_COMPILER   qcc)
set(CMAKE_CXX_COMPILER q++)
set(CMAKE_C_COMPILER_TARGET   gcc_ntox86_64)
set(CMAKE_CXX_COMPILER_TARGET gcc_ntox86_64_gpp)
set(CMAKE_FIND_ROOT_PATH $ENV{{QNX_TARGET}}/x86_64 $ENV{{QNX_TARGET}})
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
"""

IMAGE_BUILD = """# Generated by QNX Port Doctor — mkqnximage build file (QEMU x86_64)
# Build: mkqnximage --type=qemu --arch=x86_64 --output={name}.img
# Then boot the image in QEMU and run /bin/{name} from the QNX shell.
[image]
type = qemu
arch = x86_64

[files]
/bin/{name} = ./{name}
"""

CHECKLIST = """# QNX 8.0 porting checklist — {name}

Generated by QNX Port Doctor. Work top-down; re-run `qnx-port-doctor scan .`
after each fix and watch the score.

- [ ] Install QNX SDP 8.0 (free QNX Everywhere licence, qnx.com/getqnx)
- [ ] `source ~/qnx800/qnxsdp-env.sh` and verify `qcc -V`
- [ ] Build with `make -f Makefile.qnx` (or CMake + qnx-toolchain.cmake)
- [ ] Clear every BLOCKER finding (Linux-only APIs -> QNX message passing/pulses)
- [ ] Set explicit SCHED_FIFO priorities for real-time threads
- [ ] Switch shared mutexes to PTHREAD_PRIO_INHERIT
- [ ] Replace sleep loops with periodic SIGEV_PULSE timers
- [ ] Build a QEMU image with mkqnximage and boot it
- [ ] Measure worst-case latency on target (tracelogger), not just average
- [ ] Add LICENSE + README with QNX version, target, and toolchain
"""


def generate(root: Path, name: str) -> list[Path]:
    written = []
    files = {
        "Makefile.qnx": MAKEFILE.format(name=name),
        "qnx-toolchain.cmake": TOOLCHAIN,
        f"{name}.build": IMAGE_BUILD.format(name=name),
        "QNX-PORTING.md": CHECKLIST.format(name=name),
    }
    for fname, content in files.items():
        dest = root / fname
        if dest.exists():
            continue
        dest.write_text(content)
        written.append(dest)
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="qnx-port-doctor",
                                 description="Audit a C/C++ project for QNX 8.0 portability.")
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="scan a source tree")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument("--json", action="store_true")
    s.add_argument("--fail-on-blocker", action="store_true",
                   help="exit 2 when blockers exist (CI gate)")
    g = sub.add_parser("generate", help="generate QNX build artefacts")
    g.add_argument("path", nargs="?", default=".")
    g.add_argument("--name", default=None, help="binary name (default: folder name)")
    args = ap.parse_args(argv)
    root = Path(args.path).resolve()
    if not root.is_dir():
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 1
    if args.cmd == "scan":
        rep = scan(root)
        print(json.dumps(rep.to_dict(), indent=2) if args.json else render_text(rep))
        if args.fail_on_blocker and any(f.severity == "blocker" for f in rep.findings):
            return 2
        return 0
    name = args.name or root.name.replace("-", "_")
    written = generate(root, name)
    for p in written:
        print(f"wrote {p}")
    if not written:
        print("nothing to do: artefacts already exist")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
