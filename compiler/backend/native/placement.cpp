#include "compiler.hpp"
#include <metis.h>
#include <queue>

using Counts = std::vector<int>;
using Matrix = std::vector<Counts>;

static Counts indices(int n) {
    Counts ids(n);
    std::iota(ids.begin(), ids.end(), 0);
    return ids;
}
static bool legal(const Graph &g, int id, int phase) {
    for (int other : g[id].neighbors)
        if (g[other].phase == phase)
            return false;
    return true;
}
static int dsatur(Graph &g) {
    using Entry = std::tuple<int, int, int>;
    std::priority_queue<Entry> heap;
    std::vector<std::set<int>> seen(g.size());
    for (int id : indices(g.size()))
        heap.emplace(0, g[id].reads.size(), -id);
    int phases = 0;
    while (!heap.empty()) {
        auto [saturation, degree, negid] = heap.top();
        heap.pop();
        int id = -negid;
        if (g[id].phase >= 0 || int(seen[id].size()) != saturation)
            continue;
        int color = 0;
        while (seen[id].count(color))
            ++color;
        g[id].phase = color;
        phases = std::max(phases, color + 1);
        for (auto [other, count] : g[id].reads)
            if (g[other].phase < 0 && seen[other].insert(color).second)
                heap.emplace(seen[other].size(), g[other].reads.size(), -other);
    }
    return phases;
}
static void partition(Graph &g, int blocks, int phases, bool balanced) {
    if (balanced) {
        std::mt19937 rng(233);
        for (int c : indices(phases)) {
            Counts load(blocks);
            for (auto &v : g)
                if (v.phase == c) {
                    int least = *std::min_element(load.begin(), load.end());
                    Counts candidates;
                    for (int b : indices(blocks))
                        if (load[b] == least)
                            candidates.push_back(b);
                    unsigned range = candidates.size(), pick = 0;
                    if (range > 1) {
                        uint64_t x;
                        do {
                            x = uint64_t(rng()) * range;
                        } while (uint32_t(x) < (0u - range) % range);
                        pick = x >> 32;
                    }
                    v.block = candidates[pick];
                    load[v.block] += v.instructions;
                }
        }
        return;
    }
    if (blocks == 1)
        return;
    std::vector<idx_t> offsets{0}, adj, edges, weights, parts(g.size());
    for (int i : indices(g.size())) {
        for (int j : g[i].neighbors) {
            auto weight = [](const Variable &v, int u) {
                auto it = v.reads.find(u);
                return it == v.reads.end() ? 0 : it->second;
            };
            adj.push_back(j);
            edges.push_back(weight(g[i], j) + weight(g[j], i));
        }
        offsets.push_back(adj.size());
        weights.push_back(g[i].instructions);
    }
    idx_t opts[METIS_NOPTIONS], n = g.size(), constraints = 1, k = blocks, cut = 0;
    METIS_SetDefaultOptions(opts);
    opts[METIS_OPTION_SEED] = 233;
    opts[METIS_OPTION_CONTIG] = 1;
    auto split = k <= 8 ? METIS_PartGraphRecursive : METIS_PartGraphKway;
    int rc = split(&n, &constraints, offsets.data(), adj.data(), weights.data(), nullptr,
                   edges.data(), &k, nullptr, nullptr, opts, &cut, parts.data());

    require(rc == METIS_OK, "METIS partition failed");
    for (int i : indices(n))
        g[i].block = parts[i];
}

static void rebalance(Graph &g, int blocks, int phases) {
    Matrix load(blocks, Counts(phases));
    Counts totals(phases);
    std::vector<std::vector<std::set<std::pair<int, int>>>> buckets(
        blocks, std::vector<std::set<std::pair<int, int>>>(phases));
    for (int i : indices(g.size())) {
        auto &v = g[i];
        load[v.block][v.phase] += v.instructions;
        totals[v.phase] += v.instructions;
        buckets[v.block][v.phase].emplace(-v.instructions, i);
    }
    for (int pass = 0; pass < 10; ++pass) {
        bool changed = false;
        for (int b : indices(blocks)) {
            auto excess = [&](int c) { return load[b][c] - double(totals[c]) / blocks; };
            auto order = indices(phases);
            auto key = [&](int c) { return std::make_pair(excess(c), load[b][c]); };
            std::stable_sort(order.begin(), order.end(),
                             [&](int x, int y) { return key(x) > key(y); });
            for (int old : order) {
                if (excess(old) <= 0)
                    continue;
                auto targets = indices(phases);
                std::stable_sort(targets.begin(), targets.end(),
                                 [&](int x, int y) { return key(x) < key(y); });
                int dest = -1, vertex = -1;
                for (auto [neg, id] : buckets[b][old]) {
                    for (int c : targets)
                        if (c != old && legal(g, id, c)) {
                            int w = -neg;
                            if (std::abs(excess(old) - w) + std::abs(excess(c) + w) <
                                std::abs(excess(old)) + std::abs(excess(c))) {
                                dest = c;
                                vertex = id;
                                break;
                            }
                        }
                    if (dest >= 0)
                        break;
                }
                if (dest >= 0) {
                    auto &v = g[vertex];
                    auto item = std::make_pair(-v.instructions, vertex);
                    buckets[b][old].erase(item);
                    buckets[b][dest].insert(item);
                    load[b][old] -= v.instructions;
                    load[b][dest] += v.instructions;
                    v.phase = dest;
                    changed = true;
                }
            }
        }
        if (!changed)
            break;
    }
}
static void balance_colors(Graph &g, int blocks, int phases) {
    Matrix load(phases, Counts(blocks));
    Counts total(phases);
    std::vector<int64_t> squared(phases);
    for (auto &v : g) {
        auto previous = load[v.phase][v.block];
        squared[v.phase] += int64_t(v.instructions) * (2L * previous + v.instructions);
        load[v.phase][v.block] += v.instructions;
        total[v.phase] += v.instructions;
    }
    for (int pass = 0; pass < 3; ++pass) {
        Counts saturation(g.size()), order = indices(g.size());
        for (int id : order) {
            std::set<int> used;
            for (int n : g[id].neighbors)
                used.insert(g[n].phase);
            saturation[id] = used.size();
        }
        auto key = [&](int i) { return std::make_pair(saturation[i], g[i].reads.size()); };
        std::stable_sort(order.begin(), order.end(), [&](int x, int y) { return key(x) > key(y); });
        bool changed = false;
        for (int id : order) {
            auto &v = g[id];
            int old = v.phase, dest = old, w = v.instructions;
            // Preserve the reference operation order, including ties rounded in binary64
            // for automatically estimated, non-power-of-two partition counts.
            auto sse = [&](int c, int change) {
                int64_t sum_squares =
                    squared[c] + int64_t(change) * (2L * load[c][v.block] + change);
                double sum = total[c] + change;
                return double(sum_squares) - sum * sum / blocks;
            };
            double best = 0;
            for (int c : indices(phases))
                if (c != old && legal(g, id, c)) {
                    double delta = (sse(old, -w) + sse(c, w)) - (sse(old, 0) + sse(c, 0));
                    if (delta < best) {
                        best = delta;
                        dest = c;
                    }
                }
            if (dest != old) {
                squared[old] -= int64_t(w) * (2L * load[old][v.block] - w);
                squared[dest] += int64_t(w) * (2L * load[dest][v.block] + w);
                load[old][v.block] -= w;
                load[dest][v.block] += w;
                total[old] -= w;
                total[dest] += w;
                v.phase = dest;
                changed = true;
            }
        }
        if (!changed)
            break;
    }
}

