#include "compiler.hpp"
#include <iostream>

Graph read_graph(const fs::path &path) {
    std::ifstream input(path);
    require(input.good(), "Cannot open GGIR: " + path.string());
    Graph graph;
    std::string line;
    while (std::getline(input, line)) {
        std::istringstream in(line);
        std::string token;
        if (!(in >> token))
            continue;
        if (token.rfind("VP(", 0) == 0) {
            require(std::stoi(token.substr(3)) == int(graph.size()), "Non-consecutive variable ID");
            graph.emplace_back();
            auto &v = graph.back();
            std::string mode;
            require(bool(in >> v.labels >> mode) && v.labels > 0 && (mode == "+" || mode == "*"),
                    "Invalid variable");
            v.additive = mode == "+";
            continue;
        }
        require(!graph.empty(), "Expected variable header");
        auto &v = graph.back();
        int host = graph.size() - 1;
        int arity = std::stoi(token);
        require(arity > 0, "Invalid factor arity");
        Factor f;
        require(bool(in >> token), "Missing factor");
        auto pos = token.find('(');
        f.kind = token.substr(0, pos);
        if (pos != std::string::npos) {
            std::string param = token.substr(pos + 1, token.size() - pos - 2);
            if (f.kind == "CNF")
                f.bits = param;
            else
                f.weight = std::stod(param);
        }
        for (int i = 0; i < arity; ++i) {
            require(bool(in >> token), "Missing factor operand");
            int id = token == "$" ? host : std::stoi(token);
            require(id >= 0, "Negative variable ID");
            f.axes.push_back(id);
            if (token != "$") {
                f.args.push_back(id);
                ++v.reads[id];
            }
        }
        if (f.kind == "Assign") {
            require(bool(std::getline(input, line)), "Missing inline tensor");
            std::istringstream data(line);
            data >> token;
            require(token.rfind("-D(", 0) == 0, "Missing tensor size");
            int count = std::stoi(token.substr(3));
            for (double value; data >> value;)
                f.table.push_back(value);
            require(int(f.table.size()) == count, "Tensor size mismatch");
            v.instructions += 1 + f.args.size();
        } else if (f.kind == "CNF") {
            require(int(f.bits.size()) == arity &&
                        f.bits.find_first_not_of("01") == std::string::npos,
                    "Invalid CNF bits");
            v.instructions += arity + 1;
        } else {
            require(
                (f.kind == "Potts" || f.kind == "QUBO.Q" || f.kind == "Quad" || f.kind == "Lin") &&
                    f.args.size() == 1,
                "Unsupported GGIR factor: " + f.kind);
            v.instructions += 1 + f.weighted();
        }
        v.factors.push_back(std::move(f));
    }
    require(!graph.empty(), "Empty GGIR");
    std::vector<std::set<int>> edges(graph.size());
    for (int i = 0; i < int(graph.size()); ++i)
        for (auto [j, count] : graph[i].reads) {
            require(j >= 0 && j < int(graph.size()) && j != i, "Invalid dependency");
            edges[i].insert(j);
            edges[j].insert(i);
        }
    for (size_t i = 0; i < edges.size(); ++i)
        graph[i].neighbors.assign(edges[i].begin(), edges[i].end());
    return graph;
}

int main(int argc, char **argv) {
    try {
        if (argc != 5)
            throw std::runtime_error(
                "Usage: amara-compile GRAPH.ggir CONFIG PROFILE NEW_OUTPUT_DIRECTORY");
        Graph g = read_graph(argv[1]);
        Options opt;
        opt.profile = argv[3];
        const std::set<std::string> profiles = {"ae",     "legacy20", "legacy",
                                                "stream", "prefix",   "direct"};
        require(profiles.count(opt.profile), "Unknown hardware profile");
        bool estimate = true, compact = false;
        std::ifstream cfg(argv[2]);
        require(cfg.good(), "Cannot open configuration");
        std::string line;
        while (std::getline(cfg, line)) {
            line = line.substr(0, line.find('#'));
            std::replace(line.begin(), line.end(), '=', ' ');
            std::istringstream in(line);
            std::string key;
            int value;
            if (!(in >> key))
                continue;
            require(bool(in >> value), "Invalid configuration: " + key);
            if (key == "PARTITION_COUNT") {
                require(value > 0, "Invalid block count");
                opt.blocks = value;
            } else if (key == "PARTITIONING_ALGORITHM")
                opt.partition = value;
            else if (key == "LABEL_INIT_SEED")
                opt.seed = value;
            else if (key == "DATA_SRAM_BANK_WORDS")
                opt.capacity = value;
            else if (key == "COLORING_ALGORITHM") {
                require(value == 2 || value == 4, "Expected DSATUR (2) or selective coloring (4)");
                opt.coloring = value;
            }
            else if (key == "METIS_POST_COLOR_REBALANCE")
                opt.rebalance = value != 0;
            else if (key == "COLORING_SELECTIVE_RETRY")
                require(value == 1, "Expected selective policy");
            else if (key == "NEW_LMEM_ENABLE")
                compact = value != 0;
            else if (key == "ESTIMATE_PARTITION_WAYS_ENABLE")
                estimate = value != 0;
            else
                throw std::runtime_error("Unsupported configuration: " + key);
        }
        if (opt.profile == "ae") {
            opt.profile = compact ? "ae-compact" : "ae-legacy";
            opt.capacity = 0; // The current AE mapper chooses its lane by phase load alone.
        }
        if (opt.blocks == 0) {
            int n = g.size();
            opt.blocks = !estimate || n >= 4096 ? 64
                         : n < 32               ? 2
                         : n < 128              ? n / 16
                         : n < 1024             ? n / 32 + 4
                                                : n / 64 + 8;
        }
        require(opt.blocks > 0 && opt.blocks <= 64 &&
                    (opt.partition == 1 || opt.blocks <= int(g.size())),
                "Invalid block count");
        require(opt.partition == 1 || opt.partition == 4, "Unsupported partitioner");
        require(opt.capacity >= 0, "Invalid bank capacity");
        place(g, opt);
        fs::path output = argv[4];
        require(!fs::exists(output), "Output directory already exists");
        // Build beside the destination so a failed compile leaves no partial image.
        fs::path tmp = output.string() + ".building";
        require(fs::create_directory(tmp), "Output is already being built");
        try {
            images(g, opt, tmp);
            fs::rename(tmp, output);
        } catch (...) {
            fs::remove_all(tmp);
            throw;
        }
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
