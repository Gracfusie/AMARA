#include <iostream>
#include <fstream>
#include <string>
#include <vector>
#include <sstream>
#include <bitset>
#include <unordered_map>
#include <cassert>
#include <cstdint>
#include <cmath>

#include "mci_struct.h"
#include "ggir_parse.h"
#include "color_map.h"
#include "generate.h"

std::vector<Variable> variables;
std::vector<DataMemVec> datamem_content;
std::vector<Aggregation> aggregations;
std::vector<Block> blocks;

std::map<std::string, int> config_map;

int main(int argc, char **argv) {
    if (argc < 5) {
        std::cerr << "Usage: " << argv[0] << " <IR file> <Data file> <Out Directory> <Config>" << std::endl;
        return 1;
    }
    std::string ir_file = argv[1];
    std::string data_file = argv[2];
    std::string out_dir = argv[3];
    std::string config_file = argv[4];
    std::ifstream irfile_stream(ir_file);
    std::ifstream datafile_stream(data_file);
    std::ifstream config_stream(config_file);
    read_from_config(config_stream);
    
    variables.clear();
    datamem_content.clear();
    //--------------------------- parse GGIR file ---------------------------//
    parseGGIRfile(irfile_stream, variables, datamem_content);
    //--------------------------- Coloring, Mapping ---------------------------//
    assert(config_map.find("COLORING_ALGORITHM") != config_map.end());
    std::ofstream log_stream(out_dir + "/color_map.log");

    prepare_dep_graph(variables);

    // Coloring
    int coloring_num;
    std::vector<std::set<int>> color_distribution;
    if (config_map["COLORING_ALGORITHM"] == 0) coloring_num = greedy_coloring(variables);
    else if (config_map["COLORING_ALGORITHM"] == 1) coloring_num = welsh_powell_coloring(variables);
    else if (config_map["COLORING_ALGORITHM"] == 2) coloring_num = DSATUR_coloring(variables);
    else if (config_map["COLORING_ALGORITHM"] == 3) coloring_num = manual_coloring("backend/opt/manual/bn_coloring.txt", variables);
    else throw std::runtime_error("Unknown COLORING_ALGORITHM in config.");
    color_distribution.resize(coloring_num, std::set<int>{});
    // pre_balance_profiling...
    // counterbalance_coloring(variables);
    profile_coloring(variables, color_distribution, log_stream);

    // Paritioning
    // manual_mapping("backend/opt/manual/bn_mapping.txt", variables);
    int partitioning_num;
    if (config_map["ESTIMATE_PARTITION_WAYS_ENABLE"] == 0) partitioning_num = 64;
    else if (config_map["ESTIMATE_PARTITION_WAYS_ENABLE"] == 1) partitioning_num = estimate_ways_num(variables);
    estimate_ways_num(variables);

    if (config_map["PARTITIONING_ALGORITHM"] == 0) hash_partitioning(variables, color_distribution, partitioning_num);
    else if (config_map["PARTITIONING_ALGORITHM"] == 1) detailed_balanced_partitioning(variables, color_distribution, partitioning_num);
    else if (config_map["PARTITIONING_ALGORITHM"] == 2) detailed_balanced_LDG_partitioning(variables, color_distribution, partitioning_num);
    // else if (config_map["PARTITIONING_ALGORITHM"] == 3) label_propagation_partitioning(variables, color_distribution, partitioning_num);
    // else if (config_map["PARTITIONING_ALGORITHM"] == 4) METIS();
    else if (config_map["PARTITIONING_ALGORITHM"] == 5) manual_mapping("backend/opt/manual/bn_mapping.txt", variables);
    else throw std::runtime_error("Unknown PARTITIONING_ALGORITHM in config.");
    profile_partitioning(variables, color_distribution, partitioning_num, log_stream);
    
    //--------------------------- Data Loading and Setting ---------------------------//
    read_datafile(datafile_stream, datamem_content);
    //--------------------------- Deterministic Allocation ---------------------------//
    detailed_mapping(variables, blocks, coloring_num, partitioning_num, log_stream);
    global_dependency_set(variables);

    //--------------------------- Generate Instructions ---------------------------//
    generate_instructions();
    packs_load_bit_data(variables, blocks, datamem_content);
    // NOTE: Instruction include the address information, it depends on detailed mapping, global allocation and data allocation.

    //--------------------------- pour out the content of each block ---------------------------//
    output_machine_code(out_dir, blocks);
    
    return 0;
}

// g++ -g -Wall -o igen_exe instruction_gen_mrf.cpp
// ./igen_exe ../assist/ggir_gen/mrf_sm_16x32.ggir