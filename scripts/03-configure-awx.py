#!/usr/bin/env python3
"""Configure AWX through its REST API, then launch the job template.

Creates a machine credential, inventory, host, project and job template.
Safe to run again: existing objects are reused. Secrets are read from the
Kubernetes Secret or typed in, and are never printed or written to disk.
"""
import argparse
import base64
import getpass
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

NAMESPACE = "ansible-awx"
SECRET = "awx-demo-admin-password"
KEY_FILE = os.path.expanduser("~/.ssh/awx_demo")


class Awx:
    def __init__(self, url, password):
        self.url = url.rstrip("/")
        self.set_password(password)

    def set_password(self, password):
        token = base64.b64encode(f"admin:{password}".encode()).decode()
        self.auth = f"Basic {token}"

    def call(self, method, path, data=None, raw=False):
        request = urllib.request.Request(
            self.url + path,
            method=method,
            data=None if data is None else json.dumps(data).encode(),
            headers={"Authorization": self.auth, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read().decode()
        if raw:
            return body
        return json.loads(body) if body else None

    def find(self, path, name):
        query = urllib.parse.urlencode({"name": name})
        results = self.call("GET", f"{path}?{query}")["results"]
        return results[0] if results else None

    def ensure(self, path, name, **fields):
        item = self.find(path, name)
        if item:
            print(f"  exists   {name}")
            return item
        print(f"  created  {name}")
        return self.call("POST", path, {"name": name, **fields})

    def wait(self, path, timeout=900):
        """Wait for a project update or a job to end, and return its status."""
        end = time.time() + timeout
        while time.time() < end:
            status = self.call("GET", path)["status"]
            if status in ("successful", "failed", "error", "canceled"):
                return status
            time.sleep(5)
        return "timeout"


def initial_password():
    encoded = subprocess.check_output(
        ["kubectl", "-n", NAMESPACE, "get", "secret", SECRET,
         "-o", "jsonpath={.data.password}"], text=True)
    return base64.b64decode(encoded).decode()


def login(url):
    """Log in, and replace the generated password on the first run."""
    awx = Awx(url, initial_password())
    try:
        me = awx.call("GET", "/api/v2/me/")["results"][0]
    except urllib.error.HTTPError as error:
        if error.code != 401:
            raise
        awx.set_password(getpass.getpass("AWX admin password: "))
        awx.call("GET", "/api/v2/me/")
        return awx

    print("The generated admin password is still active. Choose a new one.")
    while True:
        new = getpass.getpass("New admin password (12 characters or more): ")
        if len(new) < 12:
            print("Too short.")
        elif new != getpass.getpass("Type it again: "):
            print("The two passwords are different.")
        else:
            break
    awx.call("PATCH", f"/api/v2/users/{me['id']}/", {"password": new})
    awx.set_password(new)
    awx.call("GET", "/api/v2/me/")
    print("Admin password changed.")
    return awx


def prepare_ssh_key(user, host):
    """Create a key for AWX, allow it on this node, and test it."""
    ssh_dir = os.path.dirname(KEY_FILE)
    os.makedirs(ssh_dir, mode=0o700, exist_ok=True)
    if not os.path.exists(KEY_FILE):
        subprocess.check_call(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "awx", "-f", KEY_FILE])
    with open(KEY_FILE + ".pub") as file:
        public_key = file.read().strip()
    authorized = os.path.join(ssh_dir, "authorized_keys")
    existing = open(authorized).read() if os.path.exists(authorized) else ""
    if public_key not in existing:
        with open(authorized, "a") as file:
            file.write(("" if existing.endswith("\n") or not existing else "\n") + public_key + "\n")
        os.chmod(authorized, 0o600)
    subprocess.check_call(
        ["ssh", "-i", KEY_FILE, "-o", "BatchMode=yes",
         "-o", "StrictHostKeyChecking=accept-new", f"{user}@{host}", "true"])
    with open(KEY_FILE) as file:
        return file.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://192.168.56.40")
    parser.add_argument("--repo", required=True, help="GitHub URL of the playbook repository")
    parser.add_argument("--host", default="192.168.56.40", help="managed node")
    parser.add_argument("--user", default="vagrant", help="SSH user on the managed node")
    args = parser.parse_args()

    awx = login(args.url)
    private_key = prepare_ssh_key(args.user, args.host)

    print("Objects:")
    organization = awx.ensure("/api/v2/organizations/", "Default")["id"]
    machine = awx.find("/api/v2/credential_types/", "Machine")["id"]
    credential = awx.ensure(
        "/api/v2/credentials/", "Lab SSH key", organization=organization,
        credential_type=machine,
        inputs={"username": args.user, "ssh_key_data": private_key})
    inventory = awx.ensure("/api/v2/inventories/", "Lab nodes", organization=organization)
    awx.ensure(f"/api/v2/inventories/{inventory['id']}/hosts/", "kubernetes-lab",
               variables=json.dumps({"ansible_host": args.host}))
    project = awx.ensure(
        "/api/v2/projects/", "AWX playbooks", organization=organization,
        scm_type="git", scm_url=args.repo, scm_branch="main")

    status = awx.wait(f"/api/v2/projects/{project['id']}/")
    print(f"Project sync: {status}")
    if status != "successful":
        sys.exit("STOP: open the project in AWX and read its sync output.")

    template = awx.ensure(
        "/api/v2/job_templates/", "Configure lab node", job_type="run",
        inventory=inventory["id"], project=project["id"],
        playbook="playbooks/configure-node.yml")
    credentials = f"/api/v2/job_templates/{template['id']}/credentials/"
    if credential["id"] not in [c["id"] for c in awx.call("GET", credentials)["results"]]:
        awx.call("POST", credentials, {"id": credential["id"]})

    job = awx.call("POST", f"/api/v2/job_templates/{template['id']}/launch/", {})
    print(f"Job {job['id']} started: {args.url}/#/jobs/playbook/{job['id']}/output")
    status = awx.wait(f"/api/v2/jobs/{job['id']}/")
    print(awx.call("GET", f"/api/v2/jobs/{job['id']}/stdout/?format=txt", raw=True))
    print(f"Job result: {status}")
    if status != "successful":
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as error:
        sys.exit(f"AWX answered {error.code} for {error.url}: {error.read().decode()[:500]}")
