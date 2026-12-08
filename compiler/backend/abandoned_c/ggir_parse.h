
#ifndef GGIR_PARSE_H
#define GGIR_PARSE_H

#include <string>
#include <iostream>
#include <fstream>
#include <sstream>
#include <cassert>
#include <regex>
#include <vector>

#include "mci_struct.h"
inline Variable parseVariableHeader(const std::string& line) {
    std::istringstream iss(line);
    std::string token;
    std::string prefix;
    Variable var;
    
    iss >> prefix >> var.num_labels >> token; 
    // prefix(front): "VP(\d)"
    var.id = std::stoi(prefix.substr(3, prefix.size() - 4));
    var.accumulation_mode = (token == "+");
    // token(back): accumulation node "+"/"*"
    return var;
}

inline FactorFunction parseFactorFunction(const std::string& line) {
    std::istringstream iss(line);
    FactorFunction func;
    size_t num_args;
    std::string type;
    
    iss >> num_args >> type;
    if (type.substr(0, 4) == "Data") {
        func.type = FactorFunction::FFType::Data;
        // std::regex arg_rg(R"(Data\(D(\d):(\d)\))");
        // std::smatch m;
        // if (!std::regex_search(type, m, arg_rg)) {
        //     throw std::runtime_error("Error: Invalid Data argument format in line: " + line);
        // }
        // int data_id = std::stoi(m[1]);
        // int data_size = std::stoi(m[2]);
        int data_id = std::stoi(type.substr(6, type.size() - 7));
        func.data_id = data_id;
        
        std::string arg;
        // while (iss >> arg) {
        for (size_t i = 0; i < num_args; i++) {
            iss >> arg;
            if (arg == "$") {
                continue; // nop: factor function must related to the host variable
            }
            else {
                func.args.push_back(std::stoi(arg));
            }
        }
    } 
    else if (type == "Potts") {
        func.type = FactorFunction::FFType::Potts;
        std::string arg;
        // while (iss >> arg) {
        for (size_t i = 0; i < num_args; i++) {
            iss >> arg;
            if (arg == "$") {
                continue; // nop
            }
            else {
                func.args.push_back(std::stoi(arg));
            }
        }
    } 
    else if (type == "Lin") {
        func.type = FactorFunction::FFType::Lin;
        std::string arg;
        // while (iss >> arg) {
        for (size_t i = 0; i < num_args; i++) {
            iss >> arg;
            if (arg == "$") {
                continue; // nop
            }
            else {
                func.args.push_back(std::stoi(arg));
            }
        }
    }
    // assert(num_args == func.args.size());
    return func;
}

inline void parseGGIRfile(std::ifstream& irfile_stream, std::vector<Variable>& variables, std::vector<DataMemVec>& datamem_content) {
    Variable current_var;
    std::string line;
    bool parsing_variable = false;
    if (!irfile_stream.is_open()) {
        throw std::runtime_error("Error: Cannot open GGIR file");
    }
    while (std::getline(irfile_stream, line)) {
        if (line.empty()) break;
        
        if (line.find("VP") == 0) {
            if (parsing_variable) {
                variables.push_back(current_var);
            }
            current_var = parseVariableHeader(line);
            current_var.functions.clear();
            parsing_variable = true;
        }
        else {
            if (parsing_variable) {
                current_var.functions.push_back(parseFactorFunction(line));
            }
        }
    }
    if (parsing_variable) {
        variables.push_back(current_var);
    }

    // read data info
    while (std::getline(irfile_stream, line)) {
        std::istringstream iss(line);
        if (line.substr(0, 2) == "D*") {
            int entry_num, vector_width, total_data_num;
            iss >> entry_num >> vector_width >> total_data_num;
            for (int i = 0; i < total_data_num; i++) {
                DataMemVec dmv;
                dmv.data_id = i;
                dmv.data.clear();
                dmv.data.resize(entry_num * vector_width);
                // dmv.target_aggregation = -1;
                // dmv.datamem_address = -1;
                datamem_content.push_back(dmv);
            }
        }
        else {
            std::string Did;
            int data_id, data_number;
            iss >> Did >> data_number;
            data_id = std::stoi(Did.substr(1));

            DataMemVec dmv;
            dmv.data_id = data_id;
            dmv.data.clear();
            dmv.data.resize(data_number);
            // dmv.target_aggregation = -1;
            // dmv.datamem_address = -1;

            datamem_content.push_back(dmv);
        }
    }
}

inline void read_datafile(std::ifstream& datafile_stream, std::vector<DataMemVec>& datamem_content) {
    for (size_t i = 0; i < datamem_content.size(); i++) {
        for (size_t j = 0; j < datamem_content[i].data.size(); j++) {
            datafile_stream.read(reinterpret_cast<char*>(&datamem_content[i].data[j]), sizeof(double));
        }
    }
}
#endif // GGIR_PARSE_H