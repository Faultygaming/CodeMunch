APP ?= viewer
OBJS = main.o draw.o

$(APP): $(OBJS)
	$(CC) -o $@ $^

# Objects and the dependency files next to them.
main.o draw.o: common.h
	$(CC) -c $<

ifneq ($(MAKECMDGOALS),clean)
-include deps.mk
DEPS_LOADED = 1
endif

distclean:
	rm -f $(APP) $(OBJS)
