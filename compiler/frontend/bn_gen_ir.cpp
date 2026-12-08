#include "bif_parser.h"
#include <iostream>
#include <fstream>

#define MAX_SHOWING_DATA 20

int main(int argc, char **argv) {
	if (argc < 4) {
		std::cerr << "Usage: " << argv[0] << " <input BIF> <output DATABIN> <output GGIR>" << std::endl;
		return 1;
	}

	std::string input_bif = argv[1];
	std::string output_databin = argv[2];
	std::string output_ggir = argv[3];

	std::cerr << "Reading BIF from: " << input_bif << std::endl;
	NetData net = bif_parser_read(input_bif);
	std::cerr << "BIF parsed successfully." << std::endl;
    // std::ofstream out("compile_gen/ir/bn_asia.ggir");
	std::ofstream dout(output_databin, std::ios::binary);
	std::ofstream fout(output_ggir);

	// std::cout << "var_string <=> index:" << std::endl;
	// for (auto& kv : net.var_mapto_index) {
	// 	std::cout << kv.first << ": " << kv.second << std::endl;
	// 	assert(net.index_to_var[kv.second] == kv.first);
	// }
	// std::cout << "var_state_space:" << std::endl;
	// for (int i = 0; i < net.type_name_mapto_label.size(); i++) {
	// 	std::cout << net.index_to_var[i] << " (size " << net.var_type_name[i].size() << "): ";
	// 	for (auto& kvl : net.type_name_mapto_label[i]) {
	// 		std::cout << kvl.first << "->" << kvl.second << ", ";
	// 		assert(net.var_type_name[i][kvl.second] == kvl.first);
	// 	}
	// 	std::cout << std::endl;
	// }

	// std::cout << "CPT:" << std::endl;
	// for (auto& cpt : net.prob_tables) {
	// 	std::cout << net.index_to_var[&cpt - &net.prob_tables[0]] << " | parent variables: ";
	// 	for (int p : cpt.parents) std::cout << net.index_to_var[p] << ",";
	// 	std::cout << std::endl;
	// 	for (auto& row : cpt.table) {
	// 		for (double v : row) std::cout << v << ", ";
	// 		std::cout << std::endl;
	// 	}
	// }

    for (size_t vid = 0; vid < net.index_to_var.size(); ++vid) {
        fout << "VP(" << vid << ") ";
        fout << net.var_type_name[vid].size() << " *" << std::endl;

		// factor: self probability
		int degree = net.prob_tables[vid].parents.size() + 1;
		// int d_entries = net.prob_tables[vid].expected_entries;
		// out << degree << " Data(D" << vid << ":" << d_entries << ")";
		fout << degree << " Data(D" << vid << ")";
		fout << " $";
		for (int p : net.prob_tables[vid].parents) {
			fout << " " << p;
		}
		fout << std::endl;

		// factor: child probability
		for (int c : net.childs[vid]) {
			int degree = net.prob_tables[c].parents.size() + 1;
			// int d_entries = net.prob_tables[c].expected_entries;
			// out << degree << " Data(D" << c << ":" << d_entries << ")";
			fout << degree << " Data(D" << c << ")";
			fout << " " << c;
			for (int cp : net.prob_tables[c].parents) {
				if (cp == (int)vid) {
					fout << " $";
				}
				else fout << " " << cp;
			}
			fout << std::endl;
		}
    }

	// part for data
	// data is output with binary format: no prefix control, directly write the raw double array. when loading, the size information is known from IR.
	fout << std::endl;
	std::cout << "# Data Preview #" << std::endl;
	for (size_t vid = 0; vid < net.index_to_var.size(); ++vid) {
		int d_size = net.prob_tables[vid].expected_values;
		std::cout << "D" << vid << ": " << std::endl;
		fout << "D" << vid << " " << d_size << /*" " << net.var_type_name[vid].size() <<*/ std::endl;
		for (int d = 0; d < d_size; ++d) {
			std::cout << net.prob_tables[vid].table[d] << ", ";
			dout.write(reinterpret_cast<const char*>(&net.prob_tables[vid].table[d]), sizeof(double));
		}
		if (d_size > MAX_SHOWING_DATA) {
			std::cout << "... (total " << d_size << " entries)" << std::endl;
		}
		// for (int e = 0; e < d_entries; ++e) {
		// 	for (size_t l = 0; l < net.var_type_name[vid].size(); ++l) {
		// 		if (l) std::cout << ", ";
		// 		std::cout << net.prob_tables[vid].table[e][l];
		// 		dout.write(reinterpret_cast<const char*>(&net.prob_tables[vid].table[e][l]), sizeof(double));
		// 	} 
		// 	std::cout << std::endl;
		// }
		std::cout << std::endl;
	}

	return 0;
}
