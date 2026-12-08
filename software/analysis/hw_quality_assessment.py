"""
Hardware quantization quality assessment by comparing HW posteriors to exact inference.
Computes MSE, Total Variation distance, JS divergence, and ESS metrics.
"""

import numpy as np
from pathlib import Path
from typing import Dict, Tuple, Optional, Any
import json
import warnings

try:
    import pyagrum as gum
    PYAGRUM_AVAILABLE = True
except ImportError:
    PYAGRUM_AVAILABLE = False
    warnings.warn("pyagrum not available; exact inference comparison disabled")


def _normalize_dist(p: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    """Safely normalize probability distribution."""
    p = np.maximum(p, 0.0)
    s = np.sum(p)
    if s < eps:
        return np.ones_like(p) / len(p)
    return p / s


def compute_mse(hw_probs: np.ndarray, exact_probs: np.ndarray) -> float:
    """
    Compute Mean Squared Error between HW and exact posteriors.
    
    Args:
        hw_probs: Array of shape (num_labels,) with HW posterior
        exact_probs: Array of shape (num_labels,) with exact posterior
        
    Returns:
        MSE scalar
    """
    hw_probs = _normalize_dist(hw_probs)
    exact_probs = _normalize_dist(exact_probs)
    
    # Pad to same length
    max_len = max(len(hw_probs), len(exact_probs))
    hw_pad = np.zeros(max_len)
    exact_pad = np.zeros(max_len)
    hw_pad[:len(hw_probs)] = hw_probs
    exact_pad[:len(exact_probs)] = exact_probs
    
    return float(np.mean((hw_pad - exact_pad) ** 2))


def compute_total_variation(hw_probs: np.ndarray, exact_probs: np.ndarray) -> float:
    """
    Compute Total Variation distance between distributions.
    TV(P, Q) = 0.5 * sum(|P(x) - Q(x)|)
    
    Returns:
        Distance in [0, 1]
    """
    hw_probs = _normalize_dist(hw_probs)
    exact_probs = _normalize_dist(exact_probs)
    
    # Pad to same length
    max_len = max(len(hw_probs), len(exact_probs))
    hw_pad = np.zeros(max_len)
    exact_pad = np.zeros(max_len)
    hw_pad[:len(hw_probs)] = hw_probs
    exact_pad[:len(exact_probs)] = exact_probs
    
    return float(0.5 * np.sum(np.abs(hw_pad - exact_pad)))


def compute_js_divergence(hw_probs: np.ndarray, exact_probs: np.ndarray, 
                          eps: float = 1e-12) -> float:
    """
    Compute Jensen-Shannon divergence (symmetric KL-based distance).
    JS(P, Q) = 0.5 * KL(P||M) + 0.5 * KL(Q||M) where M = 0.5(P+Q)
    
    Returns:
        Distance in [0, log(2)]
    """
    hw_probs = _normalize_dist(hw_probs, eps=eps)
    exact_probs = _normalize_dist(exact_probs, eps=eps)
    
    # Pad to same length
    max_len = max(len(hw_probs), len(exact_probs))
    hw_pad = np.zeros(max_len)
    exact_pad = np.zeros(max_len)
    hw_pad[:len(hw_probs)] = hw_probs
    exact_pad[:len(exact_probs)] = exact_probs
    
    # Mixture distribution
    m = 0.5 * (hw_pad + exact_pad)
    
    # KL divergence with safeguard
    def kl_div(p, q):
        p_safe = np.where(p > eps, p, eps)
        q_safe = np.where(q > eps, q, eps)
        return np.sum(p_safe * (np.log(p_safe) - np.log(q_safe)))
    
    js = 0.5 * kl_div(hw_pad, m) + 0.5 * kl_div(exact_pad, m)
    return float(max(0.0, js))  # Clamp to [0, inf)


def compute_kl_divergence(hw_probs: np.ndarray, exact_probs: np.ndarray,
                         eps: float = 1e-12) -> float:
    """
    Compute KL(exact||HW) - forward KL measuring how much HW underestimates probabilities.
    
    Returns:
        KL divergence (always non-negative)
    """
    hw_probs = _normalize_dist(hw_probs, eps=eps)
    exact_probs = _normalize_dist(exact_probs, eps=eps)
    
    # Pad to same length
    max_len = max(len(hw_probs), len(exact_probs))
    hw_pad = np.zeros(max_len)
    exact_pad = np.zeros(max_len)
    hw_pad[:len(hw_probs)] = hw_probs
    exact_pad[:len(exact_probs)] = exact_probs
    
    # KL(exact || HW)
    exact_safe = np.where(exact_pad > eps, exact_pad, eps)
    hw_safe = np.where(hw_pad > eps, hw_pad, eps)
    
    kl = np.sum(exact_safe * (np.log(exact_safe) - np.log(hw_safe)))
    return float(max(0.0, kl))


def compute_effective_sample_size(hw_probs: np.ndarray, exact_probs: np.ndarray,
                                  num_samples: int) -> float:
    """
    Compute effective sample size degradation via importance weighting.
    ESS ≈ num_samples / (1 + sum((hw_prob - exact_prob)^2 / hw_prob))
    
    Returns:
        ESS as fraction of original sample count
    """
    hw_probs = _normalize_dist(hw_probs)
    exact_probs = _normalize_dist(exact_probs)
    
    # Pad to same length
    max_len = max(len(hw_probs), len(exact_probs))
    hw_pad = np.zeros(max_len)
    exact_pad = np.zeros(max_len)
    hw_pad[:len(hw_probs)] = hw_probs
    exact_pad[:len(exact_probs)] = exact_probs
    
    # Variance weights (avoid division by zero)
    hw_safe = np.where(hw_pad > 1e-12, hw_pad, 1e-12)
    var_weights = np.sum(((hw_pad - exact_pad) ** 2) / hw_safe)
    
    ess = num_samples / (1.0 + var_weights)
    return float(max(0.0, ess))


def load_exact_posteriors_from_bif(bif_path: str) -> Dict[int, np.ndarray]:
    """
    Load BIF file and compute exact posteriors using pyagrum LazyPropagation.
    
    Args:
        bif_path: Path to BIF file
        
    Returns:
        Dictionary mapping variable index -> exact posterior probabilities
    """
    if not PYAGRUM_AVAILABLE:
        raise RuntimeError("pyagrum not installed; cannot compute exact posteriors")
    
    bn = gum.loadBN(str(bif_path))
    
    ie = gum.LazyPropagation(bn)
    ie.makeInference()
    
    exact_posteriors = {}
    for var_id in bn.nodes():
        posterior = ie.posterior(var_id)
        exact_posteriors[var_id] = np.array(posterior.toarray(), dtype=float)
    
    return exact_posteriors


def compute_hw_posteriors(samples: np.ndarray) -> Dict[int, np.ndarray]:
    """
    Compute HW posteriors from samples array.
    
    Args:
        samples: Array of shape (num_samples, num_variables)
        
    Returns:
        Dictionary mapping variable index -> posterior probabilities
    """
    num_samples, num_variables = samples.shape
    hw_posteriors = {}
    
    for var_idx in range(num_variables):
        var_samples = samples[:, var_idx]
        num_labels = int(np.max(var_samples)) + 1
        
        counts = np.bincount(var_samples, minlength=num_labels)
        probs = counts / num_samples
        
        hw_posteriors[var_idx] = probs
    
    return hw_posteriors


def compare_posteriors(hw_samples: np.ndarray,
                      bif_path: str,
                      variable_names: Optional[Any] = None) -> Dict[str, Any]:
    """
    Compare HW-sampled posteriors against exact inference.
    Computes MSE, TV distance, JS divergence, and ESS for each variable.
    
    Args:
        hw_samples: Array of shape (num_samples, num_variables)
        bif_path: Path to BIF file for exact inference
        variable_names: Optional mapping of variable index -> name
        
    Returns:
        Dictionary with per-variable metrics and aggregated statistics
    """
    if not PYAGRUM_AVAILABLE:
        return {
            'error': 'pyagrum not installed; exact inference unavailable',
            'per_variable': {},
            'summary': {}
        }
    
    num_samples = hw_samples.shape[0]
    
    # Compute exact posteriors
    exact_posteriors = load_exact_posteriors_from_bif(bif_path)
    
    # Compute HW posteriors
    hw_posteriors = compute_hw_posteriors(hw_samples)
    
    # Per-variable metrics
    per_variable_metrics = {}
    all_mse = []
    all_tv = []
    all_js = []
    all_kl = []
    all_ess = []
    
    for var_idx in sorted(exact_posteriors.keys()):
        exact = exact_posteriors[var_idx]
        hw = hw_posteriors.get(var_idx, np.array([]))
        
        mse = compute_mse(hw, exact)
        tv = compute_total_variation(hw, exact)
        js = compute_js_divergence(hw, exact)
        kl = compute_kl_divergence(hw, exact)
        ess = compute_effective_sample_size(hw, exact, num_samples)
        
        var_name = f"Var{var_idx}"
        if variable_names is not None:
            if isinstance(variable_names, dict):
                var_name = variable_names.get(var_idx, var_name)
            elif isinstance(variable_names, (list, tuple)) and 0 <= var_idx < len(variable_names):
                var_name = variable_names[var_idx]
        
        per_variable_metrics[var_idx] = {
            'name': var_name,
            'mse': mse,
            'tv_distance': tv,
            'js_divergence': js,
            'kl_divergence': kl,
            'ess': ess,
            'ess_ratio': ess / num_samples,
            'exact_posterior': exact.tolist(),
            'hw_posterior': hw.tolist(),
        }
        
        all_mse.append(mse)
        all_tv.append(tv)
        all_js.append(js)
        all_kl.append(kl)
        all_ess.append(ess)
    
    # Summary statistics
    summary = {
        'num_samples': num_samples,
        'num_variables': len(exact_posteriors),
        'mse': {
            'mean': float(np.mean(all_mse)),
            'std': float(np.std(all_mse)),
            'min': float(np.min(all_mse)),
            'max': float(np.max(all_mse)),
            'median': float(np.median(all_mse)),
        },
        'tv_distance': {
            'mean': float(np.mean(all_tv)),
            'std': float(np.std(all_tv)),
            'min': float(np.min(all_tv)),
            'max': float(np.max(all_tv)),
            'median': float(np.median(all_tv)),
        },
        'js_divergence': {
            'mean': float(np.mean(all_js)),
            'std': float(np.std(all_js)),
            'min': float(np.min(all_js)),
            'max': float(np.max(all_js)),
            'median': float(np.median(all_js)),
        },
        'kl_divergence': {
            'mean': float(np.mean(all_kl)),
            'std': float(np.std(all_kl)),
            'min': float(np.min(all_kl)),
            'max': float(np.max(all_kl)),
            'median': float(np.median(all_kl)),
        },
        'ess': {
            'mean': float(np.mean(all_ess)),
            'std': float(np.std(all_ess)),
            'min': float(np.min(all_ess)),
            'max': float(np.max(all_ess)),
            'median': float(np.median(all_ess)),
        },
        'ess_ratio_mean': float(np.mean(all_ess) / num_samples),
    }
    
    return {
        'per_variable': per_variable_metrics,
        'summary': summary,
        'bif_path': str(bif_path),
    }


def print_quality_report(assessment: Dict[str, Any], indent: str = ""):
    """
    Print formatted quality assessment report.
    
    Args:
        assessment: Dictionary from compare_posteriors()
        indent: Indentation string
    """
    if 'error' in assessment:
        print(f"{indent}[ERROR] {assessment['error']}")
        return
    
    summary = assessment.get('summary', {})
    per_var = assessment.get('per_variable', {})
    
    print(f"{indent}HW QUALITY ASSESSMENT vs EXACT INFERENCE")
    print(f"{indent}" + "=" * 60)
    print(f"{indent}Samples: {summary.get('num_samples', '?')}")
    print(f"{indent}Variables: {summary.get('num_variables', '?')}")
    print(f"{indent}BIF: {assessment.get('bif_path', 'unknown')}")
    print()
    
    # MSE
    mse = summary.get('mse', {})
    print(f"{indent}MSE (Label-wise):")
    print(f"{indent}  Mean: {mse.get('mean', 0):.6f}")
    print(f"{indent}  Std:  {mse.get('std', 0):.6f}")
    print(f"{indent}  Min:  {mse.get('min', 0):.6f}")
    print(f"{indent}  Max:  {mse.get('max', 0):.6f}")
    print()
    
    # TV Distance
    tv = summary.get('tv_distance', {})
    print(f"{indent}Total Variation Distance:")
    print(f"{indent}  Mean: {tv.get('mean', 0):.6f}")
    print(f"{indent}  Std:  {tv.get('std', 0):.6f}")
    print(f"{indent}  Min:  {tv.get('min', 0):.6f}")
    print(f"{indent}  Max:  {tv.get('max', 0):.6f}")
    print()
    
    # JS Divergence
    js = summary.get('js_divergence', {})
    print(f"{indent}JS Divergence:")
    print(f"{indent}  Mean: {js.get('mean', 0):.6f}")
    print(f"{indent}  Std:  {js.get('std', 0):.6f}")
    print(f"{indent}  Min:  {js.get('min', 0):.6f}")
    print(f"{indent}  Max:  {js.get('max', 0):.6f}")
    print()
    
    # KL Divergence
    kl = summary.get('kl_divergence', {})
    print(f"{indent}KL Divergence (exact||HW):")
    print(f"{indent}  Mean: {kl.get('mean', 0):.6f}")
    print(f"{indent}  Std:  {kl.get('std', 0):.6f}")
    print(f"{indent}  Min:  {kl.get('min', 0):.6f}")
    print(f"{indent}  Max:  {kl.get('max', 0):.6f}")
    print()
    
    # ESS
    ess = summary.get('ess', {})
    print(f"{indent}Effective Sample Size:")
    print(f"{indent}  Mean: {ess.get('mean', 0):.1f} / {summary.get('num_samples', '?')} ({summary.get('ess_ratio_mean', 0):.2%})")
    print(f"{indent}  Std:  {ess.get('std', 0):.1f}")
    print(f"{indent}  Min:  {ess.get('min', 0):.1f}")
    print(f"{indent}  Max:  {ess.get('max', 0):.1f}")
    print()
    
    # Top variables by MSE
    print(f"{indent}Top variables by MSE:")
    sorted_vars = sorted(per_var.items(), 
                        key=lambda x: x[1].get('mse', 0), 
                        reverse=True)
    for i, (var_idx, metrics) in enumerate(sorted_vars[:5]):
        print(f"{indent}  {i+1}. {metrics.get('name', f'Var{var_idx}')}: MSE={metrics.get('mse', 0):.6f}, TV={metrics.get('tv_distance', 0):.6f}")
    print()


def save_quality_report(assessment: Dict[str, Any], output_path: str):
    """
    Save quality assessment to JSON file.
    
    Args:
        assessment: Dictionary from compare_posteriors()
        output_path: Path to save JSON report
    """
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w') as f:
        json.dump(assessment, f, indent=2)
    print(f"[INFO] Quality assessment saved to: {output_path}")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Compare HW posteriors to exact inference using pyagrum"
    )
    parser.add_argument("samples", help="Path to samples.npy file")
    parser.add_argument("bif", help="Path to BIF file for exact inference")
    parser.add_argument("--output", default=None, help="Output JSON report path")
    
    args = parser.parse_args()
    
    # Load samples
    samples = np.load(args.samples)
    print(f"[INFO] Loaded samples: {samples.shape}")
    
    # Compare
    print(f"[INFO] Running exact inference on {args.bif}...")
    assessment = compare_posteriors(samples, args.bif)
    
    # Print report
    print_quality_report(assessment)
    
    # Save report
    if args.output:
        save_quality_report(assessment, args.output)
    else:
        # Default output path: same dir as samples
        samples_dir = Path(args.samples).parent
        output_path = samples_dir / "hw_quality_assessment.json"
        save_quality_report(assessment, str(output_path))
