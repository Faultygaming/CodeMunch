#include "shapes.hpp"

namespace {
int next_id = 0;
const char *const kUnnamed = "unnamed";
int bump() { return ++next_id; }
}  // namespace

namespace geo {

Shape::Shape() : id_(bump()) {}

Shape::~Shape() = default;

// Label text, or a fixed name.
const std::string &Shape::label() const { return label_; }

Shape::operator bool() const { return id_ != 0; }

template <typename T>
T Box<T>::get() const { return value_; }

double total_area(const std::vector<Shape *> &shapes)
{
    double sum = 0;
    for (auto *s : shapes) sum += s->area();
    return sum;
}

bool operator==(const Shape &a, const Shape &b) { return &a == &b; }

}  // namespace geo

extern "C" int shapes_count(void) { return next_id; }

#if defined(_WIN32)
static int platform_tag() { return 1; }
#elif defined(__APPLE__)
static int platform_tag() { return 2; }
#else
static int platform_tag() { return 3; }
#endif

int &counter_ref() { static int c = 0; return c; }

template <>
int geo::clamp<int>(int v, int lo, int hi) { return v; }

void geo::detail::math::reset() {}
