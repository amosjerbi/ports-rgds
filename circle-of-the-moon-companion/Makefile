CC ?= gcc
CFLAGS := -std=gnu11 -O2 -Wall -Wno-unused-function $(shell sdl2-config --cflags)
LIBS := $(shell sdl2-config --libs) -lSDL2_ttf -lm
SRCS := src/main.c src/ra_client.c
all: build/cotm-bottom build/cotm-lease
build/cotm-bottom: $(SRCS) src/cotm_data.h src/ui_common.h src/ra_client.h
	@mkdir -p build
	$(CC) $(CFLAGS) $(SRCS) -o $@ $(LIBS)
build/cotm-lease: src/cotm_lease.c
	@mkdir -p build
	$(CC) -std=gnu11 -O2 -Wall $$(pkg-config --cflags libdrm) $< -o $@ -ldrm

clean:
	rm -rf build
.PHONY: all clean
