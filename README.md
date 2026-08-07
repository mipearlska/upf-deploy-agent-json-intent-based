# UPF Deployment Agent

Langgraph-based deployment agentic system for 5G UPF 

![Demo scenario](demo_scenario.png)

## Testbed Preparation

Prepare a single computer machine as the **main machine** to:
- Deploy the ETRI5GC network functions (all except UPF).
- Act as gateway for 2 separate local networks: the 1st is the local network of all VMs
  created on this machine; the 2nd is the wifi network hotspot hosted by this machine.

### 1. Set up the ETRI5GC testbed (all network functions EXCEPT UPF)

Set up the ETRI5GC testbed (all network functions EXCEPT UPF) on the main computer machine
above. For the sake of simple result reproduction, deploy all of these network functions as
bare-metal processes (no containerization). Please follow the guideline on the etri5gc repo
for network function deployment.

Some IMPORTANT changes need to be made to the configuration files in the `etrib5gc/config`
folder:

- In `pran.json`: `ngapBinds` should be the reachable IP of the Gateway function.
  For example, if the Gateway IP is `192.168.1.2` then `"ngapBinds":["192.168.1.2"]`.
- In `nsm.json`: add a new data network (DN) (representing the K8s cluster at the MEC node).
  For example, if the DN name is `dn1`, the IP subnet for UEs of this DN is `10.101.0.0/16`,
  the number of allocatable IP pools is `50`, and the DNS server IP is `10.96.0.10` (the DNS
  server IP of the MEC K8s cluster), then the DN definition is:

  ```json
  {
      "name": "your-DN-name",
      "cidr": "10.101.0.0/16",
      "numIpPools": 50,
      "dns": {
          "v4": "10.96.0.10"
      }
  }
  ```

  Then add this new DN name to the pre-defined slice SD `010203`:

  ```json
  "slices": [
      {
          "id":{
              "sd":"010203",
              "sst":1
          },
          "dataNetworks":["internet", "dn1"]
      },
      {
          "id":{
              "sd":"543210",
              "sst":1
          },
          "dataNetworks":["internet"]
      }
  ]
  ```

- In `uegen.json`: add your defined DN's name (from `nsm.json`) to the `dnnList` of slice
  SD `010203`:

  ```json
  "slices": [{
      "id" : {
          "sst" : 1,
          "sd": "010203"
      },
      "dnnList": ["internet", "dn1"]
  },{
      "id": {
          "sst" : 1,
          "sd": "543210"
      },
      "dnnList": ["internet"]
  }]
  ```

### 2. Prepare a single virtual machine for UPF deployment

- The VM must be created on the main computer machine.
- Install a single-node Kubernetes cluster in this VM (for reproduction simplicity). Enable
  pod deployment on this VM (remove the master node taint). This VM acts as both master and
  worker node.
- Install GTP5G on this machine.
- Load the UPF container image to the container runtime of this VM. (docker pull mipearlska/eupf:latest)

### 3.1 Prepare a VM for MEC K8s service — MEC-UPF same-L3 network case

- The VM must be created on the main computer machine.
- Install a single-node Kubernetes cluster in this VM (for reproduction simplicity). Enable
  pod deployment on this VM (remove the master node taint). This VM acts as both master and
  worker node. (Default service CIDR of the K8s cluster is `10.96.0.0/12`.)
- Load the object detection image to the container runtime of this VM. (docker pull mipearlska/yolov5-flask:latest)
- Deploy the service using the provided yaml file.

### 3.2 Prepare a separate machine for MEC K8s service — MEC-UPF different-L3 networks case

- This machine joins the wifi hotspot hosted by the main computer machine.
- Install a single-node Kubernetes cluster in this VM (for reproduction simplicity). Enable
  pod deployment on this VM (remove the master node taint). This VM acts as both master and
  worker node. (Default service CIDR of the K8s cluster is `10.96.0.0/12`.)
