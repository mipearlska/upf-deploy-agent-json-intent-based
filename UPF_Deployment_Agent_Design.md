# UPF Deployment Agent — Detailed Design

> **Scope**: Proof-of-Concept (PoC) implementation of a Large Language Model (LLM)-based deployment agent for 5G User Plane Function (UPF), executing within a multi-agent slice orchestration system.
>
> **Position in larger system**: This agent receives a **DeploymentIntent** from an upstream Slice Orchestration Planning Agent and produces a verified, running UPF deployment on the target Kubernetes cluster.
>
> **Differentiator from existing work** (VMASC 2602.13227, AGORA 2602.13290, Kubernaut, KubeLLM):
> - Not end-to-end fine-tuned manifest generation — uses structured agentic workflow with curated templates + LLM-driven parameter filling, grounded on live infrastructure state. This is **reproducible across heterogeneous 5G infrastructures** without per-environment retraining.
> - Cross-layer reasoning combining kernel state, Kubernetes state, 5G control-plane state, and network topology — exemplified by network path analysis between UPF VM and MEC VM.

---

## 1. Architectural Overview

### 1.1 Three-Phase Sequential Pipeline

```
┌─────────────────────────────────────────────────────────────────┐
│  Input: DeploymentIntent from Slice Orchestration Planning Agent│
│  {                                                              │
|    "plmn": {"mcc": "001", "mnc"; "01"}                          |
│    "slices": [{"sst": 1, "sd": "010203"}],                      │
│    "data_network_name": "kubernetes",                           |
|    "is_anchor_upf": "yes",                                      │
│    "target_vm_node": "upf-vm-1",                                │
│    "target_mec_node": "mec-node-1",                             │                                    
│    "transport_network": "tran1",                                │
|    "upf_pod_spec":{"replica": 1, "cpu_request": "500m", "cpu_limit": "500m", "mem_request": "2Gi", "mem_limit": "2Gi"}     |
│  }                                                              │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  PHASE 1: Discovery & Grounding (Intent and Output understanding and tool calling)                    │
│  Goal: LLM Prepare complete current network context information |
|        for UPF deployment from intent and 5G network info       │
│  Output: GroundingContext object                                │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  PHASE 2: UPF network configuration and UPF manifest synthesis  │
│  Goal: Based on UPF-MEC topology from GroudingContext,
        LLM call tools to get current network configurations at UPF VM, MEC VM, and intermediate router nodes
        Then, LLM decides necessary network configuration templates
        Then, based on the decided templates and Grounding Context, 
        python script to configure network and generate UPF deployment yaml file from Jinja templates.
│  Output: Deployment Plan (UPF yaml file and possible node network configuration)                                  │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  PHASE 3: Execution & Verification (ReAct loop)                  │
│  Goal: Execute plan, verify, remediate on failure                │
│  Output: DeploymentResult with reasoning trace                   │
└─────────────────────────────────────────────────────────────────┘
```

### 1.2 Design Rationale for Three Phases

1. **Single ReAct loop is prone to chaotic behaviour** — agent generates a poor manifest, applies it, then tries to remediate in a loop. Separating phases forces discovery completion before commitment to decisions.
2. **Phase boundaries enable validation gates** — after Phase 2, an OPA/Kyverno-style policy check can be inserted before Phase 3.
3. **Reasoning trace is easier to audit** — operator reads Phase 1 output to understand what the agent saw; Phase 2 to understand why each decision was made; Phase 3 to verify outcomes.

### 1.3 Technology Stack

- **Framework**: LangGraph (StateGraph with explicit nodes and edges)
- **LLM**: Local Qwen3.5 9B / Qwen3.6 27B / Qwen3.6 35B-A3B (GGUF, Unsloth Dynamic 2.0) served via OpenAI-compatible API (llama.cpp / vLLM / SGLang). LangChain `ChatOpenAI` used as the binding.
- **Tool execution**: Python with `paramiko` (SSH), `kubernetes` Python client, `requests` (HTTP), `jinja2` (templating)
- **RAG**: Bootstrap with simple keyword/regex matching over a JSON runbook database; embedding-based retrieval added later if needed
- **Logging / tracing**: structured JSON logs per phase; optional LangSmith integration

> **Note on local model tool calling**: Qwen3.x supports tool calling natively. When using `ChatOpenAI` against the OpenAI-compatible server, ensure the server exposes the `tools` parameter (llama.cpp and vLLM both support this). Verify with a hello-world tool call before building the full pipeline. If tool-calling reliability is poor at 9B, fall back to JSON-structured-output prompting plus manual tool dispatch in the Python layer (which we already need as a safety net anyway).

---

## 2. Phase 1: Discovery & Grounding

### 2.1 Objective

Fill in every field of a `GroundingContext` schema. The agent is **not permitted to proceed to Phase 2** until the grounding validator confirms completeness.

### 2.2 GroundingContext Schema

