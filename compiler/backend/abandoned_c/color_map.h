
#ifndef COLOR_MAP_H
#define COLOR_MAP_H

#include <iostream>
#include <fstream>
#include "generate.h"
#include "mci_struct.h"
#include <vector>
#include <algorithm>
#include <random>

template<typename T>
inline T random_pop_from_vector(std::vector<T>& v) {
    if (v.empty()) throw std::runtime_error("vector is empty");

    // static std::random_device rd;
    // static std::mt19937 gen(rd());
    static std::mt19937 gen(233);
    std::uniform_int_distribution<size_t> dis(0, v.size() - 1);
    size_t idx = dis(gen);

    T value = std::move(v[idx]);
    std::swap(v[idx], v.back()); // O(1) exchange to the end
    v.pop_back();                // O(1) delete the end
    return value;
}

inline void prepare_dep_graph(std::vector<Variable>& variables) {
    for (auto& var : variables) {
        var.dependency_edge.clear();
        var.instr_overhead = 0;
        for (const auto& func : var.functions) {
            for (const auto& arg : func.args) {
                assert(arg != var.id);
                auto it = std::find_if(var.dependency_edge.begin(), var.dependency_edge.end(),
                    [arg](const std::pair<int, int>& pair) {
                        return pair.first == arg;
                    }
                );
                if (it == var.dependency_edge.end()) {
                    var.dependency_edge.push_back({arg,1});
                }
                else {
                    std::get<1>(*it) += 1;
                }
            }
        }
        var.instr_overhead = getInstrNum(var.functions);
        // Debug: print dependency graph
        // std::cout << "Variable " << var.id << " dependencies:\n";
        // for (const auto& dep : var.dependency_edge) {
        //     std::cout << "  Variable " << dep.first << " with weight " << dep.second << "\n";
        // }
        // std::cout << "  Instruction overhead: " << var.instr_overhead << "\n";
    }
}

inline int greedy_coloring(std::vector<Variable>& variables) {
    // Simple greedy coloring algorithm
    std::vector<bool> is_colored(variables.size(), false);
    int max_assigned_color = -1;
    for (auto& var : variables) {
        std::set<int> neighbor_colors;
        for (const auto& dep : var.dependency_edge) {
            if (is_colored[dep.first]) {
                neighbor_colors.insert(variables[dep.first].phase);
            }
        }
        // Find the smallest color not used by neighbors
        int color = 0;
        while (neighbor_colors.find(color) != neighbor_colors.end()) {
            color++;
        }
        var.phase = color;
        max_assigned_color = max_assigned_color < color ? color : max_assigned_color;
        is_colored[var.id] = true;
    }
    // Debug & Profiling: print coloring result
    std::cout << "Greedy coloring assigned " << (max_assigned_color + 1) << " colors.\n";
    // for (const auto& var : variables) {
    //     std::cout << "Variable ID: " << var.id << ", Color: " << var.phase << std::endl;
    // }
    return max_assigned_color + 1;
}

inline int welsh_powell_coloring(std::vector<Variable>& variables) {
    std::vector<std::pair<int, int>> id_degree_list;
    for (const auto& var : variables) {
        id_degree_list.emplace_back(var.id, var.dependency_edge.size());
    }
    std::sort(id_degree_list.begin(), id_degree_list.end(),
              [](const std::pair<int, int>& a, const std::pair<int, int>& b) {
                  return a.second > b.second; // Sort by degree descending
              });
    std::vector<bool> is_colored(variables.size(), false);
    int uncolored_count = variables.size();
    int cur_color = 0;
    while (uncolored_count > 0) {
        // find the first uncolored variable
        size_t i = 0;
        for (; i < id_degree_list.size(); i++) {
            if(!is_colored[i]) break;
        }
        is_colored[i] = true;
        variables[id_degree_list[i].first].phase = cur_color;
        uncolored_count--;
        // color following variables with the same color if possible (in order)
        for (; i < id_degree_list.size(); i++) {
            if (is_colored[i]) continue;
            bool can_color = true;
            for (const auto& dep : variables[id_degree_list[i].first].dependency_edge) {
                if (variables[dep.first].phase == cur_color) {
                    can_color = false;
                    break;
                }
            }
            if (can_color) {
                is_colored[i] = true;
                variables[id_degree_list[i].first].phase = cur_color;
                uncolored_count--;
            }
        }
        cur_color++;
    }
    // Debug & Profiling: print coloring result
    std::cout << "Welsh-Powell coloring assigned " << cur_color << " colors.\n";
    // for (const auto& var : variables) {
    //     std::cout << "Variable ID: " << var.id << ", Color: " << var.phase << std::endl;
    // }
    return cur_color;
}

