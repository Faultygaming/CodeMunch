CC := cc
CFLAGS ?= -O2
OBJS = main.o util.o
export PREFIX ?= /usr/local

ifeq ($(OS),Windows_NT)
EXE = .exe
else
EXE =
endif

define USAGE
make [all|install|clean]
endef

include config.mk
-include $(OBJS:.o=.d)

# Default target.
all: demo$(EXE)

demo$(EXE): $(OBJS)
	$(CC) -o $@ $^

%.o: %.c
	$(CC) $(CFLAGS) -c $<

.PHONY: all clean install

install: demo
	install -m 755 demo $(PREFIX)/bin

check lint: demo
	./demo --self-test

clean:
	rm -f demo $(OBJS)
