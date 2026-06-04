from fastmcp import FastMCP
from pathlib import Path
import json
import paramiko
import re

mcp = FastMCP("5G MCP")

@mcp.tool()
async def gateway_info() -> dict:
    """Read the 5G Network function registration gateway information from the JSON file and return it as a dictionary.
    
    Args:
        None

    Returns:
        The JSON content of the 5G network function registration gateway information file.
    """
    gateway_path = Path("/home/etrimnt/Downloads/etrib5gc-main/config/gateway.json")

    if not gateway_path.exists():
        raise FileNotFoundError(f"Gateway information file not found at {gateway_path}")    

    with gateway_path.open() as f:
        gateway_info = json.load(f) 

    print("Retrieved 5G Network function registration Gateway information successfully")

    return gateway_info

@mcp.tool()
async def nsm_info() -> dict:
    """
    Retrieve the contents of the central Network Slice Manager (NSM) configuration file (nsm.json). 
    Use this tool to inspect ETRI 5G core network's slice, PLMN, data network, transport network configuration mapping, including:
    - PLMN Identification: The home Mobile Country Code (MCC) and Mobile Network Code (MNC).
    - PLMN Peers: Partner networks, SEPP endpoints, and slice mappings for roaming.
    - Transport Networks: Available transport network name
    - Data Networks: Data Network Name (DNN), CIDR blocks for UE IP address allocation, DHCP server, DNS server settings of each data network
    - Slices: Network slice definitions (Slice/Service Type (SST) and Slice Differentiator (SD)) and mapping of supported data networks of each slice.
    - AMF Sets: Access and Mobility Management Function Sets ID and mapping of their supported slices.

    Args:
        None

    Returns:
        The JSON content of the NSM configuration file.
    """
    nsm_path = Path("/home/etrimnt/Downloads/etrib5gc-main/config/nsm.json")

    if not nsm_path.exists():
        raise FileNotFoundError(f"NSM information file not found at {nsm_path}")    

    with nsm_path.open() as f:
        nsm_info = json.load(f) 

    nsm_info.pop("udr", None)
    nsm_info.pop("suciProfiles", None)
    nsm_info.pop("mesh", None)

    print("Retrieved 5G NSM information successfully")
    return nsm_info

@mcp.tool()
async def upf_vm_info(upf_node_name: str) -> dict:
    """
    Retrieve the IP address of the VM associated with a specific UPF node.

    Args:
        upf_node_name: The name of the UPF node for which to retrieve VM information.

    Returns:
        A dictionary containing the IP address of the UPF node's VM, with the key "upf_vm_ip".
    """
    print (f"Retrieving VM information for UPF node '{upf_node_name}'...")
    upf_data_path = Path("/home/etrimnt/Downloads/etrib5gc-main/tools/agent-upf-deployment/database/upf_ip_data.json")
    with open(upf_data_path, "r") as f:
        upf_data = json.load(f)

    if upf_node_name in upf_data:
        print(f"Retrieved IP for UPF node '{upf_node_name}': {upf_data[upf_node_name]['vm_ip']}")
        return {"upf_vm_ip":upf_data[upf_node_name]["vm_ip"]}
    else:
        raise ValueError(f"UPF node '{upf_node_name}' not found.")