inline int DSATUR_coloring(std::vector<Variable>& variables) {
    int assigned_max_color = -1;
    std::vector<std::set<int>> neighbor_colors(variables.size()); 
    auto cmp = [&](int idx_a, int idx_b) {
        int sat_a = neighbor_colors[idx_a].size();
        int sat_b = neighbor_colors[idx_b].size();
        if (sat_a != sat_b) return sat_a > sat_b;
        // priority 1: max saturation degree
        int deg_a = variables[idx_a].dependency_edge.size();
        int deg_b = variables[idx_b].dependency_edge.size();
        if (deg_a != deg_b) return deg_a > deg_b;
        // priority 2: max degree
        return idx_a < idx_b;
    };
    std::set<int, decltype(cmp)> uncolored_set(cmp);
    for (size_t i = 0; i < variables.size(); i++) {
        uncolored_set.insert(i);
    }
    while (!uncolored_set.empty()) {
        // select
        int selected = *uncolored_set.begin();
        uncolored_set.erase(uncolored_set.begin());
        // assign (completely same as greedy)
        int color = 0;
        while (neighbor_colors[selected].find(color) != neighbor_colors[selected].end()) {
            color++;
        }
        variables[selected].phase = color;
        assigned_max_color = assigned_max_color < color ? color : assigned_max_color;

        // update neighbor colors
        for (const auto& dep : variables[selected].dependency_edge) {
            if (uncolored_set.find(dep.first) != uncolored_set.end()) {
                uncolored_set.erase(dep.first);
                neighbor_colors[dep.first].insert(color);
                // NOTE!! erase and update, this two line, can not swap. (erase is not according to cmp)
                uncolored_set.insert(dep.first);
            }
        }
    }
    // Debug & Profiling: print coloring result
    std::cout << "DSATUR coloring assigned " << (assigned_max_color + 1) << " colors.\n";
    // for (const auto& var : variables) {
    //     std::cout << "Variable ID: " << var.id << ", Color: " << var.phase << std::endl;
    // }
    return assigned_max_color + 1;
}

inline void profile_coloring(const std::vector<Variable>& variables, std::vector<std::set<int>>& color_sets, std::ofstream& log_stream) {
    // std::cout << "Completed coloring with " << coloring_num << " colors." << std::endl;
    for (const auto& var : variables) {
        color_sets[var.phase].insert(var.id);
        log_stream << "Variable ID: " << var.id << ", Color: " << var.phase << std::endl;
    }
    for (size_t i = 0; i < color_sets.size(); i++) {
        log_stream << "Color " << i << " has " << color_sets[i].size() << " variables." << std::endl;
    }
}

inline int manual_coloring(std::string color_file, std::vector<Variable>& variables) {
    std::ifstream fin(color_file);
    if (!fin.is_open()) {
        throw std::runtime_error("Failed to open color file: " + color_file);
    }
    int color_num;
    fin >> color_num;

    for (size_t i = 0; i < variables.size(); i++) {
        int color, index;
        fin >> index >> color;
        variables[index].phase = color;
    }
    return color_num;
}

