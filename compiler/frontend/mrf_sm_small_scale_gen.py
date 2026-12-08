
import sys

def generate_gibbs_ir_code(output_file):
    code = ""
    rows = 64
    cols = 32
    with open(output_file, "w") as f:
        for i in range(rows):
            for j in range(cols):
                code = ""
                var_num = i * cols + j
                code += f"VP({var_num}) 8 +\n"
                
                # Data Term
                code += f"1 Data(D{var_num}) $\n"
                
                # Smooth Term
                if j > 0:
                    left_var = var_num - 1
                    code += f"2 Lin $ {left_var}\n"
                if j < cols - 1:
                    right_var = var_num + 1
                    code += f"2 Lin $ {right_var}\n"
                if i > 0:
                    top_var = var_num - cols
                    code += f"2 Lin $ {top_var}\n"
                if i < rows - 1:
                    bottom_var = var_num + cols
                    code += f"2 Lin $ {bottom_var}\n"
                f.write(code)
        f.write("\n")
        f.write(f"D* {1} {8} {64*32}\n")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python mrf_sm_16x32.py <output_file>")
        sys.exit(1)
    output_file = sys.argv[1]
    generate_gibbs_ir_code(output_file)