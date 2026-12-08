#ifndef IMAGE_PROCESS_H
#define IMAGE_PROCESS_H

#include <vector>
#include <string>


extern std::vector<std::vector<double>> disparity_0;
extern std::vector<std::vector<double>> disparity_1;

struct Image {
    std::vector<std::tuple<int,int,int>> pixels;
    int width;
    int height;

    Image(const std::string& filename);
    std::tuple<int,int,int> get_pixel(int x, int y) const;
};

void process_images(std::vector<std::vector<double>>& disparity, int base_x, int base_y, const std::string& left_path, const std::string& right_path);

#endif