# config/__init__.py
"""Configuration management for the solar mining simulator."""

import os
import yaml
from typing import Any, Dict, Optional
from dataclasses import dataclass, field
from pathlib import Path


def _deep_merge(base: Dict, override: Dict) -> Dict:
    """Deep merge two dictionaries, with override taking precedence."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


class Config:
    """
    Centralized configuration management.
    Loads from YAML and provides dot-notation access.
    """
    _instance: Optional['Config'] = None
    _config: Dict[str, Any] = {}

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._load_defaults()
        return cls._instance

    def _load_defaults(self):
        """Load the default configuration file."""
        config_path = Path(__file__).parent / 'defaults.yaml'
        if config_path.exists():
            with open(config_path, 'r') as f:
                self._config = yaml.safe_load(f) or {}
        else:
            print(f"Warning: Default config not found at {config_path}")
            self._config = {}

    def load_override(self, filepath: str):
        """Load an override configuration file and merge with defaults."""
        if os.path.exists(filepath):
            with open(filepath, 'r') as f:
                override = yaml.safe_load(f) or {}
            self._config = _deep_merge(self._config, override)

    def get(self, key_path: str, default: Any = None) -> Any:
        """
        Get a configuration value using dot notation.
        Example: config.get('battery.nominal_voltage')
        """
        keys = key_path.split('.')
        value = self._config
        try:
            for key in keys:
                value = value[key]
            return value
        except (KeyError, TypeError):
            return default

    def set(self, key_path: str, value: Any):
        """
        Set a configuration value using dot notation.
        Example: config.set('battery.nominal_voltage', 52.0)
        """
        keys = key_path.split('.')
        target = self._config
        for key in keys[:-1]:
            if key not in target:
                target[key] = {}
            target = target[key]
        target[keys[-1]] = value

    def __getitem__(self, key: str) -> Any:
        return self._config.get(key, {})

    def all(self) -> Dict[str, Any]:
        """Return the entire configuration dictionary."""
        return self._config.copy()

    @classmethod
    def reset(cls):
        """Reset the singleton instance (useful for testing)."""
        cls._instance = None
        cls._config = {}


# Convenience function for getting config
def get_config() -> Config:
    """Get the global configuration instance."""
    return Config()


# Export commonly accessed values for backwards compatibility
def get_value(key_path: str, default: Any = None) -> Any:
    """Quick access to a config value."""
    return get_config().get(key_path, default)