inline void manual_mapping(std::string map_file, std::vector<Variable>& variables) {
    std::ifstream fin(map_file);
    if (!fin.is_open()) {
        throw std::runtime_error("Failed to open mapping file: " + map_file);
    }
    int partition_num;
    fin >> partition_num;

    for (size_t i = 0; i < variables.size(); i++) {
        int index, partition;
        fin >> index >> partition;
        assert((int)i == index);
        variables[index].partition = partition;
    }
    // for (size_t i = 0; i < variables.size(); i++) {
    //     int index, partition;
    //     fin >> index >> partition;
    //     assert((int)i == index); // Ensure the variable index order
    //     variables[index].partition = partition;
    //     blocks[partition].buffer_var_id[variables[index].phase].push_back(index);
    // }
}

inline int estimate_ways_num(std::vector<Variable>& variables) {
    // int avg_var_per_color = variables.size() / color_sets.size();
    // int max_var_one_color = 0;
    // for (const auto& color_set : color_sets) {
    //     if ((int)color_set.size() > max_var_one_color) {
    //         max_var_one_color = color_set.size();
    //     }
    // }
    int estimated_ways_num = 0;


    // for small nets with irregular connect, 16 variables per paritition
    // for large nets with regular connect, 64 variables per partition
    // for massive nets, can not exceed 64 paritions (we set this threshold)
    int nv = variables.size();
    if (nv < 32) {
        estimated_ways_num = 2;
    }
    else if (nv < 128) {
        estimated_ways_num = nv / 16;
    }
    else if (nv < 1024) {
        estimated_ways_num = nv / 32 + 4;
    }
    else if (nv < 4096) {
        estimated_ways_num = nv / 64 + 8;
    }
    else {
        estimated_ways_num = 64;
    }

    return estimated_ways_num;
}

inline void hash_partitioning(std::vector<Variable>& variables, const std::vector<std::set<int>>& color_sets, int k) {

    // For original hash assignment, part(v)=(v mod k). So each partition has similar number of variables.
    // we expect that variables in each color set is uniformly distributed to each partition. we use (v_color mod k) or (v+v_color mod k).
    // Hash is "random".
    for (auto& color_set : color_sets) {
        int cnt = 0;
        for (auto it = color_set.begin(); it != color_set.end(); ++it) {
            int var_id = *it;
            variables[var_id].partition = cnt % k;
            cnt++;
        }
    }
}

inline void detailed_balanced_partitioning(std::vector<Variable>& variables, const std::vector<std::set<int>>& color_sets, int k) {
    // Assign v to a partition of minimal size, and breaking ties randomly.
    // For each color set, the size counter is reset.
    // It results in balanced partitions, but edge-cut is not optimized.
    std::vector<int> partition_sizes(k, 0);
    for (auto& color_set : color_sets) {
        partition_sizes.assign(k, 0);
        for (auto it = color_set.begin(); it != color_set.end(); ++it) {
            int var_id = *it;
            // find minimal size partitions
            int min_size = *std::min_element(partition_sizes.begin(), partition_sizes.end());
            std::vector<int> candidate_partitions;
            for (int p = 0; p < k; p++) {
                if (partition_sizes[p] == min_size) {
                    candidate_partitions.push_back(p);
                }
            }
            // randomly select one among them
            int selected_partition;
            if (candidate_partitions.size() == 1) {
                selected_partition = candidate_partitions[0];
            } else {
                static std::mt19937 gen(233);
                std::uniform_int_distribution<size_t> dis(0, candidate_partitions.size() - 1);
                size_t idx = dis(gen);
                selected_partition = candidate_partitions[idx];
            }
            variables[var_id].partition = selected_partition;
            partition_sizes[selected_partition] += variables[var_id].instr_overhead;
        }
    }
}

