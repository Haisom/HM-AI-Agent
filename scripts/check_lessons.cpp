// Compile this fixed fixture with devkitPPC -std=c++14 -fsyntax-only.
// DOL concepts from morluto/rea. See third_party/rea/README.md and LICENSE.
// The compiler never receives a lesson file, project input or model output.
static_assert(sizeof(unsigned) == 4 && ~0u == 0xffffffffu, "Expected 32-bit unsigned");

constexpr unsigned read_be32(const unsigned char* p) {
    return (unsigned(p[0]) << 24) | (unsigned(p[1]) << 16) |
           (unsigned(p[2]) << 8) | unsigned(p[3]);
}

constexpr bool fits(unsigned offset, unsigned length, unsigned size) {
    return offset <= size && length <= size - offset;
}

constexpr bool map_byte(unsigned address, unsigned base, unsigned size,
                        unsigned start, unsigned& offset) {
    if (address < base || address - base >= size) return false;
    const unsigned delta = address - base;
    if (delta > ~0u - start) return false;
    offset = start + delta;
    return true;
}

constexpr unsigned first_match(const int* a, unsigned n, int x) {
    unsigned lo = 0, hi = n;
    while (lo < hi) {
        const unsigned mid = lo + (hi - lo) / 2;
        if (a[mid] < x) lo = mid + 1;
        else hi = mid;
    }
    return lo < n && a[lo] == x ? lo : n;
}

constexpr unsigned char header[] = {0, 0x80, 0x12, 0x34, 0x56};
static_assert(read_be32(header + 1) == 0x80123456u, "Unaligned big-endian word");
static_assert(fits(12, 0, 12) && fits(2, 10, 12), "End boundary");
static_assert(!fits(13, 0, 12) && !fits(2, ~0u, 12), "Reject overflow");

constexpr bool check_mapping() {
    unsigned out = 9;
    return !map_byte(99, 100, 4, 8, out) && out == 9
        && map_byte(100, 100, 4, 8, out) && out == 8
        && map_byte(103, 100, 4, 8, out) && out == 11
        && !map_byte(104, 100, 4, 8, out) && out == 11
        && !map_byte(100, 100, 0, 8, out)
        && !map_byte(101, 100, 4, ~0u, out) && out == 11;
}
static_assert(check_mapping(), "Mapping boundaries");
constexpr int values[] = {1, 1, 1, 3};
static_assert(first_match(values, 4, 1) == 0, "First duplicate");
static_assert(first_match(values, 4, 2) == 4, "Missing item");
static_assert(first_match(values, 4, 3) == 3, "Final item");
static_assert(first_match(nullptr, 0, 0) == 0, "Empty array");
