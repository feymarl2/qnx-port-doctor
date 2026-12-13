# Codelab: Port a Linux daemon to QNX 8.0 without the compile-error whack-a-mole

*Best Codelab/Tutorial entry, QNX Global Hackathon 2026. ~30 minutes.
You need: a Linux/macOS/Windows host with Python 3, and (for step 5) the free
QNX Everywhere licence + QNX SDP 8.0.*

## 1. The problem

Linux daemons lean on epoll, timerfd, systemd and /proc. None of those exist
on QNX — and the dangerous differences (priority inversion, sleep-loop drift)
don't even produce compile errors. Audit first, port second.

## 2. Audit with QNX Port Doctor (2 min)

```sh
git clone https://github.com/feymarl2/qnx-port-doctor
cd qnx-port-doctor
PYTHONPATH=src python3 -m qnx_port_doctor scan examples/demo-app
```

The demo daemon is flagged **blocked**: epoll + timerfd blockers, a mutex
without priority inheritance, /proc access, and a drift-prone `usleep` loop —
each with the QNX-native replacement spelled out.

## 3. Replace events with message passing (10 min)

QNX's native IPC is synchronous message passing. Where Linux waits on an
epoll set, QNX waits on a channel:

```c
name_attach_t *attach = name_attach(NULL, "sensor_daemon", 0);
struct _pulse pulse;
int rcvid = MsgReceive(attach->chid, &pulse, sizeof(pulse), NULL);
```

Clients `MsgSend` to the named channel; the server `MsgReply`s. No fd soup,
and priority inheritance comes free with the IPC.

## 4. Replace timerfd + usleep with a pulse timer (5 min)

```c
struct sigevent ev;
SIGEV_PULSE_INIT(&ev, attach->chid, SIGEV_PULSE_PRIO_INHERIT, PULSE_SAMPLE, 0);
timer_create(CLOCK_MONOTONIC, &ev, &timer);
```

A periodic `SIGEV_PULSE` timer delivers ticks as pulses on the same channel —
one wait point, no drift, deadline-accurate. See
`examples/demo-app/main_qnx.c` for the complete port, including the
`PTHREAD_PRIO_INHERIT` mutex.

## 5. Generate build files and boot in QEMU (10 min)

```sh
PYTHONPATH=src python3 -m qnx_port_doctor generate examples/demo-app --name sensor_daemon
source ~/qnx800/qnxsdp-env.sh
cd examples/demo-app && make -f Makefile.qnx
mkqnximage --type=qemu --arch=x86_64 --output=sensor_daemon.img
```

Boot the image in QEMU and run `/bin/sensor_daemon`: samples tick every
10 ms, pulse-driven, on the QNX 8.0 microkernel.

## 6. Gate it in CI

```sh
python3 -m qnx_port_doctor scan . --json --fail-on-blocker
```

Exit code 2 when Linux-only APIs creep back in. Your port stays a port.