inline void detailed_balanced_LDG_partitioning(std::vector<Variable>& variables, const std::vector<std::set<int>>& color_sets, int k) {
    // Assign v to the partition where it has the most edges, and weight this by a penalty function based on the capacity C of the partition.
    // Score(p) = connect edge weight to (p) * weight(p)
    // weight(p) = 1 - (size(p) / Constraint)

    std::vector<int> partition_sizes(k, 0);
    for (auto& color_set : color_sets) {
        int total_instr_overhead = 0;
        for (auto& var_id : color_set) {
            total_instr_overhead += variables[var_id].instr_overhead;
        }
        int avg_partition_size = total_instr_overhead / k;
        int max_partition_size = avg_partition_size * 2;

        partition_sizes.assign(k, 0);
        for (auto& var_id : color_set) {
            // calculate scores
            std::vector<double> scores(k, 0.0);
            for (const auto& dep : variables[var_id].dependency_edge) {
                int neighbor_partition = variables[dep.first].partition;
                if (neighbor_partition >= 0 && neighbor_partition < k) {
                    scores[neighbor_partition] += dep.second;
                }
            }
            for (int p = 0; p < k; p++) {
                double penalty = 1.0 - static_cast<double>(partition_sizes[p] + variables[var_id].instr_overhead) / static_cast<double>(max_partition_size);
                scores[p] *= penalty;
            }
            // select partition with max score, breaking ties randomly
            double max_score = *std::max_element(scores.begin(), scores.end());
            std::vector<int> candidate_partitions;
            for (int p = 0; p < k; p++) {
                if (scores[p] == max_score) {
                    candidate_partitions.push_back(p);
                }
            }
            int selected_partition;
            if (candidate_partitions.size() == 1) {
                selected_partition = candidate_partitions[0];
            } else {
                static std::mt19937 gen(233);
                std::uniform_int_distribution<size_t> dis(0, candidate_partitions.size() - 1);
                size_t idx = dis(gen);
                selected_partition = candidate_partitions[idx];
            }
            variables[var_id].partition = selected_partition;
            partition_sizes[selected_partition] += variables[var_id].instr_overhead;
        }
    }
}

inline void profile_partitioning (const std::vector<Variable>& variables, const std::vector<std::set<int>>& color_sets, int k, std::ofstream& log_stream) {
    for (auto& color_set : color_sets) {
        log_stream << "Color Set" << std::distance(&color_sets[0], &color_set) << " Partitioning:\n";
        std::vector<int> partition_sizes(k, 0);
        for (auto it = color_set.begin(); it != color_set.end(); ++it) {
            int var_id = *it;
            log_stream << "  Variable ID: " << var_id << ", Weight: " << variables[var_id].instr_overhead << ", Assigned Partition: " << variables[var_id].partition << "\n";
            partition_sizes[variables[var_id].partition] += variables[var_id].instr_overhead;
        }
        log_stream << "  Partition Sizes:";
        for (int p = 0; p < k; p++) {
            log_stream << " P" << p << ": " << partition_sizes[p] << ";";
        }
        log_stream << "\n";
    }
}

// inline void label_propagation_partitioning(std::vector<Variable>& variables, std::vector<Block>& blocks, int color_num) {
    
// }

