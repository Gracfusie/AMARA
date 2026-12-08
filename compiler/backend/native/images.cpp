#include "compiler.hpp"
#include <iomanip>

namespace {
using Words = std::vector<uint64_t>;
using Ids = std::vector<int>;

// The historical initializer seeds MT19937 with init_by_array([abs(seed)])
// and draws randbelow(cardinality) with high-bit rejection sampling.
class LabelRandom {
    std::array<uint32_t, 624> state{};
    unsigned index = 624;
    uint32_t next() {
        if (index == 624) {
            for (unsigned i = 0; i < 624; ++i) {
                uint32_t y = (state[i] & 0x80000000u) | (state[(i + 1) % 624] & 0x7fffffffu);
                state[i] = state[(i + 397) % 624] ^ (y >> 1) ^ ((y & 1) ? 0x9908b0dfu : 0u);
            }
            index = 0;
        }
        uint32_t y = state[index++];
        y ^= y >> 11;
        y ^= (y << 7) & 0x9d2c5680u;
        y ^= (y << 15) & 0xefc60000u;
        return y ^ (y >> 18);
    }

  public:
    explicit LabelRandom(int seed) {
        state[0] = 19650218u;
        for (unsigned i = 1; i < 624; ++i)
            state[i] = 1812433253u * (state[i - 1] ^ (state[i - 1] >> 30)) + i;
        unsigned i = 1;
        auto advance = [&]() {
            if (++i == 624) {
                state[0] = state[623];
                i = 1;
            }
        };
        uint32_t key = uint32_t(std::abs(int64_t(seed)));
        for (int j = 0; j < 624; ++j) {
            state[i] = (state[i] ^ ((state[i - 1] ^ (state[i - 1] >> 30)) * 1664525u)) + key;
            advance();
        }
        for (int j = 0; j < 623; ++j) {
            state[i] = (state[i] ^ ((state[i - 1] ^ (state[i - 1] >> 30)) * 1566083941u)) - i;
            advance();
        }
        state[0] = 0x80000000u;
    }
    int label(unsigned n) {
        unsigned bits = 0;
        for (unsigned value = n; value; value >>= 1)
            ++bits;
        unsigned value;
        do {
            value = next() >> (32 - bits);
        } while (value >= n);
        return int(value);
    }
};
struct Block {
    std::vector<Ids> phases;
    Ids owned, cache;
    std::map<int, int> address;
};
struct Format {
    bool broadcast, prefix, direct, ae, compact;
    int operand_bits, global_bits;
    explicit Format(const std::string &name)
        : broadcast(name == "stream" || name == "prefix" || name == "direct"),
          prefix(name == "prefix"), direct(name == "direct"),
          ae(name == "ae-legacy" || name == "ae-compact"), compact(name == "ae-compact"),
          operand_bits(name == "legacy" || direct ? 14 : 13),
          global_bits(prefix || operand_bits == 14 ? 13 : 12) {}
    uint32_t word(int func, int address, int opcode) const {
        require(address >= 0 && address < (1 << operand_bits), "Operand does not fit instruction");
        return (func << (operand_bits + 2)) | (address << 2) | opcode;
    }
};
int words_needed(const Variable &v) {
    int count = 0;
    for (auto &f : v.factors) {
        if (f.kind == "Assign")
            count += int(f.table.size()) / v.labels * v.batches();
        else
            count += f.weighted();
    }
    return count;
}
std::vector<Block> map_units(Graph &g, const Options &opt, int phases) {
    std::vector<Block> blocks(opt.blocks);
    for (auto &b : blocks)
        b.phases.resize(phases);
    for (int i = 0; i < int(g.size()); ++i)
        blocks[g[i].block].phases[g[i].phase].push_back(i);
    auto key = [&](int id) {
        auto &v = g[id];
        return std::make_tuple(v.instructions * v.batches(), v.labels, -id);
    };
    for (auto &b : blocks) {
        std::array<int, 4> data{};
        for (auto &ids : b.phases) {
            std::sort(ids.begin(), ids.end(), [&](int x, int y) { return key(x) > key(y); });
            std::array<int, 4> cycles{};
            for (int id : ids) {
                auto &v = g[id];
                int need = words_needed(v), unit = -1;
                auto priority = [&](int u) {
                    return std::make_tuple(cycles[u], opt.capacity ? data[u] : 0, u);
                };
                for (int u = 0; u < 4; ++u) {
                    if (opt.capacity && data[u] + need > opt.capacity)
                        continue;
                    if (unit < 0 || priority(u) < priority(unit))
                        unit = u;
                }
                require(unit >= 0, "Data SRAM placement infeasible");
                cycles[unit] += v.instructions * v.batches();
                data[unit] += need;
                v.unit = unit;
                v.local = b.owned.size();
                b.address[id] = v.local;
                b.owned.push_back(id);
            }
        }
        std::set<int> remote;
        for (int i : b.owned)
            for (auto [j, w] : g[i].reads)
                if (!b.address.count(j))
                    remote.insert(j);
        b.cache = b.owned;
        for (int j : remote) {
            b.address[j] = b.cache.size();
            b.cache.push_back(j);
        }
    }
    return blocks;
}
uint16_t scalar(double value, bool additive) {
    if (!additive && value == 0)
        return 0x8000;
    return uint16_t(int64_t(std::nearbyint((additive ? value : std::log(value)) * 256.)));
}
struct Lane {
    Words program;
    std::array<Words, 2> data;
};
void encode_variable(const Graph &g, int id, const Block &block, const Format &fmt, Lane &lane) {
    auto &v = g[id];
    std::vector<int> bases;
    for (auto &f : v.factors) {
        bases.push_back(lane.data[0].size());
        if (f.weighted()) {
            for (auto &bank : lane.data)
                bank.push_back(scalar(f.weight, v.additive));
        } else if (f.kind == "Assign") {
            size_t rows = 1;
            for (int dep : f.args)
                rows *= g[dep].labels;
            require(rows * v.labels == f.table.size(), "Invalid Assign tensor shape");
            if (fmt.ae) {
                size_t stride = 1;
                for (int dep : f.args)
                    if (dep > id)
                        stride *= g[dep].labels;
                std::vector<Words> by_label(v.labels);
                for (size_t k = 0; k < f.table.size(); ++k)
                    by_label[(k / stride) % v.labels].push_back(scalar(f.table[k], v.additive));
                for (int c = 0; c < v.labels; ++c)
                    lane.data[c % 2].insert(lane.data[c % 2].end(), by_label[c].begin(),
                                            by_label[c].end());
                continue;
            }
            Ids digits(f.args.size());
            for (int candidate = 0; candidate < 2 * v.batches(); ++candidate)
                for (size_t row = 0; row < rows; ++row) {
                    uint16_t value = 0;
                    if (candidate < v.labels) {
                        size_t rem = row;
                        for (int j = int(f.args.size()) - 1; j >= 0; --j) {
                            digits[j] = rem % g[f.args[j]].labels;
                            rem /= g[f.args[j]].labels;
                        }
                        size_t index = 0, stride = 1, j = 0;
                        for (int axis : f.axes) {
                            index += stride * (axis == id ? candidate : digits.at(j++));
                            stride *= g[axis].labels;
                        }
                        value = scalar(f.table.at(index), v.additive);
                    }
                    lane.data[candidate % 2].push_back(value);
                }
        }
    }
    auto emit = [&](int func, int addr, int op) {
        lane.program.push_back(fmt.word(func, addr, op));
    };
    auto operand = [&](int func, int dep, int op) {
        auto &u = g[dep];
        bool remote = u.block != v.block;
        int addr = fmt.broadcast ? block.address.at(dep) : u.local;
        if (fmt.compact)
            addr = dep;
        else if (remote) {
            require(u.global >= 0, "Missing global label address");
            if (!fmt.broadcast)
                addr = u.global | (1 << (fmt.operand_bits - 1));
            else if (u.global >= 4096) {
                if (fmt.prefix)
                    emit(26, 1, 3);
                if (fmt.direct)
                    addr |= 8192;
            }
        }
        emit(func, addr, op);
    };
    for (int batch = 0; batch < v.batches(); ++batch) {
        for (size_t j = 0; j < v.factors.size(); ++j) {
            auto &f = v.factors[j];
            int base = bases[j];
            if (f.kind == "Assign") {
                for (int dep : f.args)
                    operand(g[dep].labels & 15, dep, 0);
                int stride = fmt.ae ? words_needed(v) : int(f.table.size() / v.labels);
                emit(16, (base + batch * stride) & ((1 << fmt.operand_bits) - 1), 1);
            } else if (f.kind == "CNF") {
                for (size_t k = 0; k < f.axes.size(); ++k) {
                    bool pos = f.bits[k] == '1';
                    if (f.axes[k] == id)
                        emit(pos ? 14 : 15, 0, 1);
                    else
                        operand(pos ? 11 : 12, f.axes[k], 1);
                }
                emit(24, 0, 3);
            } else {
                int func = f.kind == "Lin" ? 0 : f.kind == "Quad" ? 1 : f.kind == "Potts" ? 2 : 3;
                operand(func + (f.weighted() ? 4 : 0), f.args.front(), 1);
                if (f.weighted())
                    emit(17, base, 1);
            }
        }
        emit(batch + 1 < v.batches() ? 8 : v.labels % 2 ? 13 : 9, fmt.compact ? id : v.local, 3);
    }
}
struct Output : std::ofstream {
    explicit Output(const fs::path &path) {
        exceptions(std::ios::badbit | std::ios::failbit);
        open(path);
    }
};
void write_hex(const fs::path &path, const Words &words, int width, bool lower = false) {
    Output out(path);
    out << std::hex << std::setfill('0');
    if (!lower)
        out << std::uppercase;
    for (auto word : words)
        out << std::setw(width) << word << '\n';
    out.close();
}
} // namespace