```python
from dataclasses import dataclass, field
from typing import Optional

# ── Schema definitions ──────────────────────────────────────────────────────

@dataclass
class NetworkPathInfo:
    src_ip: str
    l3_network: str
    next_hop: dict


@dataclass
class GroundingContext:
    # ── Phase 1: Discovery fields (filled by ReAct loop) ─────────────────────
    plmn_id: dict               = field(default_factory=dict)          # from intent <mcc, mnc>
    slice_definition: dict      = field(default_factory=dict)          # from intent <sst, sd>
    dnn_definition: dict        = field(default_factory=dict)          # from intent <data network name>
    mesh_registrar: dict        = field(default_factory=dict)          # from tool_gateway_info() <mesh_registration_gateway_ip>
    upf_target_vm: dict         = field(default_factory=dict)          # from intent <upf_node_name>, from tool_upf_vm_info(upf_node_name) <upf_vm_ip>
    mec_target_vm: dict         = field(default_factory=dict)          # from intent <mec_node_name>, from tool_mec_vm_info(mec_node_name) <mec_vm_ip>
    mec_service_cidr: str       = ""                                   # from tool_mec_vm_info(mec_node_name) <mec_service_cidr>
    upf_to_mec_path: Optional[NetworkPathInfo]        = None           # from tool_topology_info(upf_vm_ip, mec_vm_ip) <list of NetworkPathInfo>
    upf_to_registrar_path: Optional[NetworkPathInfo]  = None           # from tool_topology_info(upf_vm_ip, mesh_registration_gateway_ip) <list of NetworkPathInfo>
    deployment_name: str        = ""                                   # concat "upf-<slice_sd>-<slice_sst>-<upf_vm_ip>"

    # ── Phase 2: Planning fields (filled by LLM structured-output call) ──────
    is_anchor: bool         = False                                    # from intent <is_anchor>
    upfgtp_ip: str          = ""                                       # from tool_get_usable_upfgtp_ip(ue_cidr) <upfgtp_ip>  ue_cidr from tool_nsm_info()
    cpu_request: str        = "500m"                                   # from intent <cpu_request>
    cpu_limit: str          = "500m"                                   # from intent <cpu_limit>
    mem_request: str        = "2Gi"                                    # from intent <mem_request>
    mem_limit: str          = "2Gi"                                    # from intent <mem_limit>
    tran_interface: str     = "tran1"                                  # from intent <tran_interface>

    @property
    def route_next_hop(self) -> str:
        """Next-hop IP for the MEC Service CIDR route — derived from topology."""
        if len(self.upf_to_mec_path) == 1:
            return self.mec_target_vm["ip"]
        return self.upf_to_mec_path[0].next_hop["ip_list"]  # host_routed: host PC gateway IP

    def is_complete(self) -> bool:
        return all([
            self.plmn_id, self.slice_definition, self.dnn_definition, self.mesh_registrar,
            self.upf_target_vm is not None,
            self.mec_target_vm is not None,
            self.upf_to_mec_path is not None,
            self.upf_to_registrar_path is not None,
        ])

    def missing_fields(self) -> list:
        missing = []
        if not self.plmn_id:              missing.append("plmn_id")
        if not self.slice_definition:     missing.append("slice_definition")
        if not self.dnn_definition:       missing.append("dnn_definition")
        if not self.mesh_registrar:       missing.append("mesh_registrar")
        if not self.upf_target_vm:        missing.append("upf_target_vm")
        if not self.mec_target_vm:        missing.append("mec_target_vm")
        if self.upf_to_mec_path is None:  missing.append("upf_to_mec_path")
        if self.upf_to_registrar_path is None: missing.append("upf_to_registrar_path")
        return missing
```

### 2.3 Discovery Tools (Host as tools in a FastMCP Server)

| Tool | Signature | Output | LLM reasoning needed? |
|---|---|---|---|
| `gateway_info` | `()` | Parsed JSON of gateway.json | No (direct file read) |
| `nsm_info` | `()` | Parsed JSON of nsm.json | No |
| `upf_vm_info` | `(upf_node_name: str)` | "upf_vm_ip": IP of that upf_node | No |
| `mec_vm_info` | `(mec_node_name: str)` | "mec_vm_ip": IP of that mec_node, "mec_service_cidr": kubernetes service cidr at that mec_node | No |
| `get_usable_upfgtp_ip` | `(ue_cidr: str)` | an usable UPF IP in the UE_CIDR (from a pool of usable IP in UE_CIDR) | No |
| `topology_info` | `(node1_ip: str, node2_ip: str)` | List of NetworkPathInfo that describes path from node1 to node2 | No |


### 2.6 Phase 1 System Prompt (Draft)

```text
TBD
```

---

## 3. Phase 2: Planning & Manifest Synthesis

### 3.1 Approach

Use **curated Jinja2 templates** for manifest structure + **LLM-driven parameter filling** via structured output (JSON schema). This avoids end-to-end manifest generation, which is brittle and hard to validate.

### 3.2 Template Library Layout

```
templates/
├── manifest/
│   └── upf_single.yaml.j2     # Converted from the current ETRI5GC YAML
└── snippets/
    ├── route_block_same_l2.sh.j2
    ├── route_block_host_routed.sh.j2
    └── nat_block_standard.sh.j2
```

Future additions (when testing ULCL or multi-homing): `upf_ulcl_iupf.yaml.j2`, `upf_ulcl_psa.yaml.j2`, `upf_multihoming.yaml.j2`.

### 3.3 Main Template: `upf_single.yaml.j2`

(Derived from the existing working ETRI5GC YAML, parameterized.)

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: {{ namespace }}
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: upf-config
  namespace: {{ namespace }}
data:
  upf.json: |
    {
      "plmnId": {
        "mcc": "{{ plmn.mcc }}",
        "mnc": "{{ plmn.mnc }}"
      },
      "slices": [
        {%- for slice in slices %}
        {
          "sd": "{{ slice.sd }}",
          "sst": {{ slice.sst }}
        }{% if not loop.last %},{% endif %}
        {%- endfor %}
      ],
      "isAnchor": {{ is_anchor | lower }},
      "dnnList": {{ dnn_list | tojson }},
      "dnaiList": [],
      "iflist": [
        {
          "ip": "{{ upf_vm_ip }}",
          "mtu": {{ mtu | default(1400) }},
          "name": "{{ tran_interface | default('tran1') }}"
        }
      ],
      "mesh": {
        "registrar": "{{ mesh.registrar_ip }}",
        "bind": "{{ upf_vm_ip }}",
        "labels": {
          "plmnId": "{{ plmn.mcc }}-{{ plmn.mnc }}",
          "app": "upf"
        }
      }
    }
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ deployment_name }}
  namespace: {{ namespace }}
