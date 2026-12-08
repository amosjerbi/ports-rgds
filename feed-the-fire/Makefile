# Feed the Fire for Nintendo DS
#   make          -> build/feedthefire.nds
#   make assets   -> regenerate build/gen from tools/src_assets (needs Python 3 + Pillow + numpy)
#   make run      -> open it in melonDS
#   make push     -> copy it to the RG DS (ROCKNIX) roms/nds folder

TC        := toolchain
DEVKITARM ?= /opt/devkitpro/devkitARM
CC        := $(DEVKITARM)/bin/arm-none-eabi-gcc
NDSTOOL   := $(TC)/bin/ndstool
LIBNDS    := $(TC)/libnds
CALICO    := $(TC)/calico
ARM7ELF   := $(CALICO)/bin/ds7_ragdoll.elf
MELONDS   ?= $(HOME)/Desktop/rgds-github-ports/jones-fast-lane/melonDS.app
RGDS      ?= root@192.168.0.105

ARCH    := -march=armv5te -mtune=arm946e-s
CFLAGS  := $(if $(DEMO),-DDEMO=$(DEMO)) $(if $(DEMO_SEL),-DDEMO_SEL=$(DEMO_SEL)) $(if $(DEMO_PAUSE),-DDEMO_PAUSE) $(if $(DEMO_FAIRY),-DDEMO_FAIRY) $(ARCH) -marm -O2 -Wall -Wno-unused-function -ffunction-sections -fdata-sections -ffast-math \
           -D__NDS__ -DARM9 -I$(LIBNDS)/include -I$(CALICO)/include -Ibuild/gen
LDFLAGS := $(ARCH) -specs=$(CALICO)/share/ds9.specs -L$(LIBNDS)/lib -L$(CALICO)/lib -Wl,--gc-sections
LIBS    := -lnds9 -lcalico_ds9 -lm

OBJS := build/main.o build/scene_data.o

.PHONY: all assets run push clean
all: build/feedthefire.nds

build/feedthefire.nds: build/feedthefire.elf
	$(NDSTOOL) -c $@ -9 $< -7 $(ARM7ELF) -b $(CALICO)/share/nds-icon.bmp "Feed the Fire;A cosy hearth toy;Nintendo DS port"

build/feedthefire.elf: $(OBJS)
	$(CC) $(LDFLAGS) $^ $(LIBS) -o $@

assets build/gen/scene_data.c build/gen/scene_data.h: tools/convert.py
	python3 tools/convert.py

build/main.o: src/main.c build/gen/scene_data.h
	$(CC) $(CFLAGS) -c $< -o $@

build/scene_data.o: build/gen/scene_data.c build/gen/scene_data.h
	$(CC) $(CFLAGS) -c $< -o $@

run: build/feedthefire.nds
	open -n -a "$(MELONDS)" --args "$(CURDIR)/build/feedthefire.nds"

push: build/feedthefire.nds
	scp build/feedthefire.nds $(RGDS):/storage/roms/nds/feedthefire.nds

clean:
	rm -rf build/*.o build/*.elf build/*.nds
