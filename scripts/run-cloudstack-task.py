#!/usr/bin/env python3
"""Run a provisioning task against the management VM's loopback API."""
import argparse
import json
import shlex
import subprocess
from pathlib import Path


def main():
    repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path, help="Python task to run on the management VM")
    parser.add_argument("--inventory", type=Path, default=repo / "ansible/inventory.local.yml")
    parser.add_argument("--settings", type=Path, default=repo / ".secrets/cloudstack-zone.json")
    parser.add_argument("--password-file", type=Path, default=repo / ".secrets/cloudstack-admin-password")
    args = parser.parse_args()
    inventory = json.loads(subprocess.check_output([
        "ansible-inventory", "-i", str(args.inventory), "--host", "cloudstack-management-vm",
    ], text=True))
    settings = json.loads(args.settings.read_text())
    settings["admin_password"] = args.password_file.read_text().strip()
    helper = (repo / "scripts/cloudstack-compute.py").read_text()
    task = args.task.read_text()
    remote_python = (
        "scope = {'__name__': 'cloudstack_task'}\n"
        f"exec(compile({helper!r}, 'cloudstack-compute.py', 'exec'), scope)\n"
        "globals().update(scope)\n"
        f"exec(compile({task!r}, {args.task.name!r}, 'exec'))\n"
    )
    destination = inventory["ansible_user"] + "@" + inventory["ansible_host"]
    ssh_options = shlex.split(inventory.get("ansible_ssh_common_args", ""))
    subprocess.run(
        ["ssh", *ssh_options, destination, "python3 -c " + shlex.quote(remote_python)],
        input=json.dumps(settings), text=True, check=True, timeout=420,
    )


if __name__ == "__main__":
    main()
