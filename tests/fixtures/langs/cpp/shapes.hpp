#pragma once
#include <string>
#include <vector>

#ifdef __cplusplus
extern "C" {
#endif
int shapes_count(void);
#ifdef __cplusplus
}
#endif

namespace geo {

/// Base type for every drawable shape.
class Shape {
public:
    Shape();
    virtual ~Shape();
    virtual double area() const = 0;
    const std::string &label() const;
    static constexpr int kMaxSides = 12;
    explicit operator bool() const;

    struct Bounds {
        double w;
        double h;
    };
    enum Style { Solid, Dashed };
    using Points = std::vector<double>;

#if defined(GEO_DEBUG)
    void dump() const;
#endif

private:
    int id_;
    std::string label_;
    friend class Canvas;
};

template <typename T>
class Box {
public:
    T get() const;
    void set(T v) { value_ = v; }
private:
    T value_;
};

template <typename T>
T clamp(T v, T lo, T hi) { return v < lo ? lo : (v > hi ? hi : v); }

namespace detail::math {
inline double square(double x) { return x * x; }
}

}  // namespace geo

typedef unsigned int shape_id;
