
#ifndef BIF_PARSER_H
#define BIF_PARSER_H

#include <iostream>
#include <fstream>
#include <string>
#include <vector>
#include <map>
#include <regex>
#include <cassert>

struct NetData {
    std::map<std::string, int> var_mapto_index;
    std::vector<std::map<std::string, int>> type_name_mapto_label;
    std::vector<std::string> index_to_var;
    std::vector<std::vector<std::string>> var_type_name;
    struct CPT {
        std::vector<int> parents;
        int expected_values;
        // std::vector<std::vector<double>> table;
        std::vector<double> table; // dimension flattened: {parent1, parent2, ..., current_variable}
    };
    std::vector<CPT> prob_tables;
    std::vector<std::vector<int>> childs; // parents is included in tables
};

inline NetData bif_parser_read(const std::string& filename) {
    NetData net;
    std::ifstream fin(filename);
    if (!fin.is_open()) {
        throw std::runtime_error("Failed to open file: " + filename);
    }

    std::string line;
    std::regex var_rg(R"(variable\s+(\w+)\s*\{\s*)");
        // std::regex label_rg(R"(\w+)");
        std::regex label_rg(R"([^,\s]+)");
    std::regex prob_rg(R"(probability\s*\(\s*(\w+)\s*(\|\s*([\w, ]+))?\s*\)\s*\{\s*)");
    int var_idx = 0;
    std::regex type_rg(R"(type\s+discrete\s*\[\s*(\d+)\s*\]\s*\{([^}]*)\}\s*)");
    std::regex tbl_simple_rg(R"(table\s*([\s\d\.eE,+-]+))");
        std::regex p_rg(R"(\w+)");
    std::regex tbl_rg(R"(\(([^)]*)\)\s*([\d\.eE\s,+-]+))");
    std::regex num_rg(R"([\d\.eE+-]+)");
    std::vector<std::string> cur_labels;

    bool var_finished = false;
    while (std::getline(fin, line)) {
        std::smatch m;
        if (std::regex_search(line, m, var_rg)) {
            std::string var = m[1];
            net.var_mapto_index[var] = var_idx;
            net.index_to_var.push_back(var);
            std::cerr << "Read variable: " << var << std::endl;
            
            std::string type_line;
            bool type_found = false;
            while (std::getline(fin, type_line)) {
                std::smatch tm;
                if (std::regex_search(type_line, tm, type_rg)) {
                    if (type_found) throw std::runtime_error("Multiple type definitions for variable " + var);

                    size_t label_num = std::stoi(tm[1]);
                    std::string label_str = tm[2];
                    std::vector<std::string> labels;
                    std::map<std::string, int> name_to_label;

                    auto l_begin = std::sregex_iterator(label_str.begin(), label_str.end(), label_rg);
                    auto l_end = std::sregex_iterator();
                    int label_idx = 0;
                    for (auto it = l_begin; it != l_end; ++it) {
                        labels.push_back(it->str());
                        name_to_label[it->str()] = label_idx++;
                    }
                    assert(label_num == labels.size());
                    net.var_type_name.push_back(labels);
                    net.type_name_mapto_label.push_back(name_to_label);
                    type_found = true;
                } else if (type_line.find("}") != std::string::npos) {
                    if (!type_found) throw std::runtime_error("No type definition found for variable " + var);
                    break;
                }
            }
            var_idx++;
        } 
        else if (std::regex_search(line, m, prob_rg)) {
            std::string var = m[1];
            if (!var_finished) {
                net.prob_tables.resize(net.index_to_var.size());
                net.childs.resize(net.index_to_var.size());
                var_finished = true;
            }
            int v = net.var_mapto_index[var];
            NetData::CPT cpt;
            cpt.parents.clear();
            if (m[3].matched) {
                std::string parents = m[3];
                auto p_begin = std::sregex_iterator(parents.begin(), parents.end(), p_rg);
                auto p_end = std::sregex_iterator();
                for (auto it = p_begin; it != p_end; ++it) {
                    cpt.parents.push_back(net.var_mapto_index[it->str()]);
                    net.childs[net.var_mapto_index[it->str()]].push_back(v);
                }
            }
            std::vector<double> table;
            // std::vector<std::vector<double>> reordered_table;
            std::cerr << "now parsing:" << line << std::endl;

            int expected_values = net.var_type_name[v].size();
            for (int p : cpt.parents) {
                expected_values *= net.var_type_name[p].size();
            }
            cpt.expected_values = expected_values;
            cpt.table.resize(expected_values);
            if (expected_values > 512) {
                std::cerr << "Warning: Large CPT detected for variable " << var << " with " << expected_values << " entries." << std::endl;
            }

            if (cpt.parents.empty()) {
                // parse table (without-parent variable)
                while (std::getline(fin, line)) {
                    if (line.find("}") != std::string::npos) break;
                    std::smatch tm;
                    if (std::regex_search(line, tm, tbl_simple_rg)) {
                        std::vector<double> probs;
                        std::string nums = tm[1];
                        
                        auto n_begin = std::sregex_iterator(nums.begin(), nums.end(), num_rg);
                        auto n_end = std::sregex_iterator();
                        int nidx = 0;
                        for (auto nit = n_begin; nit != n_end; ++nit) {
                            cpt.table[nidx++] = std::stod(nit->str());
                        }
                    }
                }
            } 
            else {
                // parse with-parent variable (prompt)
                
                // dimension_info is to know, how to give the index weight for each dimension, i.e. check the index of depended variables is in ascending order.
                std::vector<std::tuple<int, int, int>> dimension_info; 
                // <table_order, var_index, give_weight>
                for (size_t i = 0; i < cpt.parents.size(); ++i) {
                    dimension_info.push_back(std::make_tuple(i, cpt.parents[i], 0));
                }
                dimension_info.push_back(std::make_tuple(cpt.parents.size(), v, 0));
                
                std::sort(dimension_info.begin(), dimension_info.end(),
                    [](const auto& a, const auto& b) {
                        return std::get<1>(a) > std::get<1>(b);
                    }
                ); // sort by var_index descendingly
                int weight = 1;
                for (size_t i = 0; i < dimension_info.size(); ++i) {
                    int var_id = std::get<1>(dimension_info[i]);
                    int var_size = net.var_type_name[var_id].size();
                    std::get<2>(dimension_info[i]) = weight;
                    weight *= var_size;
                }
                assert(weight == expected_values);
                std::sort(dimension_info.begin(), dimension_info.end(),
                    [](const auto& a, const auto& b) {
                        return std::get<0>(a) < std::get<0>(b);
                    }
                );

                // read table data
                while (std::getline(fin, line)) {
                    if (line.find("}") != std::string::npos) {
                        // if (entry_count != expected_entries) throw std::runtime_error("Expected " + std::to_string(expected_entries) + " entries for variable " + var + ", got " + std::to_string(entry_count));
                        break;
                    }
                    std::smatch tm;
                    if (std::regex_search(line, tm, tbl_rg)) {
                        std::string labels = tm[1];
                        auto l_begin = std::sregex_iterator(labels.begin(), labels.end(), label_rg);
                        auto l_end = std::sregex_iterator();
                        int table_order = 0;
                        int calculated_index = 0;
                        for (auto lit = l_begin; lit != l_end; ++lit) {
                            std::string label_name = lit->str();
                            int pv = cpt.parents[table_order];
                            int pv_l = net.type_name_mapto_label[pv].at(label_name);
                            calculated_index += pv_l * std::get<2>(dimension_info[table_order]);
                            table_order++;
                        }
                        
                        assert(table_order == (int)cpt.parents.size());
                        std::vector<double> probs;
                        std::string nums = tm[2];
                        auto n_begin = std::sregex_iterator(nums.begin(), nums.end(), num_rg);
                        auto n_end = std::sregex_iterator();
                        int alternative_label_index = 0;
                        int final_calculated_index;
                        for (auto nit = n_begin; nit != n_end; ++nit) {
                            final_calculated_index = calculated_index + alternative_label_index * std::get<2>(dimension_info[table_order]);
                            assert(final_calculated_index < expected_values);
                            cpt.table[final_calculated_index] = std::stod(nit->str());
                            alternative_label_index++;
                        }
                    }
                }
            }
            net.prob_tables[v] = cpt;
        }
    }
    

//     cout << "var_string <=> index:" << endl;
//     for (auto& kv : net.var_mapto_index) {
//         cout << kv.first << ": " << kv.second << endl;
//         assert(net.index_to_var[kv.second] == kv.first);
//     }
//     cout << "var_state_space:" << endl;
//     for (int i = 0; i < net.type_name_mapto_label.size(); i++) {
//         cout << net.index_to_var[i] << " (size " << net.var_type_name[i].size() << "): ";
//         for (auto& kvl : net.type_name_mapto_label[i]) {
//             cout << kvl.first << "->" << kvl.second << ", ";
//             assert(net.var_type_name[i][kvl.second] == kvl.first);
//         }
//         cout << endl;
//     }

//     cout << "CPT:" << endl;
//     for (auto& cpt : net.prob_tables) {
//         cout << net.index_to_var[&cpt - &net.prob_tables[0]] << " | parent variables: ";
//         for (int p : cpt.parents) cout << net.index_to_var[p] << ",";
//         cout << endl;
//         for (auto& row : cpt.table) {
//             for (double v : row) cout << v << ", ";
//             cout << endl;
//         }
//     }

    return net;
}

#endif // BIF_PARSER_H