struct Phase {
    explicit Phase(int blocks) : jobs(blocks), compute(blocks), rx(blocks) {}
    std::vector<std::multiset<int, std::greater<int>>> jobs;
    Counts compute, rx;
    std::pair<long, long> score() const {
        long peak = 0, square = 0;
        for (size_t b = 0; b < rx.size(); ++b) {
            long x = std::max(compute[b], rx[b]);
            peak = std::max(peak, x);
            square += x * x;
        }
        return {peak, square};
    }
    void change(const Variable &v, const std::set<int> &subscribers, bool add) {
        auto &cell = jobs[v.block];
        int weight = v.instructions * v.batches();
        if (add)
            cell.insert(weight);
        else
            cell.erase(cell.find(weight));
        std::array<int, 4> lanes{};
        for (int w : cell)
            *std::min_element(lanes.begin(), lanes.end()) += w;
        compute[v.block] = *std::max_element(lanes.begin(), lanes.end());
        for (int b : subscribers)
            rx[b] += add ? 1 : -1;
    }
};
static void balance_peaks(Graph &g, int blocks, int count) {
    std::vector<Phase> phases(count, Phase(blocks));
    std::vector<std::set<int>> subscribers(g.size());
    for (auto &v : g)
        for (auto [n, w] : v.reads)
            if (v.block != g[n].block)
                subscribers[n].insert(v.block);
    auto order = indices(g.size());
    for (int id : order)
        phases[g[id].phase].change(g[id], subscribers[id], true);
    long cpu = 0, rx = 0;
    for (auto &p : phases) {
        cpu += *std::max_element(p.compute.begin(), p.compute.end());
        rx += *std::max_element(p.rx.begin(), p.rx.end());
    }
    if (rx <= cpu)
        return;
    auto weight = [&](int i) { return g[i].instructions * g[i].batches(); };
    std::stable_sort(order.begin(), order.end(),
                     [&](int i, int j) { return weight(i) > weight(j); });
    for (int pass = 0; pass < 3; ++pass) {
        bool changed = false;
        for (int i : order) {
            auto &v = g[i];
            int old = v.phase, dest = old;
            auto before = phases[old].score();
            phases[old].change(v, subscribers[i], false);
            auto reduced = phases[old].score();
            std::pair<long, long> best{};
            for (int c : indices(count))
                if (c != old && legal(g, i, c)) {
                    auto original = phases[c].score();
                    phases[c].change(v, subscribers[i], true);
                    auto added = phases[c].score();
                    phases[c].change(v, subscribers[i], false);
                    auto delta = std::make_pair(
                        reduced.first + added.first - before.first - original.first,
                        reduced.second + added.second - before.second - original.second);
                    if (delta < best) {
                        best = delta;
                        dest = c;
                    }
                }
            phases[dest].change(v, subscribers[i], true);
            v.phase = dest;
            changed |= dest != old;
        }
        if (!changed)
            break;
    }
}
void place(Graph &g, const Options &o) {
    int phases = dsatur(g);
    partition(g, o.blocks, phases, o.partition == 1);
    int used = 0;
    for (auto &v : g)
        used = std::max(used, v.block + 1);
    if (o.partition == 4 && o.rebalance)
        rebalance(g, used, phases);
    if (o.coloring == 2)
        return;
    balance_colors(g, used, phases);
    if (phases < 2)
        return;
    balance_peaks(g, used, phases);
    Counts colors, owners;
    Matrix neighbors;
    for (auto &v : g) {
        colors.push_back(v.phase);
        owners.push_back(v.block);
        neighbors.push_back(v.neighbors);
    }
    selective_refine(colors, owners, neighbors, o.blocks);
    for (int i : indices(g.size()))
        g[i].phase = colors[i];
}
