# LangGraph Design — UPF Deployment Agent

A high-level description of the agentic architecture used to autonomously deploy and
verify a 5G UPF (User Plane Function) on a Kubernetes-on-VM testbed.

The system is a single `StateGraph` (LangGraph) that drives a full lifecycle:
**Discovery → Routing config → Apply → Verification → (self-heal / human) → Final.**
It mixes LLM-driven ReAct nodes (with MCP tools) and deterministic Python nodes
(SSH / `kubectl` / Jinja2 rendering).

Entry point: `main.py` builds the initial `AgentState` and streams the compiled graph.
Graph wiring: `graph/graph.py`. Shared state: `graph/state.py`.

---

## Graph Topology

Each node appears once. Solid arrows are fixed edges; the rest are conditional
branches (labeled with their condition). Both routers can loop back to earlier
nodes, forming the self-heal / retry cycle.

```
  START
    │
    ▼
 discovery ──► routing_config ──► apply ──► verification
 (LLM+MCP)     (LLM+MCP)          (exec)    (exec)
                    ▲               ▲            │
                    │               │            │  verification_router
                    │               │            ▼
                    │               │      ┌───────────────────────────────┐
                    │               │      │ all pass ............► final ► END
                    │               │      │ pod down / no SMF reg .► resolve
   1st N6 fail ─────┘               │      │ N6 fail >1 time ......► human_approval
                    (from verify)   │      └───────────────────────────────┘
                                    │            │
                                    │            │  resolve  (LLM+MCP)
                                    │            ▼
                                    │      ┌──────────────────────────────┐
                                    └──────┤ tool fixed it ......► apply   │
                                           │ no tool fix ........► human_approval
                                           └──────────────────────────────┘

           human_approval ──► verification        (operator confirms, then re-verify)
```

**Edge list (authoritative — from `graph/graph.py`):**

- `START → discovery`
- `discovery → routing_config`
- `routing_config → apply`
- `apply → verification`
- `verification → {resolve | routing_config | human_approval | final}` (conditional)
- `resolve → {apply | human_approval}` (conditional)
- `human_approval → verification`
- `final → END`

### Nodes

| Node | Type | Responsibility |
|---|---|---|
| `discovery` | LLM ReAct + MCP (`:8000`) | Grounding & discovery — calls 5G MCP tools to populate `GroundingContext` (PLMN, slice, DNN, mesh registrar, UPF/MEC VM IPs, network paths). |
| `routing_config` | LLM ReAct + MCP (`:8001`) | Determines the N6 routing/NAT configuration needed on the UPF VM and any intermediate router, based on discovered topology. Emits a structured `plan`. |
| `apply` | Deterministic (SSH + Jinja2 + `kubectl`) | Renders the UPF manifest and route/NAT snippets from `jinja_templates/`, SSHes to the target VM, and applies them (`kubectl apply`, route/NAT commands). |
| `verification` | Deterministic (SSH + `kubectl`) | Checks pod running status, UPF error/warning logs, SMF registration, and N6 reachability (curl/traceroute UPF→MEC). Writes `last_verification_result`. |
| `resolve` | LLM ReAct + MCP (`:8002`) | Fault self-healing — inspects the failure and decides whether an available MCP tool can fix it, or whether human help is needed. Structured output. |
| `human_approval` | Human-in-the-loop | Prints a suggestion, blocks on operator input (`confirm`), then re-verifies. |
| `final` | Deterministic | Terminal success node → `END`. |

---

## Deployment Intent (graph input)

The graph is seeded (`main.py`) with an `intent` dict — the human's declarative
request. It carries the "what", and `discovery` resolves it into the concrete "how"
(`GroundingContext`).