- Load the object detection image to the container runtime of this VM. (docker pull mipearlska/yolov5-flask:latest)
- Deploy the service using the provided yaml file.
- `kubectl port-forward` the service to this machine's IP obtained from the wifi hotspot
  (to simply differentiate from the 3.1 case).

### 4. Deploy the LLM model

- Can be on the main machine OR a different machine with enough RAM and GPU power to run the
  model.
- Install Unsloth Studio, then run it.
- From the Unsloth Studio interface, start a normal chat with model `Qwen3.6-35B-A3B`. This
  triggers the model download to the machine. (It is possible to try another model, but it
  might affect the result — self-check needed.)
- Quit Unsloth Studio, then run the LLM model in a terminal using `llama.cpp` (installed as
  part of Unsloth Studio). Locate `llama.cpp` on your machine. Normally it is installed at a
  path like the example command below (replace the path
  `.cache/huggingface/hub/.../Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf` with the path where the GGUF
  of your LLM model is downloaded on your machine):

  ```bash
  .unsloth/llama.cpp/llama-server \
    -m .cache/huggingface/hub/models--unsloth--Qwen3.6-35B-A3B-GGUF/snapshots/9280dd353ab587157920d5bd391ada414d84e552/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf \
    --host 0.0.0.0 \
    --port 8888 \
    -c 200000 \
    --temp 0.0 \
    --presence-penalty 0.0 \
    --parallel 1 \
    --flash-attn on \
    -ngl -1 \
    --jinja \
    --reasoning off
  ```

  This command hosts the LLM model on the machine's default IP at port `8888`, context length
  `200000`, model temperature `0` (network tasks require precision, not creativity), and model
  reasoning switched OFF for a fast, quick response.

## Environment Setup

