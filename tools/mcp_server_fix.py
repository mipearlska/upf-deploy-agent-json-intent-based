from fastmcp import FastMCP
from pathlib import Path
import json
import paramiko

mcp = FastMCP("fix_deployment_mcp")

@mcp.tool()
async def verify_smf_availability() -> str:
    """
    When to use: You only call this tool if the UPF sucessfully registered with the 5G Gateway Registration Function but failed to reach the 5G SMF
    What this tool do: Verify SMF running status and fix any problem related to SMF 

    Args:
        None

    Returns:
        SMF deployment verification result
    """

    core_ip = "192.168.122.103"

    secret_path = Path("../secret.json")
    with open(secret_path, "r") as f:
        secret = json.load(f)

    USER = secret[core_ip]["user"]
    PASSWORD = secret[core_ip]["password"]

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    ssh.connect(
        hostname=core_ip,
        username=USER,
        password=PASSWORD,
    )


    stdin, stdout, stderr = ssh.exec_command("[ -f '5gc/test/logs/gateway.log' ] && echo 'File exists' || echo 'File does not exist'")
    check_gw = stdout.read().decode().strip()

    if check_gw == 'File does not exist':
        return "5G Gateway Registration Function is not running. Please deploy the 5G Gateway Registration Function first."
    else:
        ssh.exec_command("rm 5gc/test/logs/smf.log")

        commands_gtp5g = (
            "cd 5gc && "
            "nohup ./bin/smf -c config/smf.json -l test/logs/smf.log -v debug > /dev/null 2>&1 &"
        )

        ssh.exec_command(commands_gtp5g)

        import time
        time.sleep(1)

        stdin, stdout, stderr = ssh.exec_command(
            "cd 5gc && cat test/logs/smf.log"
        )

        result = stdout.read().decode().strip()
        if result != "":
            print("SMF deployed sucessfully")

        ssh.close()

        return "SMF is now up and running"


@mcp.tool()
async def enable_gtp5g(node_ip: str) -> str:
    """
    When to use: You only call this tool if gtp5g related problem is indicated in log
    What this tool do: Install and enable GTP5G kernel module on the given IP machine

    Args:
        node_ip: The IP of the requested node

    Returns:
        GTP5G kernel module installation and enabling result
    """
    print(f"Enabling GTP5G kernel module on '{node_ip}'...")

    secret_path = Path("../secret.json")
    with open(secret_path, "r") as f:
        secret = json.load(f)

    if node_ip not in secret:
        raise ValueError(f"Node IP '{node_ip}' not found in node management file.")
    
    USER = secret[node_ip]["user"]
    PASSWORD = secret[node_ip]["password"]

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    ssh.connect(
        hostname=node_ip,
        username=USER,
        password=PASSWORD,
    )

    commands_gtp5g = (
        "cd gtp5g && "
        "(sudo -S modprobe -r gtp5g || true) && "
        "(sudo -S make uninstall || true) && "
        "sudo -S make clean && "
        "sudo -S make && "
        "sudo -S make install && "
        "sudo -S modprobe gtp5g"
    )

    stdin, stdout, stderr = ssh.exec_command(commands_gtp5g,get_pty=True)

    stdin.write(PASSWORD + "\n")
    stdin.flush()

    print("--- Loading GTP5G module  ---")
    for line in iter(stdout.readline, ""):
        print(line, end="")

    command_lsmod_check= "lsmod | grep gtp5g"

    stdin, stdout, stderr = ssh.exec_command(command_lsmod_check)
    output_lsmod = stdout.read().decode().strip()

    if output_lsmod == "":
        tool_answer = "GTP5G kernel module is not loaded. Please check the installation result and logs for more details."
    else:
        tool_answer = "GTP5G kernel module is successfully installed and loaded."

    return (
        f"{tool_answer}"
    )

if __name__ == "__main__":
    # Ensure you run this server first
    mcp.run(transport="http", host="0.0.0.0", port=8002)