```python
intent = {
    "plmn":              {"mcc": "001", "mnc": "01"},   # public land mobile network id
    "slices":            [{"sst": 1, "sd": "010203"}],  # network slice(s): slice/service type + differentiator
    "data_network_name": "kubernetes",                  # DNN — resolves to a UE CIDR via nsm_info()
    "is_anchor_upf":     "yes",                          # anchor (PSA) UPF vs. intermediate
    "target_vm_node":    "upf1",                         # k8s node name → UPF VM IP (upf_vm_info)
    "target_mec_node":   "mec1",                         # MEC node name  → MEC VM IP + service CIDR (mec_vm_info)
    "transport_network": "tran1",                        # transport interface on the UPF pod
    "upf_pod_spec": {                                    # k8s resource request/limit for the UPF pod
        "replica":     1,
        "cpu_request": "500m", "cpu_limit": "500m",
        "mem_request": "2Gi",  "mem_limit": "2Gi",
    },
}
```

`main.py` ships two variants that exercise both topologies: `intent` (target
`mec1`, **same_l3**) and `intent_dif` (target `mec2`, **different_l3_via_intermediate_router**).

---

## Jinja2 Templates (`jinja_templates/`)

`apply` renders a manifest from these; `routing_config` selects/produces the shell
snippets. All snippets are rendered with `StrictUndefined` (missing var → hard error).

**Manifest**
- `manifest/upf_single.yaml.j2` — the full single-UPF Kubernetes manifest (pod spec,
  resources, transport interface, and the embedded route/NAT/preStop snippets).

**Snippets** (`snippet/*.sh.j2`) — small shell blocks injected into the manifest or run over SSH:

| Snippet | When used | What it does |
|---|---|---|
| `route_block_same_l3.sh.j2` | **same_l3** topology | `ip route add <mec_cidr> via <mec_vm_ip>` — MEC VM is the direct next hop. |
| `route_block_different_l3_via_intermediate_router.sh.j2` | **different_l3** topology | Only deletes the stale `upfgtp` route; relies on the UPF VM's default gateway to reach the MEC (no explicit `ip route add`). |
| `nat_block_standard.sh.j2` | always | MASQUERADEs UE traffic (`ue_cidr → mec_cidr`) and accepts FORWARD — N6 egress NAT on the UPF VM. |
| `intermediate_router_forward_block.sh.j2` | **different_l3** only | FORWARD ACCEPT rules on the intermediate router (host PC) for both directions between the UPF subnet and MEC interface. Rendered with router-side params (`upf_interface`, `mec_interface`, `upf_subnet`). |
| `preStop_cleanup_standard.sh.j2` | always (pod teardown) | Reverses NAT/route/`upfgtp` state on pod stop — deletes the MASQUERADE rule, routes, and brings the `upfgtp` link down. |

**Topology selection logic:** the same_l3 vs different_l3 choice (which route block to
use, and whether an intermediate-router forward block is needed) is what
`routing_config` decides from the discovered `upf_to_mec_path`, and is recorded in
`plan.route_reason` / `plan.intermediate_router_reason`.

---

## MCP Servers & Tools

Tools are served over MCP (FastMCP) and consumed by the LLM nodes via
`langchain_mcp_adapters.MultiServerMCPClient`. There is **one server per LLM node
concern**, each on its own port, and each must be running before the graph starts.

### `5G MCP` — `tools/mcp_server_5g.py` (`:8000`) — used by `discovery`
Discovery/grounding tools that resolve intent + infrastructure state into `GroundingContext`.

| Tool | Signature | Returns |
|---|---|---|
| `gateway_info` | `()` | 5G NF registration gateway info (mesh registrar). |
| `nsm_info` | `()` | NSM config (nsm.json): PLMN, slices, data networks, transport-network mapping. |
| `upf_vm_info` | `(upf_node_name)` | `{upf_vm_ip}` for the named UPF node. |
| `mec_vm_info` | `(mec_node_name)` | `{mec_vm_ip, mec_service_cidr}` for the named MEC node. |
| `topology_info` | `(upf_ip, destination_ip)` | Ordered list of L3-hop `NetworkPathInfo` segments; single segment = same L3, multiple = via intermediate router(s). |
| `get_usable_upfgtp_ip` | `(ue_cidr)` | A usable UPF GTP-U IP from the UE CIDR (raises if none). |