This project uses [**uv**](https://docs.astral.sh/uv/) for dependency management. The
committed `pyproject.toml` + `uv.lock` pin every package to an exact version, so every
clone gets an identical environment. Python **3.12** is required (pinned in
`.python-version`; `uv` fetches it automatically if you don't have it).

### 5. Install uv (one-time)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
# then restart your shell, or: source $HOME/.local/bin/env
```

### 6. Install the environment

From this directory (`tools/agent-upf-deployment/`):

```bash
uv sync
```

That single command:
- fetches Python 3.12 if it's not already installed,
- creates a local virtual environment in `.venv/`,
- installs the exact locked versions of all dependencies (runtime + dev).

To install runtime dependencies only (no Jupyter / dev tools), use `uv sync --no-dev`.
Prefix commands with `uv run` (e.g. `uv run python main.py`) — no manual venv activation
needed — or activate the venv the traditional way with `source .venv/bin/activate`.

### 7. Configure the secret and database files

Edit `.env_template`, `template_secret.json`, and the files in the `template_database` folder,
then rename them to `.env`, `secret.json`, and `database`. Please follow the guidance inside
each template file. In short:

- `.env_template`: define your local LLM model IP and API key.
- `template_secret.json`: provide the list of SSH credentials of all machines that the tools
  defined in the MCP servers need to connect to, including: UPF VM, MEC VM, intermediate
  router VM/machine (provide both IPs of the intermediate router), and the VM/machine that
  hosts the gateway function.
- `template_database`: a simple local database file that stores UPF IP, MEC IP, and topology
  path information from the UPF VM to the Gateway function and from the UPF VM to the MEC VM
  (both the 3.1 and 3.2 cases).

### 8. Edit the path values in the MCP servers and `nodes/apply_node.py`

Edit the path values in all 3 MCP servers in the `tools` folder, and in `nodes/apply_node.py`:

- `mcp_server_5g.py`: `gateway_path` (`gateway.json` from the ETRI5GC testbed), `nsm_path`
  (`nsm.json` from the ETRI5GC testbed), `upf_data_path` (`upf_ip_data.json` in the `database`
  folder), `mec_data_path` (`mec_data.json` in the `database` folder), `secret_path`
  (`secret.json`), `topology_path` (`upf_topology_data.json` in the `database` folder).
- `mcp_server_fix.py`: `core_ip` (VM that hosts the ETRI5GC network functions), `secret_path`
  (`secret.json`). IMPORTANT: edit the `ssh.exec_command` according to your ETRI5GC setup. The
  logic of the `verify_smf_availability` tool is to check whether the `gateway.log` file of the
  Gateway network function exists. If not, it answers that the Gateway function is not running.
  If yes, it removes any existing `smf.log`, then redeploys SMF.
- `mcp_server_route.py`: `secret_path` (`secret.json`); replace the IP in all lines
  `if node_ip == "X.X.X.X":` with your MEC VM IPs.
- `remote_path`: the path on the UPF VM where the UPF yaml file is copied by the agent. In the
  current code, the UPF VM is supposed to have a `/home` directory. Modify per your preference.

### 9. Edit the MCP server URLs (if needed)

Edit the MCP server URL in `nodes/discovery_node.py` (`MCP_URL_5G`),
`nodes/routing_config_node.py` (`MCP_URL_ROUTING`), and `nodes/fault_resolver_node.py`
(`MCP_URL_FIX`) if needed:

- In the current code, the MCP servers are deployed on the same machine as the agents, so the
  URLs are `127.0.0.1`. If you deploy the MCP servers on different machines, modify the URLs
  accordingly.
- Each MCP server's running port is defined in each `mcp_server.py` in the `tools` folder.
  Modify if needed (find the line `mcp.run(transport="http", host="0.0.0.0", port=8002)`; if
  the port is not defined, the default port `8000` is used).

### 10. Verify all MCP server tools work with your setup

- For example, in `mcp_server_fix`, the `gtp5g` tool should be modified to access the GTP5G
  installation files on your UPF VM; the `smf` tool should be modified to access the
  corresponding log and SMF running bin files.
- For example, in `mcp_server_5g`, the `mec_vm_info` tool should be verified to successfully
  execute the corresponding `kubectl` command defined in the tool. These commands check whether
  the service is a ClusterIP or NodePort service, to answer with the correct service subnet.
- MOST of the tools are SSH command executions, so you must verify the command works on your
  specific testbed setup before running the demo.

### 11. How to run

- Run all the MCP servers first: `python tools/mcp_server_<server_name>.py`
- Run the UPF deployment agentic system: `python main.py`

> **Note:** In `main.py`, the `intent` variable defines the intent for case 3.1
> (`same_L3_network` between UPF and MEC), and `intent_dif` defines the intent for case 3.2
> (`different_L3_network` between UPF and MEC). `upf1`, `mec1`, `mec2` are the IDs of the UPF
> VM and MEC VMs. You MUST use the same ID in `database/mec_data.json` and
> `database/upf_ip_data.json`. `upf1` and `mec1` are for case 3.1, hence they should be on the
> same L3 network. `upf1` and `mec2` are for case 3.2, hence they should be on different
> networks connecting to the intermediate router between them.

### 12. How to test the 2 different N6 network topology scenarios

- Case 3.1: use the `intent` variable in the `"intent"` field of the `initial_state`.
- Case 3.2: use the `intent_dif` variable in the `"intent"` field of the `initial_state`.

### 13. How to test different deployment issues

- **Case 1 — gtp5g unavailable:** disable and uninstall GTP5G from the UPF VM.
- **Case 2 — SMF down:** kill the SMF process of your ETRI5GC testbed.
- **Case 3 — Gateway down:** simply do NOT run the ETRI5GC testbed and run the UPF deployment
  agentic system directly. In this case there is no Gateway to connect to.
- **Case 4 — Agent fails to configure N6 network for case 3.2:** in the current code, there is
  no code to apply the iptables FORWARD rule between the 2 network interfaces of the
  intermediate router as specified in
  `jinja_templates/snippet/intermediate_router_forward_block.sh.j2`. Hence, the agent always
  fails to configure the N6 path. It triggers 2 N6 configuration failures and redirects to a
  Human to resolve the problem.