spec:
  replicas: 1
  selector:
    matchLabels:
      app: upf
      slice-sd: "{{ primary_slice_sd }}"
  template:
    metadata:
      labels:
        app: upf
        slice-sd: "{{ primary_slice_sd }}"
    spec:
      hostNetwork: true
      dnsPolicy: ClusterFirstWithHostNet
      nodeSelector:
        kubernetes.io/hostname: {{ target_node }}

      initContainers:
        - name: gtp5g-loader
          image: {{ upf_image }}
          imagePullPolicy: {{ image_pull_policy | default('Never') }}
          command: ["/bin/bash", "-c"]
          args:
            - |
              set -e
              echo "Loading gtp5g kernel module..."
              modprobe gtp5g || true
              lsmod | grep gtp5g
          securityContext:
            privileged: true
          volumeMounts:
            - name: lib-modules
              mountPath: /lib/modules
              readOnly: true

      containers:
        - name: upf
          image: {{ upf_image }}
          imagePullPolicy: {{ image_pull_policy | default('Never') }}
          env:
            - name: LOG_ID
              valueFrom:
                fieldRef:
                  fieldPath: metadata.name
          command: ["/bin/bash", "-c"]
          args:
            - |
              /b5gc/upf -c /b5gc/upf.json -l /var/log/etri5gc/upf/${LOG_ID}.log -v debug

          securityContext:
            privileged: true
            capabilities:
              add:
                - NET_ADMIN
                - SYS_MODULE

          lifecycle:
            postStart:
              exec:
                command:
                  - /bin/bash
                  - -c
                  - |
                    set -e
                    # Wait for upfgtp interface (created by the UPF process)
                    for i in {1..30}; do
                      if ip link show upfgtp &>/dev/null; then
                        echo "upfgtp interface detected"
                        break
                      fi
                      sleep 1
                    done

                    # Configure upfgtp interface (DNN-CIDR-derived)
                    ip addr add {{ upfgtp_ip_cidr }} dev upfgtp || true
                    ip link set upfgtp up

                    # ── DYNAMIC: Routes to MEC ──
                    {{ route_block | indent(20) }}

                    # Enable forwarding
                    sysctl -w net.ipv4.ip_forward=1
                    sysctl -w net.ipv4.conf.all.rp_filter=0
                    sysctl -w net.ipv4.conf.default.rp_filter=0
                    sysctl -w net.ipv4.conf.upfgtp.rp_filter=0 || true

                    # ── DYNAMIC: NAT rules ──
                    {{ nat_block | indent(20) }}

                    echo "UPF networking configured"

            preStop:
              exec:
                command:
                  - /bin/bash
                  - -c
                  - |
                    echo "Cleaning up UPF networking..."
                    {{ preStop_cleanup_block | indent(20) }}

          ports:
            - name: n4
              containerPort: 8805
              protocol: UDP
            - name: sbi
              containerPort: 9001
              protocol: TCP

          volumeMounts:
            - name: upf-config
              mountPath: /b5gc/upf.json
              subPath: upf.json
            - name: upf-logs
              mountPath: /var/log/etri5gc/upf
            - name: lib-modules
              mountPath: /lib/modules
              readOnly: true

          resources:
            requests:
              cpu: "{{ cpu_request | default('500m') }}"
              memory: "{{ mem_request | default('2Gi') }}"
            limits:
              cpu: "{{ cpu_limit | default('500m') }}"
              memory: "{{ mem_limit | default('2Gi') }}"

        - name: upf-exporter
          image: {{ exporter_image }}
          imagePullPolicy: {{ image_pull_policy | default('Never') }}
          env:
            - name: UPF_UID
              valueFrom:
                fieldRef:
                  fieldPath: metadata.uid
            - name: INSTANCE_NAME
              valueFrom:
                fieldRef:
                  fieldPath: metadata.name
          command: ["/app/upf-exporter"]
          args:
            - "-upf-url"
            - "http://{{ upf_vm_ip }}:9001"
            - "-listen"
            - ":9094"
          ports:
            - name: metrics
              containerPort: 9094
              protocol: TCP
          volumeMounts:
            - name: host-cgroup
              mountPath: /host/sys/fs/cgroup
              readOnly: true
          resources:
            requests:
              cpu: "100m"
              memory: "64Mi"
            limits:
              cpu: "200m"
              memory: "128Mi"

      volumes:
        - name: upf-config
          configMap:
            name: upf-config
        - name: upf-logs
          hostPath:
            path: {{ log_host_path | default('/home/upf1/logs') }}
            type: DirectoryOrCreate
        - name: lib-modules
          hostPath:
            path: /lib/modules
            type: Directory
        - name: host-cgroup
          hostPath:
            path: /sys/fs/cgroup
            type: Directory

      restartPolicy: Always