inline void detailed_mapping (std::vector<Variable>& variables, std::vector<Block>& blocks, int coloring_num, int k, std::ofstream& log_stream) {
    // Load Partitioning result into Blocks
    blocks.resize(k);
    for (auto& block : blocks) {
        block.buffer_var_id.resize(coloring_num);
    }
    for (size_t i = 0; i < variables.size(); i++) {
        blocks[variables[i].partition].buffer_var_id[variables[i].phase].push_back(i);
    }

    // Distribute Pack, each Pack only occupies one energy unit. Use Accumulative Computing at all times.
    
    for (auto& block : blocks) {
        block.variable_num = 0;
        for (const auto& phase_vars : block.buffer_var_id) {
            block.variable_num += phase_vars.size();
        }
        log_stream << "block"<< std::distance(&blocks[0], &block) << " has " << block.variable_num << " variables." << std::endl;
        block.detailed_partition.resize(4);
        block.phase_num = coloring_num;
        block.phase_end_pc.resize(coloring_num, std::vector<int>(4, 0));
        block.dtt.clear();
        for (auto& energy_unit : block.detailed_partition) {
            energy_unit.resize(coloring_num);
        }
        int cur_alloc_pc[4] = {0, 0, 0, 0};
        int cur_phase_alloc[4] = {0, 0, 0, 0};
        int cur_alloc_vid = 0;
        int cur_alloc_data_addr[4] = {0, 0, 0, 0};

        for (int i = 0; i < coloring_num; i++) {
            int variable_this_phase = block.buffer_var_id[i].size();
            cur_phase_alloc[0] = cur_phase_alloc[1] = cur_phase_alloc[2] = cur_phase_alloc[3] = 0;
            for (int j = 0; j < variable_this_phase; j++) {
                // std::cout << "Block phase " << i << " has variable " << block.buffer_var_id[i][j] << std::endl;
                int var = random_pop_from_vector(block.buffer_var_id[i]);

                auto it = std::min_element(cur_phase_alloc, cur_phase_alloc + 4);
                size_t target = std::distance(cur_phase_alloc, it);

                // push Pack and get pointer
                block.detailed_partition[target][variables[var].phase].push_back({Block::Pack{}});
                auto& pack_ref = block.detailed_partition[target][variables[var].phase].back();
                int pack_idx = block.detailed_partition[target][variables[var].phase].size() - 1;
                assert(i == variables[var].phase);

                pack_ref.local_vid = cur_alloc_vid;
                pack_ref.pack_size = variables[var].num_labels; // actually should divide 2
                pack_ref.pack_occupy_cycle = getInstrNum(variables[var].functions) * (pack_ref.pack_size / 2); // NOTE: Naive Batch Execution
                pack_ref.instructions.clear();
                pack_ref.instr_pseudo_refer.clear();
                // .instruction will be filled later
                pack_ref.pack_pc_addr = cur_alloc_pc[target];
                pack_ref.pack_data_addr = cur_alloc_data_addr[target];
                
                pack_ref.pack_occupy_data = 0;
                for (auto& func : variables[var].functions) {
                    if (func.type != FactorFunction::FFType::Data) continue;
                    int this_data_occupy = 0;
                    this_data_occupy = getDataEntryUsage(func, variables[var].num_labels);
                    // .data will be filled later
                    pack_ref.data_0.clear();
                    pack_ref.data_1.clear();
                    pack_ref.data_0_real_refer.clear();
                    pack_ref.data_1_real_refer.clear();
                    func.post_dmap_daddr = cur_alloc_data_addr[target];
                    pack_ref.pack_occupy_data += this_data_occupy;
                    cur_alloc_data_addr[target] += this_data_occupy;
                }

                block.local_vid_mapto_global_vid.push_back(var);
                block.local_vid_mapto_pack.push_back({target, i, pack_idx});
                variables[var].local_vid = cur_alloc_vid;
                assert(var == variables[var].id);
                assert(pack_ref.local_vid == variables[var].local_vid);

                cur_alloc_vid++;
                cur_alloc_pc[target] += pack_ref.pack_occupy_cycle;
                cur_phase_alloc[target] += pack_ref.pack_occupy_cycle;
            }
            for (int k = 0; k < 4; k++) {
                // phase end instruction counted
                cur_alloc_pc[k] += 1;
                block.phase_end_pc[i][k] = cur_alloc_pc[k] - 1;
                // TODO: OPTION: -1 or not.
            }
        }
    }
}

inline void global_dependency_set(std::vector<Variable>& variables) {
    int global_vid_counter = 0;
    for (size_t i = 0; i < variables.size(); i++) {
        // e in dependency graph, we use arguments of factor functions to check dependency
        for (const auto& func : variables[i].functions) {
            for (auto const& depvar : func.args) {
                if (variables[depvar].partition != variables[i].partition) {
                    if (variables[i].is_global) continue;
                    variables[i].is_global = true;
                    variables[i].global_vid = global_vid_counter;
                    // std::cout << "Variable " << variables[i].id 
                    //           << " depends on variable " << depvar 
                    //           << " in another aggregation, assigned global_vid " 
                    //           << variables[i].global_vid << std::endl;
                    global_vid_counter++;
                }
            }
        }       
    }
}

// arguments "variables""blocks" can be omitted (because they are extern and defined)

#endif // COLOR_MAP_H