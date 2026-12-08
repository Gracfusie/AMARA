#include "Vae_tb.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    const char* timeout = Verilated::commandArgsPlusMatch("SIM_CYCLES=");
    const unsigned long budget = *timeout ? std::strtoul(timeout + 12, nullptr, 10) : 1000000;
    Vae_tb dut;
    dut.clk = 0;
    dut.rst = 1;
    dut.cycle = 0;
    dut.eval();
    for (unsigned long tick = 5; tick <= budget; tick += 5) {
        Verilated::time(tick);
        dut.cycle = tick / 10;
        dut.rst = tick < 20;
        dut.clk = !dut.clk;
        dut.eval();
        if (dut.done) {
            dut.final();
            return 0;
        }
    }
    std::fprintf(stderr, "Simulation timed out before the requested sweep count\n");
    return 1;
}
