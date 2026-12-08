
#ifndef GENERATE_H
#define GENERATE_H

#include <fstream>
#include <iostream>
#include <bitset>
#include <cassert>
#include <bitset>
#include <cmath>

#include "mci_struct.h"

// TODO/Now: only consider the case where there is no accumulative energy generation (so each variable only has one instruction sequence).

inline int getInstrNum(const std::vector<FactorFunction>& functions) {
    int instr_num = 0;
    for (const auto& func : functions) {
        if (func.type == FactorFunction::FFType::Data) {
            instr_num += 1 + func.args.size(); // 1 for read data, args.size() for offset generation
        } 
        else if (func.type == FactorFunction::FFType::Lin || func.type == FactorFunction::FFType::Quad || func.type == FactorFunction::FFType::Potts) {
            instr_num += 1; // 1 for smoothing operation
            // TODO: temporarily, only consider 1st order smooth model factor
        }
    }
    instr_num += 1;
    return instr_num;
}

inline int getDataEntryUsage(const FactorFunction function, int variable_num_labels) {
    assert(function.type == FactorFunction::FFType::Data);
    assert(function.data_id == datamem_content[function.data_id].data_id);
    return (datamem_content[function.data_id].data.size() / variable_num_labels * (variable_num_labels / 2));
}

// generate instructions for one factor function
inline void generateMachineCode(const FactorFunction& func, int host_var_id, int base_data_addr, std::vector<bool>& data_read_flag) {
    int current_datamem_ptr = base_data_addr;
    // we breakdown label>2 factors. Instruction is duplicated, the only difference is the data memory address (and it may be computed in hardware).
    // the memory address interval is "datamem_content[func.data_id].data.size() / variable_num_labels"

    std::bitset<INSTR_WIDTH_SZ> instr;
    Variable& var = variables[host_var_id];

    // Generate instruction for first two labels
    if (func.type == FactorFunction::FFType::Data) { // Data
        int data_id = func.data_id;
        int data_size = datamem_content[data_id].data.size();
        int data_info_Ne = data_size / var.num_labels;
        // int data_info_Nl = var.num_labels;

        // Allocate a segment in data memory of this aggregation
        // if (agg.datamem_ptr + data_info_Ne > 1024) {
        //     throw std::runtime_error("Error: Data memory overflow in aggregation " + std::to_string(agg_id));
        // }
        // int allocated_address = agg.datamem_ptr;
        // agg.datamem_ptr += data_info_Ne;
        int allocated_address = current_datamem_ptr;
        current_datamem_ptr += data_info_Ne;

        // Offset Generation for multiple dependent variables
        if (func.args.size() >= 1) {
            for (auto dep_var : func.args) {
                // format: FUNC_DEFAULT(1) | op1(4) | addr(13) | OP_REG(2)
                // the operation to the OFFSET_REG: OR = OR * op1 + L[addr]
                instr.reset();
                instr |= OP_REG.to_ulong();

                int op1 = variables[dep_var].num_labels;
                    assert(op1 <= 16); // Now assume no variable has more than 16 labels. (If so, the table will be very large!)
                instr |= (std::bitset<4>(op1).to_ulong() << (OPCODE_WIDTH_SZ + ADDR_WIDTH_SZ));

                int operand_address;
                if (variables[dep_var].partition != variables[host_var_id].partition) {
                    assert(variables[dep_var].is_global);
                    operand_address = variables[dep_var].global_vid;
                    instr |= (1 << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ - 1)); // set global flag
                }
                else {
                    operand_address = variables[dep_var].local_vid;
                }
                instr |= (std::bitset<ADDR_WIDTH_SZ>(operand_address).to_ulong() << OPCODE_WIDTH_SZ);

                var.instructions.push_back(instr);

                std::string pd_instr = "or = or * " + std::to_string(op1) + " + L[" + (variables[dep_var].partition != variables[host_var_id].partition ? "G" : "") + std::to_string(operand_address) + "]";
                var.instr_pseudo_refer.push_back(pd_instr);
                data_read_flag.push_back(false);
            }
        }

        // Read Data Instruction
        // format: FUNC_DATA(5) | addr(13) | OP_IM(2)
        instr.reset();
        instr |= (FUNC_DATA_READ.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ));
        instr |= (std::bitset<ADDR_WIDTH_SZ>(allocated_address).to_ulong() << OPCODE_WIDTH_SZ);
        instr |= OP_IM.to_ulong();
        var.instructions.push_back(instr);

        std::string pd_instr = "read data #" + std::to_string(allocated_address);
        var.instr_pseudo_refer.push_back(pd_instr);
        data_read_flag.push_back(true);
    } 
    else if (func.type == FactorFunction::FFType::Lin || func.type == FactorFunction::FFType::Quad || func.type == FactorFunction::FFType::Potts) {
        // format: FUNC_SMOOTH_X(5) | addr(13) | OP_IM(2)
        
        if (func.type == FactorFunction::FFType::Lin) {
            instr |= (FUNC_SMOOTH_L.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ));
        }
        else if (func.type == FactorFunction::FFType::Quad) {
            instr |= (FUNC_SMOOTH_Q.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ));
        }
        else if (func.type == FactorFunction::FFType::Potts) {
            instr |= (FUNC_SMOOTH_P.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ));
        }

        assert(func.args.size() == 1);
        // NOW: only consider smooth model with only one dependent variable
        int dependent_var = func.args[0];
        int operand_address;
        if (variables[dependent_var].partition != variables[host_var_id].partition) {
            assert(variables[dependent_var].is_global);
            operand_address = variables[dependent_var].global_vid;
            instr |= (1 << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ - 1)); // set global flag
        }
        else {
            operand_address = variables[dependent_var].local_vid;
        }
        instr |= (std::bitset<ADDR_WIDTH_SZ>(operand_address).to_ulong() << OPCODE_WIDTH_SZ);

        instr |= OP_IM.to_ulong();

        var.instructions.push_back(instr);

        std::string pd_instr;
        if (func.type == FactorFunction::FFType::Lin) {
            pd_instr = "lin ";
        } else if (func.type == FactorFunction::FFType::Quad) {
            pd_instr = "quad ";
        } else {
            pd_instr = "potts ";
        }
        pd_instr += (variables[dependent_var].partition != variables[host_var_id].partition? "G" : "") + std::to_string(operand_address) + " $";
        var.instr_pseudo_refer.push_back(pd_instr);
        data_read_flag.push_back(false);
    }
}

