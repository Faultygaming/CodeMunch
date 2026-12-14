package org.example.store;

import java.util.List;
import java.util.Map;
import static java.util.Objects.requireNonNull;
import java.util.function.*;

/**
 * Tracks items on shelves.
 */
@SuppressWarnings("unused")
public class Inventory implements Comparable<Inventory> {
    public static final int MAX_ITEMS = 500;
    private int count;

    /** Empty inventory. */
    public Inventory() {
        this.count = 0;
    }

    public Inventory(int count) {
        this.count = count;
    }

    /** Number of items. */
    public int size() {
        return count;
    }

    public int size(String shelf) {
        return requireNonNull(shelf).length();
    }

    @Override
    public int compareTo(Inventory other) {
        return Integer.compare(count, other.count);
    }

    static class Shelf {
        void stack() {}

        class Slot {
            int depth() { return 1; }
        }
    }

    interface Listener {
        int PRIORITY = 3;

        void changed(int delta);

        default void reset() {}
    }

    enum Mode {
        OPEN, CLOSED;

        boolean isOpen() {
            return this == OPEN;
        }
    }

    record Entry(String name, int qty) {
        Entry {
            requireNonNull(name);
        }

        int total() {
            return qty;
        }
    }

    @interface Audited {
        String reason() default "";
    }
}

interface Pricing {
    double price(List<String> items, Map<String, Double> table);
}