```

### 3.4 Dynamic Snippets

**`snippets/route_block_same_l2.sh.j2`** (Topology A — same `virbr0`):

```bash
# Route to MEC K8s Service CIDR via MEC VM (same L2 segment)
ip route del {{ mec_service_cidr }} dev upfgtp || true
ip route add {{ mec_service_cidr }} via {{ mec_vm_ip }} || true
```

**`snippets/route_block_host_routed.sh.j2`** (Topology B — UPF VM on virbr0, MEC VM on wifi, host routes between):

```bash
# Route to MEC K8s Service CIDR via host PC gateway
# Reason: MEC VM is on a different network segment (wifi bridge);
# traffic must first reach the host PC, which forwards onward to the MEC VM.
ip route del {{ mec_service_cidr }} dev upfgtp || true
ip route add {{ mec_service_cidr }} via {{ host_pc_gateway_ip }} || true
# Note: the host PC must have IP forwarding enabled and a route to the
# MEC VM's network. This is a prerequisite verified during Phase 1.
```

**`snippets/nat_block_standard.sh.j2`:**

```bash
# NAT for traffic from UE subnet to MEC Service CIDR
iptables -t nat -A POSTROUTING -s {{ dnn_cidr }} -d {{ mec_service_cidr }} -j MASQUERADE
iptables -A FORWARD -j ACCEPT
```

**`snippets/preStop_cleanup_standard.sh.j2`:**

```bash
iptables -t nat -D POSTROUTING -s {{ dnn_cidr }} -d {{ mec_service_cidr }} -j MASQUERADE || true
ip route del {{ mec_service_cidr }} via {{ route_next_hop }} || true
ip route del {{ upfgtp_ip_cidr }} dev upfgtp || true
ip link set upfgtp down || true
```

### 3.5 Phase 2 Logic Flow

```python
def phase2_planning(grounding: GroundingContext) -> DeploymentPlan:
    # Step 1: Select base template (currently only one)
    base_template = "upf_basic_k8s_dn.yaml.j2"

    # Step 2: Select dynamic snippets based on topology
    topology = grounding.topology_classification
    if topology == "same_l2_bridge":
        route_snippet = "route_block_same_l2.sh.j2"
        route_next_hop = grounding.mec_target_vm["ip"]
    elif topology == "host_routed":
        route_snippet = "route_block_host_routed.sh.j2"
        route_next_hop = grounding.upf_to_mec_path.next_hop
    else:
        raise EscalationError(f"Unsupported topology: {topology}")

    # Step 3: LLM fills parameters (structured output bound to a JSON schema)
    parameters = llm_synthesize_parameters(
        grounding=grounding,
        template_schema=load_parameter_schema(base_template),
    )

    # Step 4: Render the dynamic snippets first
    route_block = render(route_snippet, {**parameters, "route_next_hop": route_next_hop})
    nat_block = render("nat_block_standard.sh.j2", parameters)
    preStop_block = render("preStop_cleanup_standard.sh.j2",
                          {**parameters, "route_next_hop": route_next_hop})

    # Step 5: Render the main manifest with embedded snippets
    manifest = render(base_template, {
        **parameters,
        "route_block": route_block,
        "nat_block": nat_block,
        "preStop_cleanup_block": preStop_block,
    })

    # Step 6: Generate supporting actions
    preflight = generate_preflight_actions(grounding)
    rollback = generate_rollback_plan(grounding, parameters)

    return DeploymentPlan(
        manifest_yaml=manifest,
        preflight_actions=preflight,
        postdeploy_verifications=[
            "pod_status_running",
            "mesh_registration_success",
            "upfgtp_interface_up",
        ],
        rollback_plan=rollback,
        reasoning_trace=parameters["reasoning"],
    )
```

### 3.6 LLM Parameter Synthesis — JSON Schema

The LLM is asked to produce JSON conforming to this schema (use OpenAI-compatible `response_format={"type": "json_object"}` plus the schema in the system prompt; for Qwen3.x this is reliable when the schema is small and explicit):

```python
PARAMETER_SCHEMA = {
    "type": "object",
    "required": [
        "namespace", "deployment_name", "target_node",
        "primary_slice_sd", "slices", "plmn", "dnn_list", "is_anchor",
        "upf_vm_ip", "upfgtp_ip_cidr", "mesh",
        "mec_service_cidr", "mec_vm_ip", "host_pc_gateway_ip",
        "dnn_cidr", "upf_image", "exporter_image", "reasoning"
    ],
    "properties": {
        "namespace": {"type": "string", "pattern": "^[a-z0-9-]+$"},
        "deployment_name": {"type": "string"},
        "target_node": {"type": "string"},
        "primary_slice_sd": {"type": "string"},
        "slices": {
            "type": "array",
            "items": {"type": "object", "required": ["sd", "sst"]}
        },
        "plmn": {
            "type": "object",
            "required": ["mcc", "mnc"]
        },
        "dnn_list": {"type": "array"},
        "is_anchor": {"type": "boolean"},
        "upf_vm_ip": {
            "type": "string",
            "pattern": "^\\d+\\.\\d+\\.\\d+\\.\\d+$"
        },
        "upfgtp_ip_cidr": {
            "type": "string",
            "description": "IP/prefix for the upfgtp interface; must lie within the DNN CIDR; typically the last usable address.",
            "pattern": "^\\d+\\.\\d+\\.\\d+\\.\\d+/\\d+$"
        },
        "mesh": {
            "type": "object",
            "required": ["registrar_ip"]
        },
        "mec_service_cidr": {"type": "string"},
        "mec_vm_ip": {"type": "string"},
        "host_pc_gateway_ip": {
            "type": "string",
            "description": "Gateway IP used for next-hop when topology is host_routed; same as mec_vm_ip when topology is same_l2_bridge"
        },
        "dnn_cidr": {"type": "string"},
        "upf_image": {"type": "string"},
        "exporter_image": {"type": "string"},
        "reasoning": {
            "type": "object",
            "required": ["upfgtp_ip_choice", "topology_implications", "conflict_avoidance"],
            "properties": {
                "upfgtp_ip_choice": {"type": "string"},
                "topology_implications": {"type": "string"},
                "conflict_avoidance": {"type": "string"}
            }
        }
    }
}
```

### 3.7 Phase 2 System Prompt (Draft)

```text
You are the Planning phase of a UPF deployment agent.

Input: a complete, validated GroundingContext.
Output: a single JSON object matching the parameter schema provided.

Your responsibilities:
1. Choose the upfgtp interface IP from the DNN CIDR.
   - Convention: the last usable host address (for 10.101.0.0/16, use 10.101.0.254/16).
   - Check existing_upfs in the grounding to avoid CIDR / IP conflicts.
2. Determine target_node from upf_target_vm.k8s_node_name.
3. Map slice_definition into the slices array; primary_slice_sd is the slice SD
   declared in the input intent.
