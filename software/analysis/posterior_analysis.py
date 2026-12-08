"""Bayesian Network posterior analysis with histogram and marginal computation."""

from pathlib import Path
from typing import Optional, Dict
import numpy as np
import matplotlib.pyplot as plt
import json
import re


def compute_label_marginals(samples: np.ndarray) -> np.ndarray:
    """
    Compute marginal probability distributions for each variable.
    
    Args:
        samples: Array of shape (num_samples, num_variables) with integer labels
        
    Returns:
        Array of shape (num_variables, max_label+1) with normalized counts
    """
    num_samples, num_variables = samples.shape
    
    # Determine max label for each variable
    max_labels = np.max(samples, axis=0)
    
    # Compute marginals for each variable
    marginals_list = []
    for var_idx in range(num_variables):
        num_labels = max_labels[var_idx] + 1
        label_counts = np.bincount(samples[:, var_idx], minlength=num_labels)
        label_probs = label_counts / num_samples
        marginals_list.append(label_probs)
    
    # Pad to same length for rectangular array
    max_num_labels = max(len(m) for m in marginals_list)
    marginals = np.zeros((num_variables, max_num_labels))
    for var_idx, marg in enumerate(marginals_list):
        marginals[var_idx, :len(marg)] = marg
    
    return marginals


def compute_posterior_statistics(samples: np.ndarray, 
                                 energy_trajectory: Optional[np.ndarray] = None) -> Dict:
    """
    Compute posterior statistics from samples.
    
    Args:
        samples: Array of shape (num_samples, num_variables) with integer labels
        energy_trajectory: Optional array of energy values for each sample
        
    Returns:
        Dictionary with posterior statistics
    """
    num_samples, num_variables = samples.shape
    
    # Compute marginal distributions
    marginals = compute_label_marginals(samples)
    
    # Compute mode (most likely label) for each variable
    modes = np.argmax(marginals, axis=1)
    
    # Compute posterior probabilities of modes
    mode_probs = np.array([marginals[i, modes[i]] for i in range(num_variables)])
    
    # Compute entropy for each variable (uncertainty measure)
    # H(X) = -sum(p_i * log(p_i))
    entropies = []
    for var_idx in range(num_variables):
        marg = marginals[var_idx]
        marg_nonzero = marg[marg > 0]
        entropy = -np.sum(marg_nonzero * np.log(marg_nonzero))
        entropies.append(entropy)
    entropies = np.array(entropies)
    
    stats = {
        'num_samples': num_samples,
        'num_variables': num_variables,
        'marginals': marginals,
        'modes': modes.tolist(),
        'mode_probabilities': mode_probs.tolist(),
        'entropies': entropies.tolist(),
        'mean_entropy': float(np.mean(entropies)),
        'max_entropy': float(np.max(entropies)),
        'min_entropy': float(np.min(entropies)),
    }
    
    # Add energy statistics if available
    if energy_trajectory is not None and len(energy_trajectory) > 0:
        stats['energy_stats'] = {
            'mean_energy': float(np.mean(energy_trajectory)),
            'std_energy': float(np.std(energy_trajectory)),
            'min_energy': float(np.min(energy_trajectory)),
            'max_energy': float(np.max(energy_trajectory)),
        }
    
    return stats


def plot_variable_histograms(samples: np.ndarray, 
                             output_dir: Path,
                             max_vars_per_plot: int = 16,
                             prefix: str = "posterior") -> None:
    """
    Create histogram plots for variable label distributions.
    
    Args:
        samples: Array of shape (num_samples, num_variables) with integer labels
        output_dir: Directory to save plots
        max_vars_per_plot: Maximum variables per subplot grid
        prefix: Prefix for output file names
    """
    num_variables = samples.shape[1]
    marginals = compute_label_marginals(samples)
    
    # Create multiple figures if needed
    num_plots_needed = (num_variables + max_vars_per_plot - 1) // max_vars_per_plot
    grid_size = int(np.ceil(np.sqrt(max_vars_per_plot)))
    
    for plot_idx in range(num_plots_needed):
        start_var = plot_idx * max_vars_per_plot
        end_var = min((plot_idx + 1) * max_vars_per_plot, num_variables)
        vars_in_plot = end_var - start_var
        
        # Create subplot grid
        actual_grid = int(np.ceil(np.sqrt(vars_in_plot)))
        fig, axes = plt.subplots(actual_grid, actual_grid, figsize=(12, 10))
        fig.suptitle(f'Variable Label Distributions ({start_var}-{end_var-1})')
        
        if actual_grid == 1 and vars_in_plot == 1:
            axes = np.array([axes]).reshape(1, 1)
        elif actual_grid == 1:
            axes = axes.reshape(1, -1)
        else:
            axes = axes.flatten()
        
        for plot_pos, var_idx in enumerate(range(start_var, end_var)):
            ax = axes[plot_pos]
            marg = marginals[var_idx]
            labels = np.arange(len(marg))
            
            ax.bar(labels, marg, edgecolor='black', alpha=0.7)
            ax.set_xlabel('Label')
            ax.set_ylabel('Probability')
            ax.set_title(f'Variable {var_idx}')
            ax.tick_params(axis='x', rotation=45)
            
        # Hide remaining subplots
        for plot_pos in range(vars_in_plot, len(axes)):
            axes[plot_pos].set_visible(False)
        
        plt.tight_layout()
        
        if num_plots_needed == 1:
            output_file = output_dir / f"{prefix}_histograms.png"
        else:
            output_file = output_dir / f"{prefix}_histograms_part{plot_idx+1}.png"
        
        plt.savefig(output_file, dpi=100)
        print(f"  Saved histogram plot: {output_file}")
        plt.close()


