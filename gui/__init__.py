# gui/__init__.py
"""Modern dashboard GUI for the solar mining simulator."""

from .theme import DarkTheme, apply_theme
from .app import SolarMiningDashboard, run_dashboard

__all__ = ['DarkTheme', 'apply_theme', 'SolarMiningDashboard', 'run_dashboard']
