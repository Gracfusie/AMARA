#ifndef INSTR_STRUCT_H
#define INSTR_STRUCT_H

#include <vector>
#include <bitset>
#include <cstdint>
#include <cassert>
#include <set>
#include <map>
#include <fstream>
#include <iostream>

// Forward declaration for constants (should be defined in source)

constexpr std::size_t INSTR_WIDTH_SZ = 20;
constexpr std::size_t OPCODE_WIDTH_SZ = 2;
constexpr std::size_t FUNC_WIDTH_SZ = 5;
constexpr std::size_t ADDR_WIDTH_SZ = 13;
constexpr std::size_t INSTR_EXT_WIDTH_SZ = INSTR_WIDTH_SZ + 10 + 1;
constexpr std::size_t DTT_WIDTH_SZ = 1 + 12;
constexpr std::size_t DATA_WIDTH_SZ = 16;

constexpr std::size_t PC_WIDTH_SZ = 14;
constexpr std::size_t VID_WIDTH_SZ = 10;

// // Opcode: Immediate memory address
const std::bitset<OPCODE_WIDTH_SZ> OP_IM(0b01);
const std::bitset<OPCODE_WIDTH_SZ> OP_REG(0b00);
const std::bitset<OPCODE_WIDTH_SZ> OP_CTRL(0b11);
// // Function codes
const std::bitset<FUNC_WIDTH_SZ> FUNC_DATA_READ(0b10000);

const std::bitset<FUNC_WIDTH_SZ> FUNC_SMOOTH_L(0b00000);
const std::bitset<FUNC_WIDTH_SZ> FUNC_SMOOTH_Q(0b00001);
const std::bitset<FUNC_WIDTH_SZ> FUNC_SMOOTH_P(0b00010);

const std::bitset<FUNC_WIDTH_SZ> FUNC_CTRL_BATCH_FINISH(0b01000);
const std::bitset<FUNC_WIDTH_SZ> FUNC_CTRL_ALL_FINISH(0b01001);
const std::bitset<FUNC_WIDTH_SZ> FUNC_CTRL_PHASE_END(0b01010);

extern std::map<std::string, int> config_map;

inline void read_from_config(std::ifstream& config_stream) {
	std::string key;
	std::string token;
	int value;
	while (!config_stream.eof()) {
		config_stream >> key >> token >> value;
		if (token == "=") {
			config_map[key] = value;
		}
	}
	// Debug output
	std::cout << "Read Config: " << std::endl;
	for (const auto& pair : config_map) {
		std::cout << pair.first << " = " << pair.second << std::endl;
	}
}

struct FactorFunction {
	enum class FFType {
        Data = 0,
        Lin = 1,
		Potts = 2,
		Quad = 3
    };
    FFType type;
	std::vector<int> args;
	int data_id;
	int post_dmap_daddr;
};

struct Variable {
	int id;
	int num_labels;
	bool accumulation_mode; // true for "+", false for "*"
	std::vector<FactorFunction> functions; 
	// NOTE: the args in functions can used to represent dependency edge. But.. it's not a compact representation.
	//--------------------------- Dependency Graph ---------------------------//
	std::vector<std::pair<int, int>> dependency_edge; // [target][weight]
	int instr_overhead;
	//--------------------------- Variable Scheduling Decision ---------------------------//
	int phase = -1;
	int partition = -1;
	//--------------------------- Variable Scheduling Derivation ---------------------------//
	int local_vid;
	bool is_global = 0;
	int global_vid = 0;
	//--------------------------- instruction ---------------------------//
	int instruction_size_one_batch;
	std::vector<std::bitset<INSTR_WIDTH_SZ>> instructions;
	std::vector<std::string> instr_pseudo_refer;
};

struct DataMemVec {
	int data_id;
	// std::pair<int, int> data_info; // <entry_num, vector_width>
	std::vector<double> data;
	//--------------------------- DataMemVec Mapping ---------------------------//
	// int target_aggregation;
	// int datamem_address;
	// NOTE: in BN, same DataMemVec may be used by multiple variables, so we bind target infomation to FactorFunction. The problem is: each time a DataMemVec is used, it may be used in different dimension expansion.
	// In BN we know that the same DPT is always used by a fixed group of variables. So in practical use, we adopt the convention that table is organized in variable index ascending order (except the dimension of variable that is to be sampled).
	// But in some cases when factor function is implemented as "LUT", this assumption may not hold. In this case, in IR the permutation information should be provided.
};

struct Aggregation {
	int single_unit_num;
	// The spatial unit num in this aggregation, it's no more than 16(modify to 8). If the label num of a variable exceeds this, the energy computation (and sampling?) will be split into multiple batches.
	int coloring_num;
	// the number of phases. (it should be globally same for all aggregations)
	int datamem_ptr = 0;
	int volume = 0;
	// pointer to the next available data memory address in this aggregation. (it should not exceed 1024-the size of sub-data memory)
	std::vector<std::vector<std::bitset<INSTR_EXT_WIDTH_SZ>>> instr_mem;
	std::vector<std::bitset<DTT_WIDTH_SZ>> dtt_mem; 
	std::vector<std::vector<std::bitset<DATA_WIDTH_SZ>>> data_mem;
	std::vector<std::vector<std::string>> instr_pseudo_refer;
	std::vector<std::vector<double>> data_real_refer;
};

struct Block {
	struct Pack {
		int local_vid;
		int pack_size; 
		// int pack_index;
		
		int pack_occupy_cycle;
		// std::vector<std::bitset<INSTR_EXT_WIDTH_SZ>> instructions;
		std::vector<std::bitset<INSTR_WIDTH_SZ>> instructions;
			std::vector<std::string> instr_pseudo_refer;
		int pack_pc_addr;

		
		std::vector<std::bitset<DATA_WIDTH_SZ>> data_0;
			std::vector<std::string> data_0_real_refer;
		std::vector<std::bitset<DATA_WIDTH_SZ>> data_1;
			std::vector<std::string> data_1_real_refer;
		// this two is only for checking purpose now.
		int pack_data_addr;
		int pack_occupy_data;
		// and the precise data address is moved to "Variable>Function"

		// NOTE: 'pack occupy cycle' is multiply counted, 'pack occupy data' is single entry occupy
	};
	std::vector<std::vector<std::vector<Pack>>> detailed_partition; // [Energy Unit][Phase][Time Serial Pack]

	std::vector<int> local_vid_mapto_global_vid;
	// std::vector<Pack*> local_vid_mapto_pack;
	std::vector<std::tuple<int, int, int>> local_vid_mapto_pack;
	// Pitfall! Point to element in vector, which may be invalidated after vector resize!
	std::vector<std::bitset<DTT_WIDTH_SZ>> dtt;
	std::vector<std::vector<int>> buffer_var_id; // [Phase][array of var id]
	std::vector<std::vector<int>> phase_end_pc; // [Phase][Unit]
	int phase_num;
	int variable_num;
};

extern std::vector<Variable> variables;
extern std::vector<DataMemVec> datamem_content;
extern std::vector<Aggregation> aggregations;
extern std::vector<Block> blocks;

#endif // INSTR_STRUCT_H
