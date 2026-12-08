#!/usr/bin/env python3
"""
Graph to IR Converter for Ising Model
Converts Gset graph format to custom IR format for partial sampling
"""

import sys
from collections import defaultdict


def parse_graph_file(filename):
    """
    Parse Gset graph file format:
    First line: n m (number of vertices, number of edges)
    Following lines: u v w (edge from u to v with weight w)
    
    Returns:
        n: number of vertices
        edges: list of tuples (u, v, w)
    """
    with open(filename, 'r') as f:
        # Read first line for graph metadata
        first_line = f.readline().strip().split()
        n = int(first_line[0])
        m = int(first_line[1])
        
        # Read edges
        edges = []
        for line in f:
            parts = line.strip().split()
            if len(parts) >= 3:
                u = int(parts[0])
                v = int(parts[1])
                w = int(parts[2])
                edges.append((u, v, w))
        
        return n, edges


def generate_ir(n, edges, label_num=2, output_file=None):
    """
    Generate IR from graph data.
    
    Args:
        n: number of vertices
        edges: list of edge tuples (u, v, w)
        label_num: number of labels for each VP (default 2 for Ising)
        output_file: output file path, if None prints to stdout
    """
    # Build adjacency list with weights
    # adj[u] = [(v1, w1), (v2, w2), ...]
    adj = defaultdict(list)
    
    for u, v, w in edges:
        # Each edge creates a pairwise potential
        adj[u].append((v, w))
        adj[v].append((u, w))
    
    # Generate IR output
    lines = []
    
    # Generate VP definitions for each vertex
    # Vertices in Gset are 1-indexed, convert to 0-indexed for IR
    for vertex_id in range(1, n + 1):
        ir_index = vertex_id - 1  # Convert to 0-indexed
        
        # VP header: VP(index) label_num */+
        # Use * for regular variables
        lines.append(f"VP({ir_index}) {label_num} +")
        
        # Add unary factor (self potential) if needed
        # For pure Ising model, we might not need this, or set to uniform
        
        # Add pairwise factors for each neighbor
        neighbors = adj[vertex_id]
        for neighbor, weight in neighbors:
            neighbor_ir = neighbor - 1  # Convert to 0-indexed
            # Format: 2 Potts(weight) neighbor_index $
            lines.append(f"2 Potts({weight}) {neighbor_ir} $")
    
    # Optional: Add data dimension definitions at the end
    # This depends on your IR spec, adding as comment for now
    # lines.append("")
    # for vertex_id in range(1, n + 1):
    #     ir_index = vertex_id - 1
    #     lines.append(f"D{ir_index} {label_num}")
    
    # Output
    output_text = '\n'.join(lines)
    
    if output_file:
        with open(output_file, 'w') as f:
            f.write(output_text)
        print(f"IR generated and saved to {output_file}")
    else:
        print(output_text)
    
    return output_text


def main():
    if len(sys.argv) < 2:
        print("Usage: python graph_to_ir.py <graph_file> [output_file]")
        print("\nExample:")
        print("  python graph_to_ir.py G2 G2.ggir")
        print("  python graph_to_ir.py G2  (prints to stdout)")
        sys.exit(1)
    
    input_file = sys.argv[1]
    output_file = sys.argv[2] if len(sys.argv) > 2 else None
    
    try:
        # Parse graph
        print(f"Parsing graph from {input_file}...", file=sys.stderr)
        n, edges = parse_graph_file(input_file)
        print(f"Graph has {n} vertices and {len(edges)} edges", file=sys.stderr)
        
        # Generate IR
        print(f"Generating IR...", file=sys.stderr)
        generate_ir(n, edges, label_num=2, output_file=output_file)
        
        if not output_file:
            print("\n(Use second argument to save to file)", file=sys.stderr)
        
    except FileNotFoundError:
        print(f"Error: File '{input_file}' not found", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
