# QNX Port Doctor 🩺

**Audit any C/C++ project for QNX 8.0 portability in seconds — then generate
the QNX build files the port needs.**

QNX Port Doctor is a host-side developer tool (Linux/macOS/Windows, Python 3
stdlib only, zero dependencies) built for the QNX Global Hackathon 2026,
*Developer Tooling & Host Tools* category. It targets **QNX 8.0 (QNX
Everywhere)**, QEMU x86_64 target, `qcc -Vgcc_ntox86_64` toolchain.

## Why

Porting a Linux daemon to QNX fails late: epoll, timerfd, systemd, /proc,
glibc-isms and drift-prone sleep loops surface one compile error at a time,
and the real-time hazards (priority inversion, unbounded allocation,
sleep-based timing) never surface at all — they just make the system miss
deadlines. Port Doctor finds both classes up front, explains the idiomatic
QNX replacement for each (native message passing, pulses, resource managers,
`devctl()`, priority-inheriting mutexes), scores readiness 0–100, and
generates the artefacts a port needs.

## Quick start

```sh
git clone https://github.com/feymarl2/qnx-port-doctor
cd qnx-port-doctor

# audit a project (try the bundled demo: a Linux daemon + its QNX port)
PYTHONPATH=src python3 -m qnx_port_doctor scan examples/demo-app

# machine-readable report + CI gate (exit 2 when blockers exist)
PYTHONPATH=src python3 -m qnx_port_doctor scan . --json --fail-on-blocker

# generate Makefile.qnx, qnx-toolchain.cmake, <name>.build, QNX-PORTING.md
PYTHONPATH=src python3 -m qnx_port_doctor generate path/to/project --name my_app
```

## What it checks

- **Blockers** — Linux-only headers/APIs: epoll, eventfd, signalfd, timerfd,
  inotify, systemd.
- **Warnings** — /proc & /sys access, `fork()`, mutexes without priority
  inheritance, glibc-isms, Linux `ioctl`, Linux `mmap` flags, allocation
  near loops.
- **Info** — sleep-based timing, threads created without visible priority.
- **QNX signals** — `<sys/neutrino.h>`, `MsgSend/MsgReceive`, `SIGEV_PULSE`,
  `slog2`, qcc/mkqnximage build files (these raise the score).
- **Artefacts** — QNX Makefile, CMake toolchain, image `.build` file,
  LICENSE, README.

Every finding carries file:line, the offending snippet, and the QNX-native
replacement. The bundled `examples/demo-app/` shows the before/after: the
Linux original scores **blocked**, the QNX port (`main_qnx.c`, pulses +
`MsgReceive` + `PTHREAD_PRIO_INHERIT`) is the idiomatic rewrite.

## Building the demo for QNX 8.0

Requires the free QNX Everywhere licence + QNX SDP 8.0
(https://qnx.software/en/developers/get-started/qnx-everywhere):

```sh
source ~/qnx800/qnxsdp-env.sh
cd examples/demo-app
make -f Makefile.qnx            # qcc -Vgcc_ntox86_64 -> sensor_daemon
mkqnximage --type=qemu --arch=x86_64 --output=sensor_daemon.img
# boot the image in QEMU, then run /bin/sensor_daemon in the QNX shell
```

## Tests

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Licence

MIT — see [LICENSE](LICENSE).