// generate instructions for all variables
inline void generate_instructions() {
    for (auto& block : blocks) {
        for (size_t i = 0; i < block.local_vid_mapto_global_vid.size(); i++) {
            int global_vid = block.local_vid_mapto_global_vid[i];
            auto [tgt, ph, idx] = block.local_vid_mapto_pack[i];
            Block::Pack& pack_ref = block.detailed_partition[tgt][ph][idx];
            auto& var = variables[global_vid];

            std::vector<std::bitset<INSTR_WIDTH_SZ>> a_batch_of_instr;
            std::vector<bool> data_read_flag;

            int label_num = var.num_labels;
            int address_interval = pack_ref.pack_occupy_data;

            for (const auto& func : var.functions) {
                generateMachineCode(func, global_vid, func.post_dmap_daddr, data_read_flag);
            }
            // at the end of each variable, add a CTRL instruction.
            // format: FUNC_CTRL(5) | vid(back_addr)(13) | OP_CTRL(2)
            std::bitset<INSTR_WIDTH_SZ> instr;
            if (label_num > 2) {
                instr |= (FUNC_CTRL_BATCH_FINISH.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ));
            }
            else {
                instr |= (FUNC_CTRL_ALL_FINISH.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ));
            }
            int back_addr = var.local_vid;
            instr |= (std::bitset<ADDR_WIDTH_SZ>(back_addr).to_ulong() << OPCODE_WIDTH_SZ);
            instr |= OP_CTRL.to_ulong();
            var.instructions.push_back(instr);
            if (label_num > 2) {
                var.instr_pseudo_refer.push_back("batch fin v" + std::to_string(back_addr));
            }
            else {
                var.instr_pseudo_refer.push_back("all fin v" + std::to_string(back_addr));
            }
            var.instruction_size_one_batch = var.instructions.size();

            // generate instruction for remaining labels (if any)
            for (int lbl = 2; lbl < label_num; lbl++) {
                for (size_t i = 0; i < a_batch_of_instr.size(); i++) {
                    std::bitset<INSTR_WIDTH_SZ> instr_copy = a_batch_of_instr[i];
                    if (data_read_flag[i]) { // need to modify the data memory address
                        // modify address field
                        int old_addr = (instr_copy >> OPCODE_WIDTH_SZ).to_ulong() & ((1 << ADDR_WIDTH_SZ) - 1);
                        int new_addr = old_addr + address_interval * (lbl / 2);
                        instr_copy &= ~(((1 << ADDR_WIDTH_SZ) - 1) << OPCODE_WIDTH_SZ); // clear old address bits
                        instr_copy |= (std::bitset<ADDR_WIDTH_SZ>(new_addr).to_ulong() << OPCODE_WIDTH_SZ); // set new address bits

                        std::string pd_instr = "read data #" + std::to_string(new_addr);
                        var.instr_pseudo_refer.push_back(pd_instr);
                    }
                    else {
                        var.instr_pseudo_refer.push_back(var.instr_pseudo_refer[var.instr_pseudo_refer.size() - a_batch_of_instr.size()]);
                        if (lbl + 2 >= label_num && i == a_batch_of_instr.size()) {
                            // modify "batch fin" to "all fin"
                            instr_copy &= ~(((1 << FUNC_WIDTH_SZ) - 1) << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ)); // clear old func bits
                            instr_copy |= (FUNC_CTRL_ALL_FINISH.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ));
                            var.instr_pseudo_refer.push_back("all fin v" + std::to_string(back_addr));
                        }
                    }
                    var.instructions.push_back(instr_copy);
                }
            }
        }
    }
    // for (auto& var : variables) {
    //     // outfile << "Variable " << var.id << ":\n";
    //     for (const auto& func : var.functions) {
    //         generateMachineCode(func, var.id, var.partition);
    //         // outfile << "  " << machineCode.to_string() << "  // ";
            
    //         // if (func.type == 1) {
    //         //     outfile << "Data L" << func.args[0];
    //         // } else {
    //         //     outfile << "Potts";
    //         //     for (int arg : func.args) outfile << " " << arg;
    //         // }
    //         // outfile << "\n";
    //     }
    // }
}

