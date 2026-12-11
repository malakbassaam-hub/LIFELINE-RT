VirtualBox lifeline VM evidence, 2026-12-10.
The VM booted from disk and stopped at:
  QNX v1.2d Boot Loader: qnx_sdp.ifs ...
It stayed there for hours; SSH to 192.168.56.100:22 was refused.
VirtualBox 7.2.8, NIC host-only virtio. The VM was powered off to free host RAM/CPU.
The working QNX 8.0 target is the existing QEMU multiboot instance, which is used for
the live telemetry, fault recovery and browser acceptance.