4. Resolve next-hop for the MEC route based on grounding.topology_classification:
   - "same_l2_bridge": mec_vm_ip is the direct next hop; set host_pc_gateway_ip
     equal to mec_vm_ip (it will not be used by the same_l2 snippet, but the
     schema requires it).
   - "host_routed": host_pc_gateway_ip is grounding.upf_to_mec_path.next_hop.
5. Fill in the reasoning fields explaining each non-trivial choice — these
   form the auditable trace shown to the operator.

You MUST NOT:
- Invent IPs that are not present in the grounding.
- Choose a topology that differs from grounding.topology_classification.
- Skip the reasoning field.
- Output anything other than the JSON object (no prose, no Markdown fences).
```

---

## 4. Phase 3: Execution & Verification

### 4.1 State Machine

```
[EXECUTE_PREFLIGHT]
  ├─ preflight_ok? ─yes→ [APPLY_MANIFEST]
  └─ preflight_ok? ─no → [ESCALATE: preflight_failed]

[APPLY_MANIFEST]
  ├─ kubectl apply succeeded? ─yes→ [WAIT_POD_READY]
  └─ kubectl apply succeeded? ─no → [DIAGNOSE_APPLY_FAILURE]

[WAIT_POD_READY]  (timeout 60s)
  ├─ pod Running? ─yes→ [VERIFY_MESH_REGISTRATION]
  └─ pod Running? ─no → [DIAGNOSE_POD_FAILURE]

[VERIFY_MESH_REGISTRATION]  (timeout 30s)
  ├─ registered? ─yes→ [SUCCESS]
  └─ registered? ─no → [DIAGNOSE_MESH_FAILURE]

[DIAGNOSE_*]
  ├─ known failure pattern (KB 4)? ─yes→ [REMEDIATE]
  └─ known failure pattern (KB 4)? ─no → [ESCALATE: unknown_failure]

[REMEDIATE]
  ├─ attempts < 2? ─yes→ back to [APPLY_MANIFEST] (with updated context)
  └─ attempts < 2? ─no → [ESCALATE: remediation_exhausted]
```

### 4.2 Phase 3 Tools

| Tool | Purpose |
|---|---|
| `apply_yaml` | SSH to the target host and pipe YAML into `kubectl apply -f -` |
| `delete_upf_deployment` | Rollback: `kubectl delete deployment,configmap -n <ns> -l app=upf` |
| `get_pod_status` | `kubectl get pod -o json` — returns phase, container statuses |
| `get_pod_logs` | `kubectl logs` with options (container, tail, previous) |
| `get_pod_events` | `kubectl get events --field-selector involvedObject.name=...` |
| `describe_pod` | `kubectl describe pod` — readable diagnostic output |
| `check_mesh_registration` | GET against gateway `:7777/mon/endpoints` |
| `rag_retrieve_runbook` | Query KB 4 by failure signature; returns remediation steps |

### 4.3 Failure Diagnosis Flow — Worked Example

```
Symptom: pod status = CrashLoopBackOff
→ get_pod_logs(container="upf", tail=50)
→ Log contains: "Failed to create GTP interface: operation not supported"

LLM reasoning:
"This indicates a gtp5g kernel module issue.
The grounding from Phase 1 showed gtp5g_status.loaded = True at T-5min.
A module unload may have happened since. Re-verify current state."

→ ssh_exec(upf_vm, "lsmod | grep gtp5g")
→ stdout is empty

LLM reasoning:
"gtp5g is no longer loaded. Retrieve the runbook for this signature."

→ rag_retrieve_runbook(signature="Failed to create GTP interface: operation not supported")
→ Runbook returns: load module + verify + redeploy

LLM executes remediation:
→ ssh_exec(upf_vm, "sudo modprobe gtp5g")
→ Verify: ssh_exec(upf_vm, "lsmod | grep gtp5g") → loaded
→ delete_upf_deployment(...)  # clean prior state
→ Loop back to APPLY_MANIFEST (attempt 2)
```

### 4.4 Bounded Autonomy with Operator Escalation

Hard limit: **2 remediation attempts**. After that, the agent **stops** and escalates with:

- Full reasoning trace (all phases)
- Failure mode classification (known vs unknown)
- Recommended manual actions

This differs deliberately from Kubernaut-style aggressive auto-remediation. The framing is **"bounded autonomy with human-in-the-loop escalation"** — a more defensible trust posture for a research paper.

---

## 5. RAG Knowledge Base

### 5.1 Bootstrap Strategy

For the PoC we ship only **KB 4 (Operational Runbooks)** with 5–10 entries. The other KBs (3GPP specs, vendor docs, deployment patterns) can be added later if hallucinations are observed in the relevant parts of reasoning.

### 5.2 KB 4 (Runbooks) — Initial Entries

`kb/runbooks.json`:

```json
[
  {
    "id": "rb-001",
    "failure_signature": "Failed to create GTP interface: operation not supported",
    "layer": "kernel",
    "component": "gtp5g",
    "root_cause": "gtp5g kernel module not loaded on the host",
    "remediation": [
      {"action": "ssh_exec", "command": "sudo modprobe gtp5g"},
      {"action": "verify",   "command": "lsmod | grep gtp5g", "expect_match": "gtp5g"}
    ],
    "applicable_to": ["free5GC", "ETRI5GC"],
    "post_remediation": "redeploy"
  },
  {
    "id": "rb-002",
    "failure_signature": "PFCP association.*timeout|retry-out",
    "layer": "control_plane",
    "component": "n4",
    "root_cause": "N4/PFCP connectivity issue between SMF and UPF",
    "remediation": [
      {"action": "ssh_exec", "command": "ip addr show",            "purpose": "verify UPF bind IP"},
      {"action": "ssh_exec", "command": "ss -ulnp | grep 8805",   "purpose": "verify PFCP port listening"},
      {"action": "ssh_exec", "command": "iptables -L INPUT | grep 8805", "purpose": "check firewall"}
    ],
    "applicable_to": ["free5GC", "ETRI5GC"]
  },
  {
    "id": "rb-003",
    "failure_signature": "duplicate.*IP.*assigned|address already in use",
    "layer": "deployment",
    "component": "upfgtp",
    "root_cause": "CIDR / IP conflict with existing UPF deployment",
    "remediation": [
      {"action": "rerun_phase1", "reason": "Refresh existing_upfs and recompute upfgtp IP"}
    ]
  },
  {
    "id": "rb-004",
    "failure_signature": "ImagePullBackOff|ErrImagePull",
    "layer": "deployment",
    "component": "container_image",
    "root_cause": "Image not present on the target node and not pullable",
    "remediation": [
      {"action": "ssh_exec", "command": "crictl images | grep b5gc-upf-k8s", "purpose": "check local image presence"},
      {"action": "escalate_if_missing", "reason": "Image must be loaded onto the node out-of-band"}
    ]
  },
  {
    "id": "rb-005",
    "failure_signature": "no route to host|Network is unreachable",
    "layer": "networking",
    "component": "routing",
    "root_cause": "Missing or incorrect route between UPF VM and MEC / registrar",
    "remediation": [
      {"action": "analyze_network_path", "purpose": "re-probe topology, may have changed"},
      {"action": "rerun_phase2", "reason": "Recompute route block based on new topology classification"}
    ]
  }
]
```

### 5.3 Retrieval Implementation (Bootstrap)

Use simple regex matching on `failure_signature` against captured log lines / error messages. No embeddings needed at this stage.

```python
import re, json

