#include <iostream>
#include <vector>
#include <string>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/core.hpp>
#include <opencv2/highgui.hpp>
#include "ImageProcess.h"

std::vector<std::pair<int, int>> d = {
    {-1, 0}, // up
    {0, -1}, // left
    {0, 1},  // right
    {1, 0}   // down
};

Image::Image(const std::string& filename) {
    cv::Mat img = cv::imread(filename, cv::IMREAD_COLOR);
    if (img.empty()) {
        throw std::runtime_error("Could not open or find the image: " + filename);
    }
    width = img.cols;
    height = img.rows;
    for (int h = 0; h < height; h++) {
        for (int w = 0; w < width; w++) {
            cv::Vec3b pixel = img.at<cv::Vec3b>(h, w);
            pixels.push_back(std::make_tuple(pixel[2], pixel[1], pixel[0])); // BGR to RGB
        }
    }
}

std::tuple<int,int,int> Image::get_pixel(int x, int y) const {
    if (x < 0 || x >= height || y < 0 || y >= width) {
        throw std::out_of_range("Pixel coordinates out of bounds");
    }
    return pixels[x * width + y];
}


std::vector<std::vector<double>> disparity_0;
std::vector<std::vector<double>> disparity_1;
// d0: pixel; d1: disparity move -> disparity value


void process_images(std::vector<std::vector<double>>& disparity, int base_x, int base_y, const std::string& left_path, const std::string& right_path)
{
    Image left_image(left_path);
    Image right_image(right_path);
    // int base_x = 23;
    // int base_y = 30;
    int block_height = 32;
    int block_width = 32;

    disparity.resize(block_height * block_width, std::vector<double>(8, 0.0));

    for (int x = base_x; x < base_x + block_height; x++) {
        for (int y = base_y; y < base_y + block_width; y++) {
            for (int d_index = 0; d_index < 8; d_index++) {
                auto left_pixel = left_image.get_pixel(x, y + d_index);
                auto right_pixel = right_image.get_pixel(x, y);
                double diff = 0.0;
                diff += std::abs(std::get<0>(left_pixel) - std::get<0>(right_pixel));
                diff += std::abs(std::get<1>(left_pixel) - std::get<1>(right_pixel));
                diff += std::abs(std::get<2>(left_pixel) - std::get<2>(right_pixel));
                disparity[(x - base_x) * block_width + (y - base_y)][d_index] = diff / 5.0;
                assert(diff < 5*(1<<8));
            }
        }
    }
}