def plot_marginal_heatmap(samples: np.ndarray,
                          output_dir: Path,
                          prefix: str = "posterior",
                          max_vars: int = 100) -> None:
    """
    Create heatmap of marginal probabilities across variables.
    
    Args:
        samples: Array of shape (num_samples, num_variables) with integer labels
        output_dir: Directory to save plots
        prefix: Prefix for output file names
        max_vars: Maximum number of variables to show in heatmap
    """
    marginals = compute_label_marginals(samples)
    num_variables = marginals.shape[0]
    
    # Limit to max_vars for readability
    if num_variables > max_vars:
        display_vars = np.linspace(0, num_variables-1, max_vars, dtype=int)
        display_marginals = marginals[display_vars]
        var_labels = [str(i) for i in display_vars]
    else:
        display_marginals = marginals
        var_labels = [str(i) for i in range(num_variables)]
    
    fig, ax = plt.subplots(figsize=(14, max(8, len(var_labels) // 5)))
    
    # Transpose for better visualization (variables as rows, labels as columns)
    im = ax.imshow(display_marginals, aspect='auto', cmap='viridis', interpolation='nearest')
    
    ax.set_xlabel('Label')
    ax.set_ylabel('Variable')
    ax.set_title('Posteriori Marginal Probabilities (Variables × Labels)')
    
    # Set y-ticks
    ax.set_yticks(range(len(var_labels)))
    ax.set_yticklabels(var_labels, fontsize=8)
    
    plt.colorbar(im, ax=ax, label='Probability')
    plt.tight_layout()
    
    output_file = output_dir / f"{prefix}_marginal_heatmap.png"
    plt.savefig(output_file, dpi=100)
    print(f"  Saved marginal heatmap: {output_file}")
    plt.close()


def save_posterior_json(samples: np.ndarray,
                       output_dir: Path,
                       energy_trajectory: Optional[np.ndarray] = None,
                       prefix: str = "posterior") -> None:
    """
    Save posterior statistics and marginals to JSON.
    
    Args:
        samples: Array of shape (num_samples, num_variables) with integer labels
        output_dir: Directory to save JSON files
        energy_trajectory: Optional array of energy values
        prefix: Prefix for output file names
    """
    stats = compute_posterior_statistics(samples, energy_trajectory)
    
    # Convert numpy arrays to lists for JSON serialization
    marginals_dict = {}
    for var_idx in range(stats['num_variables']):
        nonzero_labels = np.nonzero(stats['marginals'][var_idx])[0]
        marginals_dict[str(var_idx)] = {
            str(int(label)): float(stats['marginals'][var_idx, label])
            for label in nonzero_labels
        }
    
    output_dict = {
        'metadata': {
            'num_samples': stats['num_samples'],
            'num_variables': stats['num_variables'],
        },
        'posterior_summary': {
            'modes': stats['modes'],
            'mode_probabilities': stats['mode_probabilities'],
            'variable_entropies': stats['entropies'],
            'mean_entropy': stats['mean_entropy'],
            'max_entropy': stats['max_entropy'],
            'min_entropy': stats['min_entropy'],
        },
        'marginal_distributions': marginals_dict,
    }
    
    if 'energy_stats' in stats:
        output_dict['energy_statistics'] = stats['energy_stats']
    
    output_file = output_dir / f"{prefix}_posterior.json"
    with open(output_file, 'w') as f:
        json.dump(output_dict, f, indent=2)
    
    print(f"  Saved posterior statistics: {output_file}")


def analyze_posterior(samples: np.ndarray,
                     output_dir: Path,
                     energy_trajectory: Optional[np.ndarray] = None,
                     prefix: str = "posterior") -> Dict:
    """
    Complete posterior analysis pipeline.
    
    Args:
        samples: Array of shape (num_samples, num_variables) with integer labels
        output_dir: Directory to save analysis outputs
        energy_trajectory: Optional array of energy values for each sample
        prefix: Prefix for output file names
        
    Returns:
        Dictionary with posterior statistics
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"\n[POSTERIOR ANALYSIS]")
    print(f"  Input shape: {samples.shape}")
    print(f"  Analyzing {samples.shape[0]} samples × {samples.shape[1]} variables")
    
    # Compute statistics
    stats = compute_posterior_statistics(samples, energy_trajectory)
    print(f"  Mean variable entropy: {stats['mean_entropy']:.4f}")
    if 'energy_stats' in stats:
        print(
            f"  Energy range: {stats['energy_stats']['min_energy']:.4f} "
            f"to {stats['energy_stats']['max_energy']:.4f}"
        )
    else:
        print("  Energy range: skipped (use_energy=false or no energy trajectory)")
    
    # Generate outputs
    print(f"\n  Generating visualizations and statistics...")
    plot_variable_histograms(samples, output_dir, prefix=prefix)
    plot_marginal_heatmap(samples, output_dir, prefix=prefix)
    save_posterior_json(samples, output_dir, energy_trajectory, prefix=prefix)
    
    print(f"  Posterior analysis complete")
    return stats


def load_bif_variable_names(bif_path: Path | str, expected_num_variables: Optional[int] = None) -> Optional[list[str]]:
    """Parse variable names from a BIF file in declaration order."""
    path = Path(bif_path)
    if not path.is_file():
        return None

    var_rg = re.compile(r"^\s*variable\s+([A-Za-z_][A-Za-z0-9_]*)\s*\{")
    names: list[str] = []
    try:
        with path.open("r", encoding="utf-8") as f:
            for raw in f:
                m = var_rg.match(raw)
                if m:
                    names.append(m.group(1))
    except OSError:
        return None

    if not names:
        return None

    if expected_num_variables is not None and len(names) != expected_num_variables:
        return None
    return names


def print_posterior_summary(
    stats: Dict,
    indent: str = "",
    top_n: int = 10,
    variable_names: Optional[list[str]] = None,
) -> None:
    """
    Print summary of posterior analysis.

    Args:
        stats: Dictionary returned from compute_posterior_statistics
        indent: Indentation string for output
        top_n: Number of top uncertain variables to show
        variable_names: Optional variable names aligned with sample columns
    """
    print(f"{indent}POSTERIOR SUMMARY:")
    print(f"{indent}  Samples: {stats['num_samples']}, Variables: {stats['num_variables']}")
    print(f"{indent}  Mean entropy: {stats['mean_entropy']:.4f}")

    valid_names = (
        variable_names
        if variable_names is not None and len(variable_names) == stats['num_variables']
        else None
    )

    # Print full posterior distribution for each variable.
    print(f"{indent}  Per-variable posterior distributions:")
    marginals = np.asarray(stats['marginals'])
    for var_idx in range(stats['num_variables']):
        var_display = valid_names[var_idx] if valid_names is not None else f"Var{var_idx}"
        row = marginals[var_idx]
        nonzero_indices = np.nonzero(row > 0.0)[0]
        if nonzero_indices.size == 0:
            label_prob_parts = ["L0=0.0000"]
        else:
            max_label = int(nonzero_indices[-1])
            label_prob_parts = [f"L{label}={row[label]:.4f}" for label in range(max_label + 1)]
        entropy = stats['entropies'][var_idx]
        print(f"{indent}    {var_display} (idx={var_idx}, H={entropy:.4f}): " + ", ".join(label_prob_parts))

    if 'energy_stats' in stats:
        energy_stats = stats['energy_stats']
        print(f"{indent}  Energy: μ={energy_stats['mean_energy']:.4f}, σ={energy_stats['std_energy']:.4f}")
        print(f"{indent}         min={energy_stats['min_energy']:.4f}, max={energy_stats['max_energy']:.4f}")


if __name__ == "__main__":
    # Example usage
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python posterior_analysis.py <samples.npy> [energy_trajectory.npy]")
        sys.exit(1)
    
    samples_path = Path(sys.argv[1])
    energy_path = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    
    if not samples_path.exists():
        print(f"Error: {samples_path} not found")
        sys.exit(1)
    
    samples = np.load(samples_path)
    energy_trajectory = np.load(energy_path) if energy_path and energy_path.exists() else None
    
    output_dir = samples_path.parent / "analysis"
    analyze_posterior(samples, output_dir, energy_trajectory, prefix=samples_path.stem)