def rag_retrieve_runbook(error_text: str, kb_path: str = "kb/runbooks.json") -> list[dict]:
    with open(kb_path) as f:
        kb = json.load(f)
    matches = []
    for entry in kb:
        if re.search(entry["failure_signature"], error_text, re.IGNORECASE):
            matches.append(entry)
    return matches
```

Later, if signature matching becomes too rigid, swap to embedding-based retrieval (BGE / nomic) over the same JSON.

---

## 6. LangGraph Workflow

### 6.1 State Definition

```python
from typing import TypedDict, Optional
from langgraph.graph import StateGraph, END

class AgentState(TypedDict):
    intent: dict                            # DeploymentIntent input
    grounding: Optional[GroundingContext]
    plan: Optional[DeploymentPlan]
    execution_attempts: int
    last_failure: Optional[dict]            # {"phase": "wait_pod_ready", "signature": "...", "logs": "..."}
    final_result: Optional[dict]
    reasoning_trace: list[str]              # append-only audit log
```

### 6.2 Graph Construction

```python
graph = StateGraph(AgentState)

# Phase 1
graph.add_node("discovery", run_discovery_react_loop)
graph.add_node("grounding_validator", validate_grounding_complete)

# Phase 2
graph.add_node("template_selector", select_manifest_template)
graph.add_node("manifest_synthesizer", synthesize_manifest)
graph.add_node("plan_validator", validate_plan)            # OPA hook lives here later

# Phase 3
graph.add_node("preflight_executor", execute_preflight)
graph.add_node("applier", apply_manifest)
graph.add_node("verifier", verify_deployment)
graph.add_node("diagnoser", diagnose_failure)
graph.add_node("remediator", remediate_known_failure)
graph.add_node("escalator", escalate_to_operator)

# Edges — Phase 1
graph.add_edge("discovery", "grounding_validator")
graph.add_conditional_edges(
    "grounding_validator",
    lambda s: "discovery" if s["grounding"].missing_fields() else "template_selector",
    {"discovery": "discovery", "template_selector": "template_selector"},
)

# Edges — Phase 2
graph.add_edge("template_selector", "manifest_synthesizer")
graph.add_edge("manifest_synthesizer", "plan_validator")
graph.add_conditional_edges(
    "plan_validator",
    lambda s: "preflight_executor" if s["plan"].is_valid() else "manifest_synthesizer",
    {"preflight_executor": "preflight_executor", "manifest_synthesizer": "manifest_synthesizer"},
)

# Edges — Phase 3
graph.add_edge("preflight_executor", "applier")
graph.add_edge("applier", "verifier")
graph.add_conditional_edges(
    "verifier",
    route_verifier_result,            # SUCCESS → END, FAILURE → diagnoser
    {"END": END, "diagnoser": "diagnoser"},
)
graph.add_conditional_edges(
    "diagnoser",
    lambda s: "remediator" if s["last_failure"]["is_known"] else "escalator",
    {"remediator": "remediator", "escalator": "escalator"},
)
graph.add_conditional_edges(
    "remediator",
    lambda s: "applier" if s["execution_attempts"] < 2 else "escalator",
    {"applier": "applier", "escalator": "escalator"},
)
graph.add_edge("escalator", END)

graph.set_entry_point("discovery")
agent = graph.compile()
```

### 6.3 LLM Binding (Local Qwen via OpenAI-Compatible API)

```python
from langchain_openai import ChatOpenAI

# llama.cpp server example:
#   ./llama-server -m qwen3.5-9B-Q4_K_M.gguf -c 32768 --host 0.0.0.0 --port 8000 --jinja
# vLLM equivalent:
#   vllm serve unsloth/Qwen3.5-9B-Instruct --enable-auto-tool-choice --tool-call-parser qwen3

llm = ChatOpenAI(
    base_url="http://localhost:8000/v1",
    api_key="dummy",                              # local server ignores this
    model="qwen3.5-9b",                           # whatever the server reports
    temperature=0.1,                              # low for reproducibility
    max_tokens=2048,
    model_kwargs={"top_p": 0.8},
)

