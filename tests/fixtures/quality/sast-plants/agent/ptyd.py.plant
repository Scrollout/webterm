"""SAST plant (named like the host agent, which Bandit scans by name): shell command. Never run."""
import subprocess  # PLANT: B404


def run_hook(cmd):
    return subprocess.call(cmd, shell=True)  # PLANT: B602 agent-shell-true
