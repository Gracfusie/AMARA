#pragma once
#include <cmath>
#include <cstdint>
#include <fstream>
#include <stdexcept>
#include <vector>
#include <string>
#include <algorithm>

#ifdef __CUDACC__
#define MC_HD __host__ __device__
#else
#define MC_HD
#endif

struct Factor { int type, start, arity, data; float weight; };
static_assert(sizeof(Factor) == 20, "packed factor ABI");
struct View {
    int n, phases;
    const int *labels, *probability, *offsets, *args, *phase_offsets, *order;
    const Factor *factors;
    const float *values;
};

MC_HD inline float conditional_score(View m, const int *state, int var, int candidate,
                                     float temperature, float sign) {
    float score = 0;
    for (int j = m.offsets[var]; j < m.offsets[var + 1]; ++j) {
        Factor f = m.factors[j];
        float value = 0;
        if (f.type == 0) {
            int index = 0, stride = 1;
            for (int k = 0; k < f.arity; ++k) {
                int v = m.args[f.start + k];
                int label = v == var ? candidate : state[v];
                index += label * stride; stride *= m.labels[v];
            }
            value = m.values[f.data + index];
        } else if (f.type == 3) {
            value = 1;
            for (int k = 0; k < f.arity; ++k) {
                int v = m.args[f.start + k];
                int label = v == var ? candidate : state[v];
                if (label != ((f.data >> k) & 1)) { value = 0; break; }
            }
        } else {
            int v0 = m.args[f.start], v1 = m.args[f.start + 1];
            int a = v0 == var ? candidate : state[v0];
            int b = v1 == var ? candidate : state[v1];
            if (f.type == 1) value = f.weight * (a != b);
            else if (f.type == 2) value = f.weight * a * b;
            else if (f.type == 4) value = a > b ? a - b : b - a;
            else value = (a - b) * (a - b);
        }
        score += value;
    }
    return m.probability[var] ? score : sign * score / temperature;
}

struct HostModel {
    int n, phases;
    std::vector<int> labels, probability, offsets, args, phase_offsets, order, initial;
    std::vector<Factor> factors;
    std::vector<float> values;
    template<class T> static void read(std::ifstream &in, std::vector<T> &v, int count) {
        if (count < 0 || count > 100000000) throw std::runtime_error("invalid array size");
        v.resize(count); in.read(reinterpret_cast<char *>(v.data()), sizeof(T) * count);
        if (!in) throw std::runtime_error("truncated packed IR");
    }
    explicit HostModel(const std::string &path) {
        std::ifstream in(path, std::ios::binary); char magic[8]; int h[5];
        in.read(magic, 8); in.read(reinterpret_cast<char *>(h), sizeof(h));
        if (!in || std::string(magic, 8) != "MCIRGPU1") throw std::runtime_error("invalid IR header");
        n = h[0]; phases = h[4];
        if (n <= 0 || phases <= 0 || phases > n) throw std::runtime_error("invalid model sizes");
        read(in, labels, n); read(in, probability, n); read(in, offsets, n + 1);
        read(in, factors, h[1]); read(in, args, h[2]); read(in, values, h[3]);
        read(in, phase_offsets, phases + 1); read(in, order, n); read(in, initial, n);
        if (in.peek() != std::char_traits<char>::eof()) throw std::runtime_error("trailing packed IR data");
        if (offsets.front() || offsets.back() != h[1] || phase_offsets.front() || phase_offsets.back() != n)
            throw std::runtime_error("invalid CSR offsets");
        if (!std::is_sorted(offsets.begin(), offsets.end()) || !std::is_sorted(phase_offsets.begin(), phase_offsets.end()))
            throw std::runtime_error("nonmonotonic offsets");
        std::vector<int> seen(n, 0), phase(n);
        for (int p = 0; p < phases; ++p) {
            if (phase_offsets[p] == phase_offsets[p + 1]) throw std::runtime_error("empty phase");
            for (int j = phase_offsets[p]; j < phase_offsets[p + 1]; ++j) {
                int v = order[j];
                if (v < 0 || v >= n || seen[v]++) throw std::runtime_error("invalid sweep order");
                phase[v] = p;
            }
        }
        for (int v = 0; v < n; ++v) {
            if (labels[v] < 1 || labels[v] > 32 || initial[v] < 0 || initial[v] >= labels[v] ||
                (probability[v] != 0 && probability[v] != 1)) throw std::runtime_error("invalid variable");
            for (int j = offsets[v]; j < offsets[v + 1]; ++j) {
                const Factor &f = factors[j];
                if (f.type < 0 || f.type > 5 || f.start < 0 || f.arity < 1 ||
                    static_cast<int64_t>(f.start) + f.arity > h[2] || !std::isfinite(f.weight))
                    throw std::runtime_error("invalid factor");
                if (probability[v] && f.type != 0) throw std::runtime_error("invalid product factor");
                if (f.type != 0 && f.type != 3 && f.arity != 2) throw std::runtime_error("invalid pairwise factor");
                if (f.type == 3 && (f.arity > 31 || f.data < 0)) throw std::runtime_error("invalid CNF mask");
                int64_t size = 1; bool host = false;
                for (int k = 0; k < f.arity; ++k) {
                    int a = args[f.start + k];
                    if (a < 0 || a >= n) throw std::runtime_error("invalid operand");
                    host |= a == v;
                    if (a != v && phase[a] == phase[v]) throw std::runtime_error("unsafe color phase");
                    if ((f.type == 2 || f.type == 3) && labels[a] != 2) throw std::runtime_error("nonbinary operand");
                    if (f.type == 0) {
                        size *= labels[a];
                        if (size > h[3]) throw std::runtime_error("invalid LUT dimensions");
                    }
                }
                if (!host) throw std::runtime_error("factor does not reference target");
                if (f.type == 0 && (f.data < 0 || static_cast<int64_t>(f.data) + size > h[3]))
                    throw std::runtime_error("invalid LUT range");
            }
        }
        for (float x : values) if (std::isnan(x) || x == INFINITY) throw std::runtime_error("invalid LUT numeric value");
    }
    View view() const { return {n, phases, labels.data(), probability.data(), offsets.data(), args.data(),
                              phase_offsets.data(), order.data(), factors.data(), values.data()}; }
};
