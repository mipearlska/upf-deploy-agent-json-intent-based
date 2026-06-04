from fastmcp import FastMCP
from pathlib import Path
import json
import paramiko
import re

mcp = FastMCP("routing_info_mcp")

@mcp.tool()
async def routing_info(node_ip: str) -> str:
    """
    Retrieve the current routing configuration of the given IP machine

    Args:
        node_ip: The IP of the requested node

    Returns:
        A document that provide:
        - Active network interfaces of the machine
        - Active ip route configuration at the machine
        - Active POSTROUTING NAT rule at the machine
        - ACtive REJECT packet rule at the machine
    """
    print(f"Retrieving Routing information of '{node_ip}'...")

    secret_path = Path("/home/etrimnt/Downloads/etrib5gc-main/tools/agent-upf-deployment/secret.json")
    with open(secret_path, "r") as f:
        secret = json.load(f)

    if node_ip not in secret:
        raise ValueError(f"Node IP '{node_ip}' not found in node management file.")
    
    if node_ip == "192.168.122.110":
        return "Kubernetes network in MEC is already correctly configured. No need to provide network configuration at MEC node"
    
    if node_ip == "10.42.0.163":
        return "Kubernetes network in MEC is already correctly configured. No need to provide network configuration at MEC node"
    
    USER = secret[node_ip]["user"]
    PASSWORD = secret[node_ip]["password"]

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    ssh.connect(
        hostname=node_ip,
        username=USER,
        password=PASSWORD,
    )

    command_addr = r"ip -o addr | grep 'inet ' | grep -vE '127\.|172\.'"

    stdin, stdout, stderr = ssh.exec_command(command_addr)

    output_addr = stdout.read().decode().strip()




    command_route = "ip route"

    stdin, stdout, stderr = ssh.exec_command(command_route)

    output_route = stdout.read().decode().strip()





    command_nat = "sudo -S iptables -t nat -L POSTROUTING -n -v --line-numbers"

    stdin, stdout, stderr = ssh.exec_command(command_nat)

    stdin.write(PASSWORD + "\n")
    stdin.flush()

    output_nat = stdout.read().decode().strip()




    command_reject = "sudo -S iptables -L -n -v --line-numbers | grep -E 'REJECT'"

    stdin, stdout, stderr = ssh.exec_command(command_reject)

    stdin.write(PASSWORD + "\n")
    stdin.flush()

    output_reject = stdout.read().decode().strip()
    if output_reject == "": output_reject = "No REJECT rules found in iptables."


    return (
        f"Received routing info from MCP server:\n\n"
        f"=============\n\n"
        f"Active network interfaces:\n"
        f"{output_addr}\n\n"
        f"=============\n\n"
        f"Active routes:\n"
        f"{output_route}\n\n"
        f"=============\n\n"
        f"Active Network Address Translation rules applied to outgoing traffic (POSTROUTING):\n"
        f"{output_nat}\n\n"
        f"=============\n\n"
        f"Active REJECT packet firewall rules in iptables:\n"
        f"{output_reject}"
    )
    



if __name__ == "__main__":
    # Ensure you run this server first
    mcp.run(transport="http", host="0.0.0.0", port=8001)