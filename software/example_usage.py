#!/usr/bin/env python3
"""
Example usage of the Gibbs sampler library
"""

import numpy as np
import json
import os
from datetime import datetime
from pathlib import Path

from gibbs_sampler import load_model, GibbsSampler
from gibbs_sampler.temperature_schedule import LinearCooling


def example_basic_sampling():
    """Basic example of loading a model and running sampling"""
    print("="*60)
    print("Example 1: Basic Sampling")
    print("="*60)

    model_name = "maxcut_G59"
    temperature_schedule_name = "lin_2.0_0.5"
    iterations = 100
    model_file = "../compiler/frontend_gen/" + model_name + ".ggir"

    # prepare config for logging
    config = {
        'model_name': model_name,
        'model_file': model_file,
        'temperature_schedule': temperature_schedule_name,
        'iterations': iterations,
        'seed': 233
    }

    # create output directory and timestamped logfile
    def make_log_file(app_name, cfg):
        out_dir = Path(__file__).resolve().parent / 'out'
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        fname = f"{app_name}_{ts}.log"
        path = out_dir / fname
        with open(path, 'w') as f:
            f.write(json.dumps(cfg, indent=2))
            f.write('\n\n')
        return str(path)

    logfile = make_log_file(model_name, config)
    
    # Load model from GGIR file
    print(f"\nLoading model from {model_file}...")
    
    try:
        model = load_model(model_file)
        print(f"✓ Model loaded successfully")
        print(f"  Variables: {model.num_variables}")
        print(f"  Data dimensions: {len(model.data_dimensions)}")
    except FileNotFoundError:
        print(f"✗ File not found.")
        return
    
    # Create sampler
    print("\nCreating Gibbs sampler...")
    schedule = LinearCooling(initial_temp=2.0, final_temp=0.1, total_iterations=iterations)
    sampler = GibbsSampler(model, temperature=1.0, temperature_schedule=schedule, log_file=logfile)
    sampler.initialize_random(seed=233)
    
    print(f"Initial energy: {sampler.compute_total_energy():.4f}")
    
    # Run sampling
    print(f"\nRunning sampling ({iterations} iterations)...")
    samples = sampler.run(num_iterations=iterations, burn_in=0)
    
    print(f"Final energy: {sampler.energy_trajectory[-1]:.4f}")
    # find the minimum energy observed
    min_energy = min(sampler.energy_trajectory)
    print(f"Minimum energy observed: {min_energy:.4f}")
    print(f"Collected {len(samples)} samples")

    sampler.plot_energy_trajectory(dataset_name=model_name, temperature_sche=temperature_schedule_name, iterations=iterations)


def example_with_monitoring():
    """Example with custom monitoring callback"""
    print("\n" + "="*60)
    print("Example 2: Sampling with Energy Monitoring")
    print("="*60)
    
    model_file = "../Benchmark/Gset/G2.ggir"
    
    try:
        model = load_model(model_file)
    except FileNotFoundError:
        print(f"File not found: {model_file}")
        return
    
    sampler = GibbsSampler(model, temperature=1.0)
    sampler.initialize_random(seed=123)
    
    # Track energy over time
    energy_history = []
    
    def energy_callback(iteration, state, sampler):
        energy = sampler.compute_total_energy()
        energy_history.append(energy)
        if iteration % 5 == 0:
            print(f"  Iter {iteration:3d}: Energy = {energy:.4f}")
    
    print("\nRunning with energy monitoring...")
    samples = sampler.run(
        num_iterations=20,
        burn_in=10,
        callback=energy_callback
    )
    
    print(f"\nEnergy statistics:")
    print(f"  Min: {min(energy_history):.4f}")
    print(f"  Max: {max(energy_history):.4f}")
    print(f"  Mean: {np.mean(energy_history):.4f}")


def example_temperature_comparison():
    """Example comparing different temperatures"""
    print("\n" + "="*60)
    print("Example 3: Temperature Comparison")
    print("="*60)
    
    model_file = "../Benchmark/Gset/G2.ggir"
    
    try:
        model = load_model(model_file)
    except FileNotFoundError:
        print(f"File not found: {model_file}")
        return
    
    temperatures = [0.5, 1.0, 2.0]
    
    print("\nComparing different temperatures...")
    for temp in temperatures:
        sampler = GibbsSampler(model, temperature=temp)
        sampler.initialize_random(seed=42)
        
        initial_energy = sampler.compute_total_energy()
        
        samples = sampler.run(num_iterations=20, burn_in=10)
        
        final_energy = sampler.compute_total_energy()
        
        print(f"\nT={temp}:")
        print(f"  Initial energy: {initial_energy:.4f}")
        print(f"  Final energy: {final_energy:.4f}")
        print(f"  Energy reduction: {initial_energy - final_energy:.4f}")


def example_label_distribution():
    """Example analyzing label distributions"""
    print("\n" + "="*60)
    print("Example 4: Label Distribution Analysis")
    print("="*60)
    
    model_file = "../Benchmark/Gset/G2.ggir"
    
    try:
        model = load_model(model_file)
    except FileNotFoundError:
        print(f"File not found: {model_file}")
        return
    
    sampler = GibbsSampler(model, temperature=1.0)
    sampler.initialize_random(seed=42)
    
    print("\nRunning sampling to collect label statistics...")
    samples = sampler.run(num_iterations=100, burn_in=20, thin=2)
    
    print(f"\nAnalyzing label distributions (first 5 variables):")
    for i in range(min(5, model.num_variables)):
        var = model.get_variable(i)
        label_counts = np.bincount(samples[:, i], minlength=var.num_labels)
        label_probs = label_counts / len(samples)
        
        print(f"\nVP({i}):")
        for label, prob in enumerate(label_probs):
            print(f"  Label {label}: {prob:.3f} ({int(label_counts[label])} samples)")


def example_custom_factor():
    """Example of registering a custom factor function"""
    print("\n" + "="*60)
    print("Example 5: Custom Factor Function")
    print("="*60)
    
    from gibbs_sampler import FactorFunction
    
    class ExponentialFactor(FactorFunction):
        """Custom factor: exp(-λ * |diff|)"""
        def __init__(self, lambda_param):
            self.lambda_param = float(lambda_param)
        
        def evaluate(self, labels, **kwargs):
            if len(labels) != 2:
                return 0.0
            diff = abs(labels[0] - labels[1])
            return np.exp(-self.lambda_param * diff)
    
    print("\nCustom factor function defined: ExponentialFactor")
    print("  E(x_i, x_j) = exp(-λ * |x_i - x_j|)")
    
    # Note: To use this, you would need to modify the GGIR file
    # to include factors of type "Exponential(lambda)"
    
    print("\nTo use in sampler:")
    print("  sampler.register_factor('Exponential', lambda p: ExponentialFactor(p))")


def main():
    """Run all examples"""
    print("╔" + "="*58 + "╗")
    print("║" + " "*18 + "GIBBS SAMPLER EXAMPLES" + " "*18 + "║")
    print("╚" + "="*58 + "╝")
    
    try:
        example_basic_sampling()
        # example_with_monitoring()
        # example_temperature_comparison()
        # example_label_distribution()
        # example_custom_factor()
    except Exception as e:
        print(f"\nError in examples: {e}")
        import traceback
        traceback.print_exc()
    
    print("\n" + "="*60)
    print("Examples completed!")
    print("="*60)
    print("\nFor full usage, see: python main.py --help")


if __name__ == '__main__':
    main()
