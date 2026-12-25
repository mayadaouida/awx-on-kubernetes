# Enterprise Ansible Automation Platform: AWX on Kubernetes

AWX deployed on Kubernetes with the AWX Operator, published through an Nginx reverse proxy, and used to run a playbook from this repository on a managed node over SSH.

## Architecture

~~~mermaid
flowchart LR
    U[Browser / API client] -->|80, 443| P[awx-proxy<br/>Nginx]
    P -->|NodePort 30080| W
    subgraph K[Minikube, namespace ansible-awx]
        O[awx-operator-controller-manager] -.->|creates and manages| W[awx-demo-web]
        O -.-> T[awx-demo-task]
        O -.-> D[(awx-demo-postgres)]
        W --> D
        T --> D
        T -->|starts| J[automation-job pod]
    end
    G[GitHub repository] -->|project sync| T
    J -->|SSH| N[Managed node]
~~~

## Environment

The project description uses an AWS EC2 host. This deployment runs on a local Ubuntu 24.04 virtual machine instead, to avoid cloud costs. The Kubernetes and AWX parts are the same.

| Description | This deployment |
|---|---|
| EC2 `t3.xlarge`, 4 vCPUs, 8 GB RAM | VirtualBox VM, 4 vCPUs, 6 GB RAM |
| Elastic IP | Static private address `192.168.56.40` |
| Security group | Host-only network, reachable only from the host computer |
| Minikube with the Docker driver | Same, profile `awx` |

## Repository

~~~
.
|-- awx-demo.yml                  # AWX custom resource
|-- playbooks/
|   |-- configure-node.yml        # Playbook that the job template runs
|   `-- templates/
|-- proxy/awx.conf.template       # Nginx on ports 80 and 443
|-- scripts/
|   |-- 01-deploy-awx.sh          # Operator (make deploy) and AWX instance
|   |-- 02-expose-awx.sh          # Certificate and reverse proxy
|   `-- 03-configure-awx.py       # Credential, inventory, project, job template
`-- screenshots/
~~~

## Deploy

Requires Docker, kubectl and Minikube.

~~~bash
minikube start -p awx --driver=docker --cpus=4 --memory=5g --cni=kindnet
bash scripts/01-deploy-awx.sh
bash scripts/02-expose-awx.sh
python3 scripts/03-configure-awx.py --repo https://github.com/mayadaouida/awx-on-kubernetes.git
~~~

The last script replaces the generated administrator password, creates the AWX objects through the REST API, launches the job template and prints the job output.

The addresses in `awx-demo.yml` and the scripts are for the lab VM. Change `192.168.56.40` to use another host.

## Results

Run on the lab VM on 25 December 2026.

| Check | Result |
|---|---|
| AWX pods in `ansible-awx` | All `awx-demo` pods `Running` |
| AWX login page at `http://192.168.56.40` | Opens in the browser |
| Project sync from this repository | `successful` |
| Job template `Configure lab node` | `successful` |

The job connected to the managed node `kubernetes-lab` over SSH:

~~~
kubernetes-lab : ok=7  changed=3  unreachable=0  failed=0  skipped=0  rescued=0  ignored=0
~~~

It installed `tree` and `jq` and wrote a report file on the node. The managed node in this lab is the VM that also hosts Minikube.

### Pods

![Pods in the ansible-awx namespace](screenshots/01-pods.png)

### Login page

![AWX login page](screenshots/02-login-page.png)

### Job output

![Successful AWX job](screenshots/03-job-success.png)

### Credentials

![Credentials in AWX](screenshots/04-credentials.png)

### REST API

![AWX REST API](screenshots/05-api.png)

## Security

- The AWX Operator creates the administrator password in the Kubernetes Secret `awx-demo-admin-password`. It is replaced on first login.
- The SSH private key is stored encrypted in an AWX machine credential. It is not in this repository.
- The TLS certificate is self-signed and is created on the host, outside this repository.
- `.gitignore` blocks keys, certificates and environment files.

## Problems solved

- **Image no longer available.** Operator 2.19.1 refers to `gcr.io/kubebuilder/kube-rbac-proxy`, which is no longer served there. The deploy script uses the same version from `quay.io/brancz`.
- **PostgreSQL permissions.** `postgres_data_volume_init: true` lets the non-root database user own its volume on Minikube.
- **Large downloads.** Only the execution environment that matches AWX 24.6.1 is registered, so jobs do not download the `latest` image.