# Bind tools for ReAct nodes
discovery_llm = llm.bind_tools([
    read_5gc_config_tool,
    ssh_exec_tool,
    kubectl_get_node_tool,
    kubectl_get_pods_tool,
    kubectl_cluster_info_tool,
    get_registered_upfs_tool,
    analyze_network_path_tool,
    rag_retrieve_tool,
])

# For Phase 2 synthesizer, prefer structured output over tools:
synthesizer_llm = llm.with_structured_output(PARAMETER_SCHEMA)
```

> **Validation step before building further**: write a 10-line hello-world that calls a single tool with the local model. If tool-calling fails or is unreliable at 9B, the fallback options are:
> - bump to Qwen3.6-27B or Qwen3.6-35B-A3B (the A3B MoE variant is fast at inference but needs more VRAM)
> - switch to JSON-mode prompting plus manual tool dispatch in Python (the SDK gives you the JSON; you run the tool yourself and feed the result back as a user message)

---

## 7. Project Structure

```
tools/upf-agent/
├── main.py                          # CLI entry point: python main.py <intent.json>
├── agent.py                         # LangGraph wiring
├── config/
│   ├── testbed.yaml                 # VM IPs, SSH users, paths (single source of truth)
│   └── runbooks.json                # KB 4
├── nodes/
│   ├── discovery.py                 # Phase 1 ReAct loop
│   ├── grounding_validator.py
│   ├── template_selector.py
│   ├── manifest_synthesizer.py      # Phase 2 structured-output LLM call
│   ├── plan_validator.py
│   ├── preflight.py
│   ├── applier.py
│   ├── verifier.py
│   ├── diagnoser.py
│   ├── remediator.py
│   └── escalator.py
├── tools/
│   ├── config_reader.py             # read_5gc_config
│   ├── ssh_runner.py                # ssh_exec (paramiko)
│   ├── kubectl_ops.py               # kubectl_get_*, apply_yaml, delete_upf_deployment, get_pod_logs
│   ├── mesh_query.py                # get_registered_upfs, check_mesh_registration
│   ├── network_analysis.py          # analyze_network_path
│   ├── rag.py                       # rag_retrieve, rag_retrieve_runbook
│   └── prometheus.py                # query_prometheus (optional Phase 1)
├── schemas/
│   ├── grounding_context.py
│   ├── deployment_plan.py
│   └── parameter_schema.py
├── templates/
│   ├── manifest/
│   │   └── upf_single.yaml.j2
│   └── snippets/
│       ├── route_block_same_l2.sh.j2
│       ├── route_block_host_routed.sh.j2
│       ├── nat_block_standard.sh.j2
│       └── preStop_cleanup_standard.sh.j2
├── prompts/
│   ├── discovery_system.md
│   ├── synthesizer_system.md
│   └── diagnoser_system.md
├── scenarios/
│   ├── intents/
│   │   ├── s1_happy_path_topology_a.json
│   │   ├── s2_happy_path_topology_b.json     # add when Topology B is ready
│   │   └── s3_failure_recovery.json
│   ├── prep_topology_a.sh
│   ├── inject_gtp5g_failure.sh
│   └── cleanup.sh
└── tests/
    ├── test_template_render.py
    ├── test_network_analysis.py
    └── test_e2e_topology_a.py
```

---

## 8. Testbed Preparation Checklist

### 8.1 Topology A (same_l2_bridge) — currently available

- [ ] UPF VM (192.168.122.50) and MEC VM (192.168.122.110) both attached to `virbr0`
- [ ] `ping` between the two VMs succeeds
- [ ] `kubectl cluster-info` on both VMs returns Service CIDR
- [ ] Gateway VM (192.168.122.103) reachable from UPF VM
- [ ] gtp5g module compiles and installs against the UPF VM host kernel
- [ ] SSH key-based auth set up for the agent's user on all three VMs
- [ ] Container images (`b5gc-upf-k8s`, `b5gc-upf-exporter`) loaded on the UPF VM

### 8.2 Topology B (host_routed) — defer

(Setup steps to revisit after Topology A end-to-end is working.)

- [ ] Host PC has a wifi adapter and a bridge configuration (e.g., `br-wifi`)
- [ ] MEC VM attached to the wifi bridge instead of `virbr0`
- [ ] Host PC has `net.ipv4.ip_forward=1`
- [ ] Host PC has routes between the `virbr0` subnet and the wifi subnet
- [ ] `iptables` FORWARD chain accepts traffic between the two networks
- [ ] `ping` from UPF VM → MEC VM (transits the host) succeeds
- [ ] `ping` from UPF VM → MEC Service CIDR (requires a route on the host) succeeds

### 8.3 Failure Injection (for Scenario 3 demos)

```bash
# Before demo: trigger the gtp5g failure
ssh upf-vm "sudo rmmod gtp5g"