@mcp.tool()
async def mec_vm_info(mec_node_name: str) -> dict:
    """
    Retrieve the IP address of the VM associated with a specific MEC node.

    Args:
        mec_node_name: The name of the MEC node for which to retrieve VM information.

    Returns:
        A dictionary containing:
        - the IP address of the MEC node's VM, with the key "mec_vm_ip"
        - the Kubernetes Service CIDR of the MEC node, with the key "mec_service_cidr"
    """
    print(f"Retrieving VM information for MEC node '{mec_node_name}'...")
    mec_data_path = Path("/home/etrimnt/Downloads/etrib5gc-main/tools/agent-upf-deployment/database/mec_data.json")
    with open(mec_data_path, "r") as f:
        mec_data = json.load(f)

    if mec_node_name in mec_data:
        mec_ip = mec_data[mec_node_name]["mec_ip"]

        secret_path = Path("/home/etrimnt/Downloads/etrib5gc-main/tools/agent-upf-deployment/secret.json")
        with open(secret_path, "r") as f:
            secret = json.load(f)

        USER = secret[mec_ip]["user"]
        PASSWORD = secret[mec_ip]["password"]

        command_svc_type = "kubectl get svc other-detection-svc -o jsonpath='{.spec.type}'"

        command = (
            "kubectl cluster-info dump "
            "| grep -m 1 service-cluster-ip-range"
        )

        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        ssh.connect(
            hostname=mec_ip,
            username=USER,
            password=PASSWORD,
        )

        stdinn, stdout, stderr = ssh.exec_command(command_svc_type)

        output_type = stdout.read().decode().strip()

        if output_type == "ClusterIP":
            stdinn, stdout, stderr = ssh.exec_command(command)
            output = stdout.read().decode().strip()
            ssh.close()

            print("ClusterIP output:")
            print(output)

            match = re.search(
                r"service-cluster-ip-range=([0-9./]+)",
                output
            )

            if match:
                service_cidr = match.group(1)
                return {"mec_vm_ip": mec_ip, "mec_service_cidr": service_cidr}
            else:
                raise ValueError("Could not extract service-cluster-ip-range from the command output.")

        else:
            ssh.close()
            cidr = ".".join(mec_ip.split(".")[:3]) + ".0/24"
            print("NodePort service detected, using Node IP subnet:", cidr)
            return {"mec_vm_ip": mec_ip, "mec_service_cidr": cidr}
        

        

    else:
        raise ValueError(f"MEC node '{mec_node_name}' not found.")
    

@mcp.tool()
async def topology_info(upf_ip: str, destination_ip: str) -> list:
    """
    Retrieve the network path topology from a UPF node to a destination node.

    The path is described as an ordered list of NetworkPathInfo segments, where each
    segment represents one L3 hop. A single-segment list means the destination is
    directly reachable on the same L3 network. A multi-segment list means traffic
    passes through one or more intermediate routers.

    Each NetworkPathInfo segment contains:
    - src_ip: Source IP of this segment
    - l3_network: The L3 subnet for this segment (CIDR notation)
    - next_hop: dict with:
        - is_router (bool): True if the next hop is an intermediate router
        - ip_list (list[str]): IPs of the next hop node (multiple IPs if it is a
          router with interfaces on more than one subnet)

    Args:
        upf_ip: The IP address of the UPF VM (source node).
        destination_ip: The IP address of the destination node (e.g., MEC VM).

    Returns:
        An ordered list of NetworkPathInfo dicts describing each segment of the path.

    Raises:
        ValueError: If no topology entry exists for the given src/dst pair.
    """
    print(f"Retrieving topology information for path '{upf_ip} -> {destination_ip}'...")
    topology_path = Path("/home/etrimnt/Downloads/etrib5gc-main/tools/agent-upf-deployment/database/upf_topology_data.json")
    with open(topology_path, "r") as f:
        topology_data = json.load(f)

    key = f"{upf_ip}->{destination_ip}"
    if key not in topology_data:
        raise ValueError(f"No topology entry found for path '{key}'.")

    print(f"Retrieved topology information for path '{key}' successfully.")
    return topology_data[key]

@mcp.tool()
async def get_usable_upfgtp_ip(ue_cidr: str) -> str:
    """
    Get a usable UPF GTP-U IP address from the given UE CIDR block decided by the 5G Network Operator.

    Args:
        ue_cidr: The CIDR block for the UE network.

    Returns:
        A usable UPF GTP-U IP address.

    Raises:
        ValueError: If no usable UPF GTP-U IP address is found.
    """
    print(f"Allocating usable UPF GTP-U IP from UE CIDR '{ue_cidr}'...")
    ip, prefix = ue_cidr.split("/")

    octets = ip.split(".")
    octets[3] = "254"

    print(f"Allocated UPF GTP-U IP: {'.'.join(octets)}/{prefix}")
    return f"{'.'.join(octets)}/{prefix}"


if __name__ == "__main__":
    # Ensure you run this server first
    mcp.run(transport="http")