### `routing_info_mcp` — `tools/mcp_server_route.py` (`:8001`) — used by `routing_config`
Live network-state inspection so the planner can choose the right route/NAT/forward blocks.

| Tool | Signature | Returns |
|---|---|---|
| `routing_info` | `(node_ip)` | Current network config of a machine: active interfaces, `ip route` table, POSTROUTING NAT rules, and REJECT rules. |

### `fix_deployment_mcp` — `tools/mcp_server_fix.py` (`:8002`) — used by `resolve`
Remediation tools the fault resolver can invoke to self-heal a failed deployment.

| Tool | Signature | When to use / does |
|---|---|---|
| `verify_smf_availability` | `()` | Use when the UPF registered with the Gateway Registration Function but failed to reach the SMF; verifies and fixes SMF-side problems. |
| `enable_gtp5g` | `(node_ip)` | Use when a gtp5g-related problem shows in the log; installs and enables the GTP5G kernel module on the machine. |

---

## Expected Input / Output per Node

Each node reads some fields of `AgentState` and returns a partial dict that LangGraph
merges back into the state. Below, **Reads** = state fields consumed, **Writes** =
keys returned by the node.

### `discovery` (LLM ReAct + MCP `5G MCP` `:8000`)
- **Prompt:** `prompts/prompt_discovery.py` — instructs the agent to fill *every*
  field of the `GroundingContext` from the `intent`, calling tools to discover
  whatever the intent does not directly provide, derive `deployment_name` itself,
  and report which fields (if any) remain unknown.
- **MCP server:** `5G MCP` (`:8000`) — `gateway_info`, `nsm_info`, `upf_vm_info`,
  `mec_vm_info`, `topology_info`, `get_usable_upfgtp_ip`.
- **Reads:** `intent`, `messages`
- **Writes:** `grounding` (populated `GroundingContext`), `is_lacking_grounding_info`,
  `lacking_grounding_fields`, `messages`

**What the `GroundingContext` includes** — the single object the rest of the graph
depends on. Discovery resolves the declarative intent into these concrete values
(`data_schema/grounding_context.py`):

| Field | Source | Meaning |
|---|---|---|
| `plmn_id` | intent | `{mcc, mnc}` network identity |
| `slice_definition` | intent | `{sst, sd}` network slice |
| `dnn_definition` | intent + `nsm_info()` | `{name, ue_cidr}` — data network + its UE address pool |
| `mesh_registrar` | `gateway_info()` | mesh registration gateway IP the UPF registers to |
| `upf_target_vm` | intent + `upf_vm_info()` | `{k8s_node_name, ip}` of the UPF VM |
| `mec_target_vm` | intent + `mec_vm_info()` | `{ip}` of the MEC VM |
| `mec_service_cidr` | `mec_vm_info()` | Kubernetes Service CIDR of the MEC cluster |
| `upf_to_mec_path` | `topology_info(upf_ip, mec_ip)` | ordered L3 hops UPF→MEC (drives topology choice) |
| `upf_to_registrar_path` | `topology_info(upf_ip, registrar_ip)` | ordered L3 hops UPF→registrar |
| `deployment_name` | derived | `"upf-<sd>-<upf_vm_ip>"` |
| `is_anchor` | intent | anchor (PSA) UPF flag |
| `upfgtp_ip` | `get_usable_upfgtp_ip(ue_cidr)` | GTP-U IP assigned to the `upfgtp` interface |
| `cpu/mem_request`, `cpu/mem_limit`, `tran_interface` | intent | pod resources + transport interface |

`route_next_hop` is a derived property: MEC VM IP when `upf_to_mec_path` is a single
hop (same_l3), else the intermediate router IP (different_l3). `is_complete()` /
`missing_fields()` gate progress to the next node.

