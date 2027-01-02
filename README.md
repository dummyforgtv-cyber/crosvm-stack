<!-- stack-status:start -->

## crosvm-stack status

This branch is an automatically restacked integration of upstream crosvm plus pending feature
branches.

- Upstream base:
  [`433d0490a4`](https://chromium.googlesource.com/crosvm/crosvm/+/433d0490a4f543a59da8ed12955d125eb9007846)
  (2026-12-30 07:14 UTC)
- Last restack: 2027-01-02 03:31 UTC
- CI on master:
  [![ci](https://github.com/dummyforgtv-cyber/crosvm-stack/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/dummyforgtv-cyber/crosvm-stack/actions/workflows/ci.yml?query=branch%3Amaster)
  [![restack](https://github.com/dummyforgtv-cyber/crosvm-stack/actions/workflows/restack.yml/badge.svg?branch=master)](https://github.com/dummyforgtv-cyber/crosvm-stack/actions/workflows/restack.yml?query=branch%3Amaster)

| Feature branch                                                                                                    | Source                                                                                                                                                                                                                                                                                                                            | Stack head                                                                                                        | Commits |
| ----------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- | ------- |
| [`feature/uring-cancel`](https://github.com/dummyforgtv-cyber/crosvm-stack/tree/feature/uring-cancel)             | Gerrit [9053343](https://chromium-review.googlesource.com/c/crosvm/crosvm/+/9053343), [9053344](https://chromium-review.googlesource.com/c/crosvm/crosvm/+/9053344), [9053345](https://chromium-review.googlesource.com/c/crosvm/crosvm/+/9053345), [9053346](https://chromium-review.googlesource.com/c/crosvm/crosvm/+/9053346) | [`b4c35c4985`](https://github.com/dummyforgtv-cyber/crosvm-stack/commit/b4c35c4985b01528d05371099c0976e46e80d278) | 4       |
| [`feature/block-speed`](https://github.com/dummyforgtv-cyber/crosvm-stack/tree/feature/block-speed)               | [dgreid/crosvm `topic/block-speed`](https://github.com/dgreid/crosvm/tree/topic/block-speed)                                                                                                                                                                                                                                      | [`d4d1dcecf8`](https://github.com/dummyforgtv-cyber/crosvm-stack/commit/d4d1dcecf80188e93a4291372cbce88a6221bedf) | 5       |
| [`feature/vhost-user-hotplug`](https://github.com/dummyforgtv-cyber/crosvm-stack/tree/feature/vhost-user-hotplug) | [dgreid/crosvm `topic/vhost-user-hotplug`](https://github.com/dgreid/crosvm/tree/topic/vhost-user-hotplug)                                                                                                                                                                                                                        | [`c299a8aa8c`](https://github.com/dummyforgtv-cyber/crosvm-stack/commit/c299a8aa8c61e745578eb35d1d24102ba8bb4aff) | 18      |
| [`feature/mesa-seccomp`](https://github.com/dummyforgtv-cyber/crosvm-stack/tree/feature/mesa-seccomp)             | [dummyforgtv-cyber/crosvm `topic/mesa-seccomp`](https://github.com/dummyforgtv-cyber/crosvm/tree/topic/mesa-seccomp)                                                                                                                                                                                                              | [`7a3876d779`](https://github.com/dummyforgtv-cyber/crosvm-stack/commit/7a3876d779ff9b85399d76c503ae482668f75b71) | 2       |

To add or remove branches, see
[STACK.md](https://github.com/dummyforgtv-cyber/crosvm-stack/blob/stack-config/STACK.md) and
[stack.yaml](https://github.com/dummyforgtv-cyber/crosvm-stack/blob/stack-config/stack.yaml). The
original crosvm README follows.

<!-- stack-status:end -->

# crosvm

![crosvm logo](./logo/logo_120.png)

**The ChromeOS Virtual Machine Monitor**

[![License](https://img.shields.io/badge/License-BSD_3--Clause-blue.svg)](LICENSE)
[![Documentation](https://img.shields.io/badge/docs-crosvm.dev-blue)](https://crosvm.dev/book/)
[![Matrix](https://img.shields.io/matrix/crosvm:matrix.org)](https://matrix.to/#/#crosvm:matrix.org)

______________________________________________________________________

**crosvm** is a secure, lightweight, and performant Virtual Machine Monitor (VMM) written in Rust.
Originally developed for ChromeOS to run Linux ([Crostini](https://chromeos.dev/en/linux)) and
Android guests (ARCVM). It is now used across multiple products and platforms such as
[TerminalApp](https://cs.android.com/android/platform/superproject/main/+/main:packages/modules/Virtualization/android/TerminalApp/)
on Android, [Cuttlefish](https://github.com/google/android-cuttlefish) and Windows.

crosvm focuses on security through strong isolation and a modern, memory-safe implementation. It
leverages hardware-assisted virtualization to provide a robust execution environment for untrusted
code.

## 🌟 Core Philosophy

- **Security First**: Built with Rust's memory safety guarantees. Each virtual device can be run in
  its own sandboxed process with restricted system access.
- **Isolation**: Uses Linux namespaces, seccomp filters, and Minijail to create a multi-layered
  security boundary.
- **Performance**: Optimized for modern workloads with features like `io_uring`, `vhost`, and an
  internal async runtime (`cros_async`).
- **Portability**: Supports multiple CPU architectures and hypervisor backends.

## 🛠️ Technical Specifications

### Supported Architectures

- **x86_64**
- **aarch64**
- **riscv64**

### Supported Hypervisors

- **Linux/Android**: KVM, Gunyah (Qualcomm), GenieZone (MediaTek), Halla (Exynos).
- **Windows**: WHPX (Windows Hypervisor Platform), HAXM (Intel).

### Virtio Device Support

crosvm implements a wide range of paravirtualized devices via the **virtio** standard:

- **Network**: `virtio-net` with optional vhost and slirp backends.
- **Storage**: `virtio-block` supporting raw, qcow2, zstd, and Android sparse formats.
- **Graphics**: `virtio-gpu` with 2D and 3D acceleration (via `virglrenderer`, `gfxstream`, or
  `vulkano`).
- **Display/Input**: Integrated virtio gpu cross domain support for wayland passthrough
- **Audio**: `virtio-snd` with backends for CRAS (ChromeOS), AAudio (Android), and more.
- **File System**: `virtio-fs` and `virtio-9p`.
- **Other**: Console, RNG, Balloon, Vsock, TPM, Pmem, Video Decoder/Encoder, etc.

## 🔒 Security Architecture

crosvm is designed with a "process-per-device" model:

1. **Main Process**: Handles VM initialization and core orchestration.
1. **Device Processes**: Each virtio device can be `fork`ed into its own process.
1. **Sandboxing**: Each device process is jailed using
   **[Minijail](https://github.com/google/minijail)**:
   - **Namespaces**: VFS (pivot_root), PID, User, and Network isolation.
   - **Seccomp**: Strict BPF filters restrict syscalls to only those required by the specific
     device.
   - **Capabilities**: All unnecessary Linux capabilities are dropped.

## 📖 Documentation

- **[User Guide & Documentation](https://crosvm.dev/book/)**: Comprehensive guide for users and
  developers.
- **[Architecture Deep Dive](./ARCHITECTURE.md)**: Details on the internal design and communication
  framework.
- **[API Documentation](https://crosvm.dev/doc/crosvm/)**: Auto-generated Rust API docs, useful for
  searching internal types and functions.
- **[Source Code](https://chromium.googlesource.com/crosvm/crosvm/)**: The authoritative Chromium
  Git repository.
- **[Contributor Guide](https://crosvm.dev/book/contributing/)**: Workflow and coding standards.
  - Note that the GitHub repository is a read-only mirror. All contributions are submitted via
    [Chromium Gerrit](https://chromium-review.googlesource.com/).

## 🚀 Getting Started

The recommended way to build and develop crosvm is using the provided development container.

### Prerequisites

- **Linux**: A modern kernel (5.x+) with KVM access.
- **Podman or Docker**: Installed and configured.

### Building

Use the dev container to build a release version of crosvm:

```bash
./tools/dev_container ./tools/build_release
```

### Basic Usage

Follow this [example usage](https://crosvm.dev/book/running_crosvm/example_usage.html) to run a
simple Linux guest.

## 🤝 Community & Support

- **[Announcements](https://groups.google.com/a/chromium.org/g/crosvm-announce)**: Join to watch for
  announcements
- **[Matrix Chat](https://matrix.to/#/#crosvm:matrix.org)**: Join the `#crosvm` channel on Matrix.
- **[Issue Tracker](https://issuetracker.google.com/issues?q=status:open%20componentid:1161302)**:
  Report bugs or request features.
  - For Googlers: See [go/crosvm#filing-bugs](https://goto.google.com/crosvm#filing-bugs).
- **[Security Policy](./SECURITY.md)**: Report security vulnerabilities via the ChromeOS or Android
  VRP.
- **[Mailing List](https://groups.google.com/a/chromium.org/g/crosvm-dev)**: Developer discussions.

______________________________________________________________________

crosvm is an open-source project licensed under the [BSD-3-Clause License](LICENSE).
