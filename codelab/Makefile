ARCH ?= gcc_ntox86_64
STEPS = step1_server step1_client step2_timer step3_inversion step4_timeout step5_resmgr
.PHONY: all clean hostcheck
all:
	mkdir -p build
	for s in $(STEPS); do qcc -V$(ARCH) -Wall -O2 -o build/$$s src/$$s.c || exit 1; done
# Syntax-only check against the *test-double* headers shipped in ../qnx/host (not QNX; catches typos only).
hostcheck:
	for s in $(STEPS); do gcc -fsyntax-only -Wall -I../qnx/host/include -pthread src/$$s.c || exit 1; done
clean:
	rm -rf build
