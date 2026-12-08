"""
Configuration loader for Gibbs sampler
Supports loading from JSON config files and merging with command-line arguments
"""

import json
import argparse
from pathlib import Path
from typing import Dict, Any, Optional


def load_config_file(config_path: str) -> Dict[str, Any]:
    """
    Load configuration from JSON file
    
    Args:
        config_path: Path to the config JSON file
        
    Returns:
        Dictionary of configuration parameters
        
    Raises:
        FileNotFoundError: If config file doesn't exist
        json.JSONDecodeError: If config file is invalid JSON
    """
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    
    with open(path, 'r') as f:
        config = json.load(f)
    
    return config


def merge_configs(config_dict: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """
    Merge config file parameters with command-line arguments.
    Command-line arguments take precedence over config file.
    
    Args:
        config_dict: Configuration from JSON file
        args: Parsed command-line arguments
        
    Returns:
        Merged configuration dictionary
    """
    # Start with config file settings
    merged = config_dict.copy()
    
    # Override with command-line arguments (only if they were explicitly set)
    # For positional 'input', only override if not from config
    if hasattr(args, 'input') and args.input is not None:
        merged['input'] = args.input
    
    # For optional arguments, only override if they differ from defaults
    optional_keys = [
        'iterations', 'burnin', 'thin', 'temperature', 'init', 'seed',
        'probability', 'max_config', 'verbose', 'stats', 'report_interval', 'output', 'log_file', 'backend'
    ]
    
    for key in optional_keys:
        if hasattr(args, key):
            val = getattr(args, key)
            # Only override if the value is not None (for most) or not default
            # For boolean flags, only override if True (since default is False)
            if key in ('verbose', 'stats', 'probability', 'max_config'):
                if val:  # Only override if True
                    merged[key] = val
            elif val is not None:
                merged[key] = val
    
    return merged


def convert_to_namespace(config_dict: Dict[str, Any]) -> argparse.Namespace:
    """
    Convert configuration dictionary to argparse.Namespace object
    
    Args:
        config_dict: Configuration dictionary
        
    Returns:
        argparse.Namespace with all config parameters
    """
    return argparse.Namespace(**config_dict)


# def save_config(config_dict: Dict[str, Any], output_path: str):
#     """
#     Save configuration to JSON file
    
#     Args:
#         config_dict: Configuration dictionary
#         output_path: Path where to save the config
#     """
#     with open(output_path, 'w') as f:
#         json.dump(config_dict, f, indent=2)