void images(Graph &g, const Options &opt, const fs::path &out) {
    Format fmt(opt.profile);
    fs::create_directory(out / "hex");
    const auto hex = out / "hex";
    int phases = 0;
    for (auto &v : g)
        phases = std::max(phases, v.phase + 1);
    auto blocks = map_units(g, opt, phases);
    std::vector<bool> shared(g.size());
    std::vector<std::set<int>> uses(g.size());
    for (int i = 0; i < int(g.size()); ++i)
        for (auto &f : g[i].factors) {
            for (int j : f.args) {
                uses[j].insert(g[i].phase);
                if (g[i].block != g[j].block)
                    shared[fmt.broadcast ? j : i] = true;
            }
            if (f.kind == "CNF")
                uses[i].insert(g[i].phase);
        }
    const int limit = 1 << fmt.global_bits;
    Ids labels, next_use;
    LabelRandom rng(opt.seed);
    int global_count = 0;
    for (size_t i = 0; i < g.size(); ++i) {
        auto &v = g[i];
        if (shared[i])
            v.global = global_count++;
        if (fmt.compact)
            v.global = i;
        labels.push_back(rng.label(v.labels));
        auto next = uses[i].upper_bound(v.phase);
        next_use.push_back(uses[i].empty()         ? v.phase
                           : next == uses[i].end() ? *uses[i].begin()
                                                   : *next);
    }
    require(global_count <= limit, "Global address capacity exceeded");
    Words masks(limit), owner_phase(limit);
    std::array<Words, 16> glmem;
    std::ostringstream oracle;
    Output layout(out / "label_init.tmp");
    layout
        << "LABEL_INIT_MODE 0\nLABEL_INIT_SEED " << opt.seed
        << "\nLABEL_INIT_UNIFORM_LABEL 0\nLLMEM_SUB_MEM_NUM 4\nGLMEM_SUB_MEM_NUM 16\nVARIABLE_NUM "
        << g.size() << "\nNEW_LMEM_ENABLE " << int(fmt.broadcast || fmt.compact) << '\n';
    if (fmt.global_bits == 13) {
        layout << "GLOBAL_ADDR_EXT_EXPERIMENT 1\nGLMEM_ADDR_BITS 13\n";
        if (!fmt.prefix)
            layout << "DIRECT_ADDRESS_ISA_BITS 21\n";
    }
    for (size_t i = 0; i < g.size(); ++i) {
        auto &v = g[i];
        int gid = std::max(0, v.global);
        layout << "VAR " << i << ' ' << v.labels << ' ' << v.block << ' '
               << (fmt.compact ? int(i) : v.local) << ' ' << int(shared[i]) << ' ' << gid;
        if (fmt.broadcast || fmt.compact)
            layout << ' ' << next_use[i] << ' ' << (fmt.compact ? (gid & 4095) : gid) << " 0 0";
        layout << '\n';
        if (shared[i]) {
            auto &bank = glmem[gid % 16];
            bank.resize(gid / 16 + 1);
            bank.back() = labels[i];
            owner_phase[gid] = v.phase;
        }
        oracle << i << ' ' << labels[i] << ' ' << v.block << ' ' << v.local << ' ' << v.global
               << " 0\n";
    }
    if (fmt.broadcast)
        layout << "CACHE_PHASE_SCHEMA 2\n";
    size_t program_size = 0, factor_count = 0;
    for (auto &v : g)
        factor_count += v.factors.size();
    for (int b = 0; b < opt.blocks; ++b) {
        auto &block = blocks[b];
        std::array<Lane, 4> lanes;
        std::string suffix = "_block" + std::to_string(b);
        for (auto &ids : block.phases) {
            for (int i : ids) {
                auto &lane = lanes[g[i].unit];
                size_t start = lane.program.size();
                encode_variable(g, i, block, fmt, lane);
                program_size += lane.program.size() - start;
            }
            for (auto &lane : lanes)
                lane.program.push_back(fmt.word(10, 0, 3));
        }
        for (int u = 0; u < 4; ++u) {
            auto tag = suffix + "_unit" + std::to_string(u);
            auto &lane = lanes[u];
            require(lane.program.size() <= 16384, "Instruction SRAM capacity exceeded");
            write_hex(hex / ("instrmem" + tag + ".hex"), lane.program, (fmt.operand_bits + 10) / 4);
            for (int h = 0; h < 2; ++h)
                write_hex(hex / ("datamem" + tag + "_" + std::to_string(h) + ".hex"), lane.data[h],
                          4);
        }
        std::array<Words, 4> dtt;
        for (int i : block.owned)
            dtt[g[i].local % 4].push_back(shared[i] ? (limit | (g[i].global & (limit - 1))) : 0);
        Words reverse(limit);
        const auto &entries = fmt.broadcast ? block.cache : block.owned;
        if (fmt.broadcast)
            require(entries.size() <= 4096, "Local label capacity exceeded");
        std::array<std::ostringstream, 4> ll;
        for (int addr = 0; addr < int(entries.size()); ++addr) {
            int i = entries[addr];
            auto &v = g[i];
            bool remote = b != v.block;
            int gid = std::max(0, v.global);
            uint64_t value = labels[i];
            if (fmt.broadcast) {
                int phase = remote ? v.phase : next_use[i];
                value = (value << 30) | (uint64_t(remote) << 29) | (uint64_t(phase) << 13) |
                        ((gid & 4095) << 1);
                layout << "CACHE " << b << ' ' << addr << ' ' << i << ' ' << v.phase << '\n';
                if (remote) {
                    masks[gid] |= uint64_t(1) << b;
                    reverse[gid] = 4096 + addr;
                    oracle << i << ' ' << labels[i] << ' ' << b << ' ' << addr << ' ' << gid
                           << " 1\n";
                }
            }
            ll[addr % 4] << std::hex << (remote ? std::nouppercase : std::uppercase)
                         << std::setfill('0') << std::setw(fmt.broadcast ? 10 : 2) << value << '\n';
        }
        if (fmt.compact) {
            std::array<Words, 4> sparse;
            for (int i : block.cache) {
                auto &bank = sparse[i % 4];
                if (bank.size() <= size_t(i / 4))
                    bank.resize(i / 4 + 1);
                bank[i / 4] = (uint64_t(labels[i]) << 30) |
                              (uint64_t(shared[i] && g[i].block != b) << 29) |
                              (uint64_t(next_use[i]) << 13) | ((i & 4095) << 1);
            }
            for (int u = 0; u < 4; ++u)
                write_hex(hex / ("llmem" + suffix + "_submem" + std::to_string(u) + ".hex"),
                          sparse[u], 10);
        }
        for (int u = 0; u < 4; ++u) {
            auto tag = suffix + "_submem" + std::to_string(u) + ".hex";
            write_hex(hex / ("dttmem" + tag), dtt[u], 4);
            if (!fmt.compact) {
                Output bank(hex / ("llmem" + tag));
                bank << ll[u].str();
                bank.close();
            }
        }
        if (fmt.broadcast)
            write_hex(hex / ("mc_reverse_" + std::to_string(b) + ".hex"), reverse, 4, true);
    }
    layout.close();
    for (int u = 0; u < 16; ++u)
        write_hex(hex / ("glmem_submem" + std::to_string(u) + ".hex"), glmem[u], 2);
    if (fmt.broadcast) {
        write_hex(hex / "mc_subscribers.hex", masks, 1, true);
        write_hex(hex / "mc_owner_phase.hex", owner_phase, 4, true);
        Output file(hex / "mc_oracle.txt");
        file << oracle.str();
        file.close();
    }
    Output meta(out / "metadata.tmp");
    meta << "Total Variables: " << g.size() << "\nTotal Blocks: " << opt.blocks
         << "\nTotal Phases: " << phases << std::fixed << std::setprecision(6)
         << "\nAvg Factors Per Variable Update: " << double(factor_count) / g.size()
         << "\nAvg Instructions Per Variable Update: " << double(program_size) / g.size() << '\n';
    meta.close();
}
