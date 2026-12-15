"""SAST plant, negative: argument list, no shell. Never imported."""
import subprocess


def archive(name):
    return subprocess.run(["/usr/bin/tar", "czf", "out.tgz", "--", name], check=True)
