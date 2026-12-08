#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <map>
#include <numeric>
#include <random>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

namespace fs = std::filesystem;
struct Factor {
    std::string kind, bits;
    double weight = 1;
    std::vector<int> axes, args;
    std::vector<double> table;
    bool weighted() const {
        return (kind == "Potts" || kind == "QUBO.Q") && std::abs(weight - 1) >= 1e-12;
    }
};
struct Variable {
    int labels = 0, instructions = 1, phase = -1, block = 0, unit = 0, local = 0, global = -1;
    bool additive = true;
    std::vector<Factor> factors;
    std::map<int, int> reads;
    std::vector<int> neighbors;
    int batches() const {
        return (labels + 1) / 2;
    }
};
using Graph = std::vector<Variable>;
struct Options {
    int blocks = 0, partition = 4, seed = 42, capacity = 0, coloring = 4;
    bool rebalance = true;
    std::string profile;
};
inline void require(bool condition, const std::string &message) {
    if (!condition)
        throw std::runtime_error(message);
}
Graph read_graph(const fs::path &);
void place(Graph &, const Options &);
void images(Graph &, const Options &, const fs::path &);
void selective_refine(std::vector<int> &, const std::vector<int> &,
                      const std::vector<std::vector<int>> &, int);