```python
{
  "grounding": GroundingContext(plmn_id={...}, slice_definition={...}, dnn_definition={...},
                                mesh_registrar={...}, upf_target_vm={...}, mec_target_vm={...},
                                mec_service_cidr="10.96.0.0/12",
                                upf_to_mec_path=[...], upf_to_registrar_path=[...],
                                upfgtp_ip="...", deployment_name="upf-010203-192.168.122.50"),
  "is_lacking_grounding_info": False,
  "lacking_grounding_fields": None,
  "messages": [...],
}
```

### `routing_config` (LLM ReAct + MCP `routing_info_mcp` `:8001`)
- **Prompt:** `prompts/prompt_routing_config.py` — the "Planning phase". It is given
  the `upf_to_mec_path` and the catalogue of allowed Jinja routing snippets (with
  each snippet's *use-where* / *use-when* and template body inlined). It must first
  call `routing_info` to read the live network config of the UPF VM (and any
  intermediate router), watch for REJECT rules blocking the path and for a missing
  return route to the UE CIDR, then choose which route/NAT/forward blocks to apply.
- **MCP server:** `routing_info_mcp` (`:8001`) — `routing_info(node_ip)`.
- **Reads:** `grounding` (topology / VM IPs), `plan`
- **Writes:** `plan` (routing/NAT decision merged onto existing plan)
```python
{
  "plan": {
    **prev_plan,
    "upf_nat_block": "<rendered NAT snippet>",
    "upf_route_block": "<rendered route snippet>",         # empty for different_l3 topology
    "intermediate_router_block": "<forward rules or ''>",
    "forward_block_params": {...} | None,
    "nat_reason": "...", "route_reason": "...", "intermediate_router_reason": "...",
  }
}
```

### `apply` (deterministic: Jinja2 + SSH + `kubectl`)
- **Reads:** `grounding`, `plan` (snippets + pod spec)
- **Writes:** `plan.upf_yaml_path` (remote path of the applied manifest)
- **How the YAML is generated:** `apply` renders `manifest/upf_single.yaml.j2` where
  the **UPF-specific values come from the `GroundingContext`** — `deployment_name`,
  `upfgtp_ip`, `plmn_id`, `slice_definition`, `dnn_definition`, `tran_interface`,
  the CPU/mem requests & limits, `upf_target_vm.k8s_node_name` (node placement),
  `mesh_registrar`, etc. — while the **network-configuration portion** (the route,
  NAT, and preStop cleanup blocks embedded in the manifest) is the **snippet text
  chosen by `routing_config` and stored in `plan`** (`upf_route_block`,
  `upf_nat_block`, preStop cleanup). So the manifest = *grounding parameters* +
  *routing_config's selected snippets*.
- **Side effects:** SSHes to the UPF VM, writes the rendered manifest, runs
  `kubectl delete`/`apply`, and applies the intermediate-router forward block (if
  the topology requires one).
```python
{ "plan": { **prev_plan, "upf_yaml_path": "output/upf-010203-192.168.122.50.yaml" } }
```

### `verification` (deterministic: SSH + `kubectl` + curl/traceroute)
- **Reads:** `grounding` (UPF/MEC IPs), remote pod/log state
- **Writes:** `last_verification_result`
```python
{
  "last_verification_result": {
    "pod_running_status": ['upf => {"running": ...}'],
    "pod_error_log": "",
    "upf_log_warning": [...],                # filtered to last ~10 min
    "upf_log_register_smf": "<smf reg line or ''>",
    "n6_route_status": "Success" | "<traceroute output>",
    "n6_failed_count": 0,
  }
}
```
> This output is what `verification_router` branches on.

### `resolve` (LLM ReAct + MCP `fix_deployment_mcp` `:8002`)
- **Prompt:** `prompts/prompt_resolve.py` — describes the expected healthy sequence
  (pod Running → registered with the Gateway Registration Function → registered with
  the SMF) and feeds the agent the applied UPF YAML, pod status, pod log, UPF↔control-plane
  registration log, and warning log. The agent must either call a fix tool or, if none
  fits, summarize the issue and produce a human suggestion (structured output).
- **MCP server:** `fix_deployment_mcp` (`:8002`) — `verify_smf_availability`,
  `enable_gtp5g(node_ip)`.
- **Reads:** `last_verification_result`, `grounding`, `messages`
- **Writes:** `last_issue_resolve`
```python
{
  "last_issue_resolve": {
    "is_tool_resolve_issue": "yes" | "no",   # branched on by resolver_router
    "suggest_for_human": "<issue summary + suggestion, or 'No human support required'>",
  }
}
```

### `human_approval` (human-in-the-loop)
- **Reads:** `grounding`, `last_verification_result`, `last_issue_resolve`
- **Writes:** `{"approved": True}` once operator types `confirm` (blocking `input()`)

### `final` (terminal)
- **Reads:** — (prints success summary)
- **Writes:** `{}` → `END`

---

## Control Flow (conditional edges)

Two router functions in `graph/graph.py` decide branching:

**`verification_router`** (after `verification`):
- Pod not running **or** UPF failed to register to SMF → `resolve`
- N6 route status `Success` → `final`
- N6 failed **> 1 time** → `human_approval`
- N6 failed **first time** → `routing_config` (retry routing)

**`resolver_router`** (after `resolve`):
- An MCP tool resolved the issue → `apply` (re-apply + re-verify)
- No tool could fix it → `human_approval`

Fixed edges: `START→discovery→routing_config→apply→verification`,
`resolve→apply` (on success), `human_approval→verification`, `final→END`.

This gives the graph a **verify → diagnose → fix → re-verify** loop with a bounded
escalation to a human operator.

---

## Shared State (`AgentState`)

A `TypedDict` passed between all nodes:

| Field | Meaning |
|---|---|
| `intent` | The deployment request (`DeploymentIntent`): PLMN, slices, DNN, anchor flag, target VM/MEC nodes, pod spec. |
| `messages` | Cumulative agent conversation (`add_messages` reducer) for the ReAct nodes. |
| `grounding` | `GroundingContext` filled by discovery; gate for proceeding. |
| `is_lacking_grounding_info` / `lacking_grounding_fields` | Grounding completeness flags. |
| `plan` | Routing/NAT config plan (route block, NAT block, intermediate-router block + reasons, rendered YAML path). |
| `last_verification_result` | Pod status, logs, SMF registration, N6 route status & failure count. |
| `last_issue_resolve` | Resolver output — whether a tool fixed it and/or a human suggestion. |
| `reasoning_trace` | Free-form reasoning log. |

---

## LLM & Tooling

- **LLM**: local OpenAI-compatible server via `langchain_openai.ChatOpenAI`
  (`llm/llm.py`), `temperature=0`, thinking disabled.
- **Tools**: exposed over **MCP** (`langchain_mcp_adapters.MultiServerMCPClient`),
  with one MCP server per LLM node concern:
  - `:8000` — 5G/discovery tools (grounding data, VM IPs, topology paths)
  - `:8001` — routing-info tools (interfaces, subnets)
  - `:8002` — fault-resolution tools
- **Structured output**: Pydantic schemas used in `routing_config` and `resolve`
  to force machine-readable decisions.
- **Execution side effects**: `apply` and `verification` use `paramiko` SSH +
  remote `kubectl`, and `jinja2` (`StrictUndefined`) to render manifests/snippets.

---

## Design Notes

- **Separation of reasoning vs. action**: LLM nodes reason and select tools;
  deterministic nodes perform irreversible actions (apply/verify) so behavior is
  predictable and auditable.
- **Self-healing with bounded autonomy**: the graph retries and self-repairs, but
  escalates to `human_approval` when a tool can't resolve the fault or N6
  verification repeatedly fails.
- **Topology-aware**: routing differs for `same_l3` vs
  `different_l3_via_intermediate_router` topologies, driven by discovered network
  paths (see `CLAUDE.md` for canonical topology names).
