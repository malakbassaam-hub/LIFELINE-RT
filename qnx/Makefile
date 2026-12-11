# LIFELINE-QNX build.
#   make qnx   cross-compile for QNX 8.0 with qcc (needs `source qnxsdp-env.sh` first)
#   make host  build against the HOST TEST DOUBLE (Linux/macOS) - for logic tests only, NOT QNX
#   make syntax  -fsyntax-only check of the resource-manager glue against the test-double headers
# QEMU x86_64 image; use gcc_ntoaarch64le for Raspberry Pi 5
ARCH    ?= gcc_ntox86_64
OUT_QNX ?= build/qnx-$(ARCH)
OUT_HOST?= build/host
COMMON   = src/llrt_util.c
SERVICES = ll_supervisor ll_governor ll_bus ll_ctl ll_selftest
CFLAGS_C = -Wall -Wextra -O2 -g -Iinclude
QNX_ABIL ?= -DLL_USE_ABILITIES
QNX_SOCK ?= -lsocket

.PHONY: qnx host syntax clean
qnx:
	mkdir -p $(OUT_QNX)
	qcc -V$(ARCH) $(CFLAGS_C) $(QNX_ABIL) -shared -fPIC -o $(OUT_QNX)/libllclient.so src/ll_client.c src/llrt_util.c $(QNX_SOCK)
	for s in ll_governor ll_bus; do \
	  qcc -V$(ARCH) $(CFLAGS_C) $(QNX_ABIL) -o $(OUT_QNX)/$$s src/$$s.c src/llrt_util.c $(QNX_SOCK) || exit 1; done
	qcc -V$(ARCH) $(CFLAGS_C) $(QNX_ABIL) -o $(OUT_QNX)/ll_supervisor src/ll_supervisor.c src/ll_client.c src/llrt_util.c $(QNX_SOCK)
	qcc -V$(ARCH) $(CFLAGS_C) $(QNX_ABIL) -o $(OUT_QNX)/ll_ctl src/ll_ctl.c src/ll_rm_core.c src/ll_client.c src/llrt_util.c $(QNX_SOCK)
	qcc -V$(ARCH) $(CFLAGS_C) $(QNX_ABIL) -o $(OUT_QNX)/ll_selftest src/ll_selftest.c src/ll_client.c src/llrt_util.c $(QNX_SOCK)
	qcc -V$(ARCH) $(CFLAGS_C) $(QNX_ABIL) -o $(OUT_QNX)/ll_rm src/ll_rm.c src/ll_rm_core.c src/ll_client.c src/llrt_util.c $(QNX_SOCK)

HOSTCC    ?= gcc
HFLAGS    = $(CFLAGS_C) -DLL_HOST_MOCK -Ihost/include -pthread
host:
	mkdir -p $(OUT_HOST)
	$(HOSTCC) $(HFLAGS) -shared -fPIC -o $(OUT_HOST)/libllclient.so src/ll_client.c src/llrt_util.c host/src/qnx_mock.c
	for s in ll_governor ll_bus; do \
	  $(HOSTCC) $(HFLAGS) -o $(OUT_HOST)/$$s src/$$s.c src/llrt_util.c host/src/qnx_mock.c || exit 1; done
	$(HOSTCC) $(HFLAGS) -o $(OUT_HOST)/ll_supervisor src/ll_supervisor.c src/ll_client.c src/llrt_util.c host/src/qnx_mock.c
	$(HOSTCC) $(HFLAGS) -o $(OUT_HOST)/ll_ctl src/ll_ctl.c src/ll_rm_core.c src/ll_client.c src/llrt_util.c host/src/qnx_mock.c
	$(HOSTCC) $(HFLAGS) -o $(OUT_HOST)/ll_selftest src/ll_selftest.c src/ll_client.c src/llrt_util.c host/src/qnx_mock.c

syntax:
	$(HOSTCC) $(HFLAGS) -fsyntax-only src/ll_rm.c

clean:
	rm -rf build
