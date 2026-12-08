#!/usr/bin/env python3
"""
Benchmark script to compare performance of different sampler implementations
"""

import argparse
import time
import numpy as np
from pathlib import Path

from gibbs_sampler import load_model, GibbsSampler

try:
    from gibbs_sampler.optimized_sampler import OptimizedGibbsSampler
    HAVE_OPTIMIZED = True
except ImportError:
    HAVE_OPTIMIZED = False
    print("Warning: Numba not available, optimized sampler disabled")


def benchmark_sampler(sampler, name, num_iterations, warmup=10):
    """Benchmark a sampler implementation"""
    
    print(f"\n{'='*60}")
    print(f"Benchmarking: {name}")
    print(f"{'='*60}")
    
    # Warmup (for JIT compilation)
    print(f"Warmup ({warmup} iterations)...")
    for _ in range(warmup):
        sampler.step()
    
    # Benchmark
    print(f"Running {num_iterations} iterations...")
    start_time = time.perf_counter()
    
    energies = []
    for i in range(num_iterations):
        if hasattr(sampler, 'step'):
            energy = sampler.step()
            if isinstance(energy, float):
                energies.append(energy)
            else:
                energies.append(sampler.compute_total_energy())
        else:
            sampler.sample_variable(i % sampler.model.num_variables)
    
    end_time = time.perf_counter()
    elapsed = end_time - start_time
    
    # Compute statistics
    iters_per_sec = num_iterations / elapsed
    time_per_iter_ms = elapsed * 1000 / num_iterations
    
    final_energy = sampler.compute_total_energy()
    
    print(f"\nResults:")
    print(f"  Total time: {elapsed:.3f} seconds")
    print(f"  Iterations/second: {iters_per_sec:.1f}")
    print(f"  Time per iteration: {time_per_iter_ms:.3f} ms")
    print(f"  Final energy: {final_energy:.2f}")
    
    if energies:
        print(f"  Avg energy: {np.mean(energies):.2f}")
        print(f"  Min energy: {np.min(energies):.2f}")
    
    return {
        'name': name,
        'elapsed': elapsed,
        'iters_per_sec': iters_per_sec,
        'time_per_iter_ms': time_per_iter_ms,
        'final_energy': final_energy
    }


def main():
    parser = argparse.ArgumentParser(
        description='Benchmark Gibbs Sampler Performance',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    
    parser.add_argument('input', type=str,
                       help='Input .ggir file')
    parser.add_argument('-n', '--iterations', type=int, default=1000,
                       help='Number of benchmark iterations')
    parser.add_argument('--warmup', type=int, default=10,
                       help='Number of warmup iterations')
    parser.add_argument('-T', '--temperature', type=float, default=1.0,
                       help='Temperature')
    parser.add_argument('--max-config', action='store_true',
                       help='Use exp(+E/T) instead of exp(-E/T) for energy sampling')
    parser.add_argument('--seed', type=int, default=42,
                       help='Random seed')
    parser.add_argument('--compare', action='store_true',
                       help='Compare all implementations')
    
    args = parser.parse_args()
    
    # Load model
    print(f"Loading model from {args.input}...")
    model = load_model(args.input)
    print(f"Model: {model.num_variables} variables")
    
    # Count edges
    num_edges = 0
    for var in model.variables:
        for factor in var.factors:
            if factor.arity == 2:
                num_edges += 1
    num_edges //= 2  # Each edge counted twice
    print(f"Edges: {num_edges}")
    
    results = []
    
    # Benchmark baseline sampler
    print("\n" + "="*60)
    print("BASELINE SAMPLER (Python)")
    print("="*60)
    
    sampler_base = GibbsSampler(
        model,
        temperature=args.temperature,
        use_energy=True,
        max_config=args.max_config,
    )
    sampler_base.initialize_random(seed=args.seed)
    
    result_base = benchmark_sampler(
        sampler_base, 
        "Baseline (Python)",
        args.iterations,
        args.warmup
    )
    results.append(result_base)
    
    # Benchmark optimized sampler if available
    if HAVE_OPTIMIZED and args.compare:
        print("\n" + "="*60)
        print("OPTIMIZED SAMPLER (Numba JIT)")
        print("="*60)
        
        sampler_opt = OptimizedGibbsSampler(
            model,
            temperature=args.temperature,
            max_config=args.max_config,
        )
        sampler_opt.initialize_random(seed=args.seed)
        
        result_opt = benchmark_sampler(
            sampler_opt,
            "Optimized (Numba)",
            args.iterations,
            args.warmup
        )
        results.append(result_opt)
    
    # Summary
    print("\n" + "="*60)
    print("BENCHMARK SUMMARY")
    print("="*60)
    
    print(f"\nConfiguration:")
    print(f"  Model: {args.input}")
    print(f"  Variables: {model.num_variables}")
    print(f"  Edges: {num_edges}")
    print(f"  Iterations: {args.iterations}")
    print(f"  Temperature: {args.temperature}")
    print(f"  Max config: {args.max_config}")
    
    print(f"\nPerformance Comparison:")
    print(f"{'Implementation':<25} {'Time (s)':<12} {'Iter/s':<12} {'ms/iter':<12}")
    print("-" * 60)
    
    for result in results:
        print(f"{result['name']:<25} "
              f"{result['elapsed']:<12.3f} "
              f"{result['iters_per_sec']:<12.1f} "
              f"{result['time_per_iter_ms']:<12.3f}")
    
    if len(results) > 1:
        speedup = results[0]['elapsed'] / results[1]['elapsed']
        print(f"\nSpeedup: {speedup:.2f}x")
    
    # Throughput metrics
    print(f"\nThroughput Metrics:")
    for result in results:
        vars_per_sec = result['iters_per_sec'] * model.num_variables
        edges_per_sec = result['iters_per_sec'] * num_edges * 2  # Each edge evaluated twice per sweep
        print(f"\n{result['name']}:")
        print(f"  Variables sampled/sec: {vars_per_sec:.1f}")
        print(f"  Edge evaluations/sec: {edges_per_sec:.1f}")


if __name__ == '__main__':
    main()