inline void packs_load_bit_data(std::vector<Variable>& variables, std::vector<Block>& blocks, std::vector<DataMemVec>& datamem_content) {

    for (auto& block : blocks) {
        for (size_t i = 0; i < block.local_vid_mapto_global_vid.size(); i++) {
            int local_vid = (int)i;
            int global_vid = block.local_vid_mapto_global_vid[i];
            auto [pack_tgt, pack_ph, pack_idx] = block.local_vid_mapto_pack[i];
            Block::Pack& pack_ref = block.detailed_partition[pack_tgt][pack_ph][pack_idx];
            auto& var = variables[global_vid];
            if (var.local_vid != pack_ref.local_vid) {
                std::cerr << "Mismathch local_vid: var.local_vid=" << var.local_vid << ", pack_ref.local_vid=" << pack_ref.local_vid << ", global_vid=" << global_vid << "\n";
            }
            assert(var.local_vid == pack_ref.local_vid);
            
            // load instructions into pack
            for (size_t j = 0; j < var.instructions.size(); j++) {
                auto sourceInstr = var.instructions[j];
                // NOTE: we have changed to use CTRL instruction instead of extending instruction width
                    // std::bitset<INSTR_EXT_WIDTH_SZ> instr_ext;
                    // instr_ext |= (sourceInstr.to_ulong() << 11);
                    // instr_ext |= (local_vid << 1);
                    // bool last = ((int)j == var.instruction_size_one_batch - 1);
                    // instr_ext[0] = last;
                    // NOTE: this "last" means we finish the instruction sequence of this variable. On hardware, it is either regarded as the end of one batch (with 2 labels) or the end of the whole variable.
                pack_ref.instructions.push_back(sourceInstr);
                pack_ref.instr_pseudo_refer.push_back(var.instr_pseudo_refer[j]);
            }

            // load data into pack
            for (size_t j = 0; j < var.functions.size(); j++) {
                const auto& func = var.functions[j];
                if (func.type == FactorFunction::FFType::Data) {
                    int data_id = func.data_id;
                    assert(data_id == datamem_content[data_id].data_id);
                    int data_size = datamem_content[data_id].data.size();
                    
                    int change_ptr_freq = 1;
                    // calculate change_ptr_freq
                    for (size_t i_arg = 0; i_arg < func.args.size(); i_arg++) {
                        int varid = func.args[i_arg];
                        if (varid > var.id) {
                            int size = variables[varid].num_labels;
                            change_ptr_freq *= size;
                        }
                    }
                    std::vector<std::vector<std::bitset<DATA_WIDTH_SZ>>> data_target_by_label(var.num_labels);
                    std::vector<std::vector<std::string>> data_real_refer_by_label(var.num_labels);
                    
                    int cnt = 0;
                    int ptr = 0;
                    for (int d = 0; d < data_size; d++) {
                        
                        // the choice of data: original(+) or log(*) 
                        std::bitset<DATA_WIDTH_SZ> data_entry;
                        if (var.accumulation_mode) { // +
                            data_entry = static_cast<int16_t>(std::round(datamem_content[data_id].data[d] * (1 << 8)));
                        }
                        else if (!var.accumulation_mode) { // *
                            if (datamem_content[data_id].data[d] == 0) {
                                data_entry = static_cast<int16_t>(-32768);
                            }
                            else {
                                data_entry = static_cast<int16_t>(std::round(std::log(datamem_content[data_id].data[d]) * (1 << 8))); 
                            }
                        }
                        
                        data_target_by_label[ptr].push_back(data_entry);
                        data_real_refer_by_label[ptr].push_back("DPT#" + std::to_string(data_id) + "[" + std::to_string(d) + "] " + std::to_string(datamem_content[data_id].data[d]));
                        // agg.data_real_refer[ptr].push_back(datamem_content[data_id].data[i]);
                        cnt++;
                        if (cnt == change_ptr_freq) {
                            cnt = 0;
                            ptr++;
                        }
                        if (ptr == var.num_labels) ptr = 0;
                    }
                    
                    // write into data_0, data_1
                    for (int k = 0; k < var.num_labels; k++) {
                        if (k % 2 == 0) {
                            pack_ref.data_0.insert(pack_ref.data_0.end(), data_target_by_label[k].begin(), data_target_by_label[k].end());
                            pack_ref.data_0_real_refer.insert(pack_ref.data_0_real_refer.end(), data_real_refer_by_label[k].begin(), data_real_refer_by_label[k].end());
                        }
                        else {
                            pack_ref.data_1.insert(pack_ref.data_1.end(), data_target_by_label[k].begin(), data_target_by_label[k].end());
                            pack_ref.data_1_real_refer.insert(pack_ref.data_1_real_refer.end(), data_real_refer_by_label[k].begin(), data_real_refer_by_label[k].end());
                        }
                    }
                }
            }

            // load dtt entry for this variable
            std::bitset<DTT_WIDTH_SZ> dtt_entry;
            if (var.is_global) {
                dtt_entry[DTT_WIDTH_SZ-1] = 1;
                dtt_entry |= var.global_vid;
            }
            else {
                dtt_entry = 0;
            }
            block.dtt.push_back(dtt_entry);
        }
    }
        
}

