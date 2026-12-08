#include "ImageProcess.h"
#include <iostream>
#include <fstream>

int main(int argc, char **argv) {
    if (argc < 3) {
        std::cerr << "Usage: " << argv[0] << " <leftPath> <rightPath>" << std::endl;
        return 1;
    }
	std::ofstream dout("compile_gen/ir/mrf_sm_32x64_data.bin", std::ios::binary);
    std::string leftpath = argv[1];
    std::string rightpath = argv[2];

    process_images(disparity_0, 23, 30, leftpath, rightpath);
    process_images(disparity_1, 23 + 32, 30, leftpath, rightpath);

    for (size_t vid = 0; vid < disparity_0.size(); ++vid) {
        for (size_t l = 0; l < disparity_0[vid].size(); ++l) {
            dout.write(reinterpret_cast<const char*>(&disparity_0[vid][l]), sizeof(double));
        }
    }
}