# After demo (safety cleanup; the agent should have done this already)
ssh upf-vm "sudo modprobe gtp5g"
```

Capture these into `scenarios/inject_gtp5g_failure.sh` and `scenarios/cleanup.sh`.

---

## 9. Implementation Roadmap

### Week 1 — Foundation

- [ ] Project structure skeleton (`tools/upf-agent/`)
- [ ] LangGraph state-machine skeleton with no-op nodes
- [ ] Hello-world: local Qwen via `ChatOpenAI` answering a trivial tool call
- [ ] SSH runner with paramiko + key-based auth
- [ ] Convert the current ETRI5GC YAML into `upf_single.yaml.j2`
- [ ] Implement Phase 1 tools: `read_5gc_config`, `kubectl_get_*`, `ssh_exec`, `get_registered_upfs`
- [ ] Verify: Phase 1 runs end-to-end on Topology A, prints a complete GroundingContext (manual inspection)

### Week 2 — Network Analysis + Planning

- [ ] Implement `analyze_network_path`
- [ ] Test on Topology A; verify the LLM correctly classifies as `same_l2_bridge`
- [ ] Implement Phase 2: template rendering + LLM parameter synthesis (structured output)
- [ ] Curate the two route snippets + NAT snippet
- [ ] Verify: agent generates a manifest that matches the existing working YAML byte-equivalent (modulo formatting)

### Week 3 — Execution & Failure Handling

- [ ] Implement Phase 3: applier, verifier, diagnoser, remediator
- [ ] Curate `kb/runbooks.json` with the five bootstrap entries
- [ ] Implement regex-based RAG retrieval
- [ ] Test Scenario 1 (happy path) end-to-end on Topology A
- [ ] Test Scenario 3 (gtp5g unloaded) — agent must detect, remediate, redeploy, verify success

### Week 4 — Polish & Evaluation Setup

- [ ] Structured JSON reasoning trace per phase (audit-grade)
- [ ] Metrics: per-phase wall-clock time, LLM token usage, tool call count, success rate
- [ ] Document scenarios for reproducibility (a fresh clone + scripts → runnable demo)
- [ ] Initial paper outline: architecture diagram, scenario walkthroughs, contribution claims

---

## 10. Evaluation Hooks (For Paper)

These should be designed in from the start so they don't require retrofitting later.

| Metric | What it measures | Captured where |
|---|---|---|
| End-to-end deployment success rate | Fraction of scenarios where the agent terminates in SUCCESS | Final result of `agent.invoke` |
| Manifest correctness | Does the generated YAML match a known-good reference (modulo expected variation)? | Phase 2 output, compared offline |
| Topology classification accuracy | Does the LLM choose the correct topology label? | Phase 1 grounding output vs ground truth |
| Recovery success rate (S3) | Does the agent recover from `rmmod gtp5g` and reach SUCCESS? | Phase 3 final state |
| Wall-clock latency per phase | Time spent in discovery / planning / execution | LangGraph node entry/exit timestamps |
| LLM token usage per phase | Input + output tokens | LangChain callbacks |
| Tool call count per phase | Number of tool invocations | LangChain callbacks |
| Reasoning quality (qualitative) | Are the reasoning fields coherent and accurate? | Manual review of trace |

### 10.1 Ablations Worth Running

- **Pure end-to-end manifest generation** (no template, no snippets) — same model, same prompt context. Show success rate and manifest correctness drop.
- **No grounding** (skip Phase 1, pass intent directly to Phase 2) — show the agent hallucinates IPs and routes.
- **Static template only** (no LLM parameter filling) — show inability to adapt to Topology B.

These three ablations directly support the central thesis: structured agentic workflow + grounded reasoning + curated templates outperforms each component alone.

---

## 11. Out of Scope (For PoC)

Documented here so we don't get distracted:

- ULCL (I-UPF + PSA-UPF coordination) — extension after single UPF is working
- Multi-homing UPF (IPv4v6) — extension
- Concurrent multi-UPF deployment with cross-deployment constraints — separate research direction
- Embedding-based RAG — defer until regex matching shows limitations
- OPA / Kyverno policy validation in `plan_validator` — placeholder for now
- Prometheus-driven capacity-aware decisions — placeholder; tool stubbed
- Tunneled topology (VXLAN / IPsec) — agent escalates instead

---

## 12. Open Questions Tracked

1. How does Qwen3.5-9B perform on the tool-calling discipline of Phase 1's ReAct loop? If poor, escalate to 27B / 35B-A3B, or fall back to JSON-mode plus manual dispatch.
2. Is regex matching expressive enough for KB 4 retrieval at PoC scale? Revisit after Scenarios 1 and 3 are stable.
3. Should the agent's reasoning trace be embedded in Kubernetes annotations on the deployed object (for in-cluster audit)? Nice to have.
4. How to handle clock skew between SSH-observed state and kubectl-observed state? Phase 1 should record timestamps.

---

## Appendix A — Example Run Trace (Expected, Topology A, Scenario 1)

```
[Phase 1: Discovery]
  T+0.0s   discovery node starts
  T+0.1s   tool: read_5gc_config("nsm.json") → DNN, slices, mesh registrar
  T+0.4s   tool: read_5gc_config("upf.json") → PLMN
  T+0.6s   tool: ssh_exec(upf_vm, "uname -r") → kernel 5.15.0-94
  T+0.9s   tool: ssh_exec(upf_vm, "lsmod | grep gtp5g") → loaded
  T+1.2s   tool: kubectl_get_node(upf_vm) → capacity, node name
  T+1.6s   tool: kubectl_cluster_info(mec_vm) → Service CIDR 10.96.0.0/12
  T+2.0s   tool: analyze_network_path(upf_vm, mec_vm_ip) → ip route get shows direct route
  T+2.5s   tool: analyze_network_path(upf_vm, registrar_ip) → direct route
  T+2.8s   LLM classifies topology = "same_l2_bridge"
  T+3.0s   tool: get_registered_upfs(gateway) → empty list, no conflict
  T+3.2s   grounding_validator: GroundingContext.is_complete() == True → proceed

[Phase 2: Planning]
  T+3.3s   template_selector: chose upf_single.yaml.j2
  T+3.4s   manifest_synthesizer: LLM JSON output with parameters + reasoning
  T+5.1s   render route_block_same_l2 + nat_block + main template
  T+5.2s   plan_validator: schema OK → proceed

[Phase 3: Execution]
  T+5.3s   preflight_executor: gtp5g already loaded, no action
  T+5.4s   applier: kubectl apply -f - → namespace/configmap/deployment created
  T+5.6s   verifier (loop, 5s interval): pod = ContainerCreating → Running at T+27s
  T+27.5s  verifier: check_mesh_registration → UPF registered ✓
  T+27.6s  SUCCESS

[Final]
  reasoning_trace exported to logs/runs/<timestamp>.json
```