inline void output_machine_code(std::string out_dir, const std::vector<Block>& blocks) {
    std::string dir_prefix = out_dir;
    std::string machine_code_path = dir_prefix + "/instruction_mem.tmp";
    std::string dtt_path = dir_prefix + "/dtt_mem.tmp";
    std::string datamem_path = dir_prefix + "/data_mem.tmp";
    std::string metadata_path = dir_prefix + "/metadata.tmp";
    std::ofstream machine_code_file(machine_code_path);
    std::ofstream dtt_file(dtt_path);
    std::ofstream datamem_file(datamem_path);
    std::ofstream metadata_file(metadata_path);
    if (!machine_code_file.is_open() || !dtt_file.is_open() || !datamem_file.is_open() || !metadata_file.is_open()) {
        std::cerr << "Error: Cannot open output files in directory " << dir_prefix << std::endl;
        throw std::runtime_error("File open error");
    }

    for (const auto& block : blocks) {
        machine_code_file << "// Block " << (&block - &blocks[0]) << "\n";
        for (size_t unit = 0; unit < block.detailed_partition.size(); unit++) {
            machine_code_file << "// Unit " << unit << "\n";
            for (size_t phase = 0; phase < block.detailed_partition[unit].size(); phase++) {
                machine_code_file << "// Phase " << phase;
                machine_code_file << " [" << block.phase_end_pc[phase][unit] << "]\n";
                for (const auto& pack : block.detailed_partition[unit][phase]) {
                    machine_code_file << "// Pack local_vid=" << pack.local_vid 
                                      << " global_vid=" << block.local_vid_mapto_global_vid[pack.local_vid]
                                      << " size=" << pack.pack_size 
                                      << " pc_addr=" << pack.pack_pc_addr 
                                      << " data_addr=" << pack.pack_data_addr << "\n";
                    for (size_t ii = 0; ii < pack.instructions.size(); ii++) {
                        machine_code_file << pack.instructions[ii].to_string();
                        // if (ii < pack.instr_pseudo_refer.size())
                            machine_code_file << "\t\t//" << pack.instr_pseudo_refer[ii];
                        machine_code_file << "\n";
                    }
                }
                
                // before the end of each phase, add a CTRL instruction.
                std::bitset<INSTR_WIDTH_SZ> ctrl_instr;
                ctrl_instr |= (FUNC_CTRL_PHASE_END.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ));
                // no addr field
                ctrl_instr |= OP_CTRL.to_ulong();
                machine_code_file << ctrl_instr.to_string();
                machine_code_file << "\t\t// phase end\n";

                machine_code_file << "// end of Phase " << phase << "\n";
            }
            machine_code_file << "// end of Unit " << unit << "\n";
        }
        // machine_code_file << "end of Block " << (&block - &blocks[0]) << "\n\n";

        dtt_file << "// Block " << (&block - &blocks[0]) << "\n";
        dtt_file << block.dtt.size() << "\n";
        for (const auto& dtt : block.dtt) {
            dtt_file << dtt.to_string() << "\n";
        }

        datamem_file << "// Block " << (&block - &blocks[0]) << "\n";
        for (size_t unit = 0; unit < block.detailed_partition.size(); unit++) {
            datamem_file << "// Unit " << unit << "(0)\n";
            for (size_t phase = 0; phase < block.detailed_partition[unit].size(); phase++) {
                for (const auto& pack : block.detailed_partition[unit][phase]) {
                    for (size_t e = 0; e < pack.data_0.size(); e++) {
                        datamem_file << pack.data_0[e].to_string();
                            datamem_file << "\t\t// " << pack.data_0_real_refer[e];
                        datamem_file << "\n";
                    }
                }
            }
            datamem_file << "// end of Unit " << unit << "(0)\n";
            datamem_file << "// Unit " << unit << "(1)\n";
            for (size_t phase = 0; phase < block.detailed_partition[unit].size(); phase++) {
                for (const auto& pack : block.detailed_partition[unit][phase]) {
                    for (size_t e = 0; e < pack.data_1.size(); e++) {
                        datamem_file << pack.data_1[e].to_string();
                            datamem_file << "\t\t//" << pack.data_1_real_refer[e];
                        datamem_file << "\n";
                    }
                }
            }
            datamem_file << "// end of Unit " << unit << "(1)\n";
        }
    }

    metadata_file << "Total Variables: " << variables.size() << "\n"; // FIME: variables is global, not in function argument
    metadata_file << "Total Blocks: " << blocks.size() << "\n";
    metadata_file << "Total Phases: " << blocks[0].phase_num << "\n";

    machine_code_file << "\n";
    machine_code_file << "maxpc_entries (not maintained)" << "\n";
    for (int p = 0; p < blocks[0].phase_num; p++) {
        for (size_t b = 0; b < blocks.size(); b++) {
            int last_pc_val[4] = {};
            int last_vid_val[4] = {};
            std::bitset<(PC_WIDTH_SZ+VID_WIDTH_SZ)*4> pc_entry;
            for (int u = 0; u < 4; u++) {
                last_pc_val[u] = blocks[b].phase_end_pc[p][u];
                if (blocks[b].detailed_partition[u][p].empty()) 
                    last_vid_val[u] = -1; // no variable in this unit & phase
                else
                    last_vid_val[u] = blocks[b].detailed_partition[u][p].back().local_vid;

                int base_bit = (PC_WIDTH_SZ + VID_WIDTH_SZ) * u;
                for (size_t bit = 0; bit < PC_WIDTH_SZ; bit++) {
                    pc_entry[base_bit + bit] = (last_pc_val[u] >> bit) & 1;
                }
                for (size_t bit = 0; bit < VID_WIDTH_SZ; bit++) {
                    pc_entry[base_bit + PC_WIDTH_SZ + bit] = (last_vid_val[u] >> bit) & 1;
                }
            }
            machine_code_file << pc_entry.to_string();
            machine_code_file << "\t\t// ";
            machine_code_file << "Phase " << p << ", Block " << b << ": ";
            for (int u = 3; u >= 0; u--) {
                machine_code_file << "[U" << u << ": VID=" << last_vid_val[u] << " PC=" << last_pc_val[u] << "] ";
            }
            machine_code_file << "\n";
        }
    }
}

#endif // GENERATE_H