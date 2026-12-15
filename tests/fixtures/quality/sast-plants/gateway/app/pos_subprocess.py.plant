"""SAST plant: command run through a shell (FR-003 subprocess). Never imported."""
import subprocess  # PLANT: B404


def archive(name):
    return subprocess.run("tar czf /tmp/out.tgz " + name, shell=True)  # PLANT: B602
