from pathlib import Path
from graph.state import AgentState
import paramiko
import json

async def verification_node(state: AgentState) -> dict:
    print ("\n ⏳ 🟢 VERIFICATION NODE 🟢\n")

    grounding = state["grounding"]
    upf_ip = grounding.upf_target_vm.get("ip")

    secret_path = Path("secret.json")
    with open(secret_path, "r") as f:
        secret = json.load(f)

    USER = secret[upf_ip]["user"]
    PASSWORD = secret[upf_ip]["password"]

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    ssh.connect(
        hostname=upf_ip,
        username=USER,
        password=PASSWORD,
    )

    # Get UPF pod information
    command_get_pod_info = "kubectl get pods -A -l app=upf -o jsonpath='{range .items[*]}{.metadata.namespace}{\" \"}{.metadata.name}{\"\\n\"}{end}'"
    print("✨ Getting pod information...")

    stdin, stdout, stderr = ssh.exec_command(command_get_pod_info)

    output = stdout.read().decode().strip()

    namespace = output.split(" ")[0]
    pod_name = output.split(" ")[1]
    print(f"- UPF Pod name: {pod_name}")
    print(f"- UPF Namespace: {namespace}")



    #Get UPF pod status
    command_get_pod_status = (
    f"kubectl get pod {pod_name} -n {namespace} "
    "-o jsonpath='{range .status.containerStatuses[*]}{.name}{\" => \"}{.state}{\"\\n\"}{end}'"
)
    print("✨ Geting pod deployment issue log")
    stdin, stdout, stderr = ssh.exec_command(command_get_pod_status)

    pod_status = stdout.read().decode().splitlines()



    #Get pod log
    pod_error_log = ""
    if 'upf => {"running"' not in pod_status[0]:
        print("- Pod status: Pod failed to run")
        while pod_error_log == "" or pod_error_log.startswith("unable to retrieve container logs"):
            command_get_pod_log = f"kubectl logs {pod_name} -n {namespace} --all-containers=true --previous"

            stdin, stdout, stderr = ssh.exec_command(command_get_pod_log)

            pod_error_log = stdout.read().decode()
    else:
        print("- Pod status: Pod is running")
        command_get_pod_log = f"kubectl logs {pod_name} -n {namespace} --all-containers=true --previous"

        stdin, stdout, stderr = ssh.exec_command(command_get_pod_log)

        pod_error_log = stdout.read().decode()

    filtered_upf_log = []
    upf_log_register_smf = ""
    n6_route_status = ""

    if 'upf => {"running"' in pod_status[0]:
        print("- Now Getting warning/error message from UPF Log")
        #Get upf log
        command_get_upf_log_warning = f"cat logs/{pod_name}.log | grep -E 'level=warning' | grep -v 'Fail to load certificate:'"
        command_get_upf_log_register_smf = f"cat logs/{pod_name}.log | grep -E 'Register Smf'"

        stdin, stdout, stderr = ssh.exec_command(command_get_upf_log_warning)

        upf_log_warning = stdout.read().decode().splitlines()
        filtered_upf_log = filter_upf_log_by_time(upf_log_warning, minutes_threshold=10)

        print("- Now Getting 5GC Gateway, SMF registration information from UPF Log")

        stdin, stdout, stderr = ssh.exec_command(command_get_upf_log_register_smf)

        upf_log_register_smf = stdout.read().decode().strip()




        ##Get status of route to MEC service:
        mec_vm_ip = grounding.mec_target_vm.get("ip")
        mec_service_cidr = grounding.mec_service_cidr
        if mec_service_cidr.startswith("10.96"):
            service_url = "http://10.99.104.40:8080"
        else:
            service_url = f"http://{mec_vm_ip}:30080"

        #Only check the N6 data path when the UPF has no recent warning or has registered to the 5GC SMF
        if not filtered_upf_log or upf_log_register_smf != "":
            ssh.exec_command("bash ueransimtest.sh")  # prepared autorun script that starts the local UERANSIM UE and gNB on the UPF VM

            print("- Now Getting UE registration info")
            command_get_ue_registration_info = "cat ue.log | grep -E '\\[info\\] PDU Session establishment is sucessful|\\[info\\] Connection setup for PDU session'"
            stdin, stdout, stderr = ssh.exec_command(command_get_ue_registration_info)
            ue_registration_info = stdout.read().decode().strip()
            print(ue_registration_info)

            command_check_route_to_service = f"curl --interface uesimtun0 --max-time 2 {service_url}/health"
            print("- Now Getting N6 curl result")

            stdin, stdout, stderr = ssh.exec_command(command_check_route_to_service)

            route_status = stdout.read().decode().strip()

            if "healthy" in route_status:
                n6_route_status = "Success"
            else:
                traceroute_command = f"traceroute -i uesimtun0 {mec_vm_ip}"
                stdin, stdout, stderr = ssh.exec_command(traceroute_command)

                n6_route_status = stdout.read().decode('utf-8')
        else:
            n6_route_status = "None, UPF failed to register to 5GC. Check the registration issue first"


    ssh.close()

    #Check N6 curl only when UPF sucessfully registered to SMF, if curl failed, increase failure count by 1
    n6_failed_count = state["last_verification_result"]["n6_failed_count"]
    if upf_log_register_smf != "" and n6_route_status != "Success":
        print("- UPF registered with SMF, but N6 link is failed")
        n6_failed_count += 1

    print("\n**********************************************")
    print("UPF Deployment VERIFICATION Result:")
    print(f"  UPF Pod Running Status:\n {'\n'.join(pod_status)}\n\n")
    print(f"  UPF Pod Deployment Issue Log:\n {pod_error_log}\n\n")
    print(f"  UPF Registration with 5G SMF status:\n {upf_log_register_smf}\n\n")
    print(f"  UPF Log Warning:\n {'\n'.join(filtered_upf_log)}\n\n")
    print(f"  Curl MEC service result from UPF:\n {n6_route_status}\n\n")
    print(f"  Failed N6 configuration attempt count:\n {n6_failed_count}\n\n")
    print("**********************************************\n")

    return {
        "last_verification_result":{
            "pod_running_status": pod_status,
            "pod_error_log": pod_error_log,
            "upf_log_warning": filtered_upf_log,
            "upf_log_register_smf": upf_log_register_smf,
            "n6_route_status": n6_route_status,
            "n6_failed_count": n6_failed_count
        }
    }


from datetime import datetime, timezone, timedelta
import re

def filter_upf_log_by_time(upf_log: list[str], minutes_threshold: int = 10) -> list[str]:
    # 1. Get the current time as a real datetime object (UTC)
    now = datetime.now(timezone.utc)

    # 2. Define the threshold (76 minutes ago)
    threshold_time = now - timedelta(minutes=10)

    # This list will hold only the lines that are newer than 76 minutes ago
    filtered_upf_log = []

    # Regex pattern to match time="YYYY-MM-DDTHH:MM:SSZ"
    time_pattern = r'time="([^"]+)"'

    for line in upf_log:
        # Search for the time string in the current line
        match = re.search(time_pattern, line)
        
        if match:
            # Extract the string (e.g., "2026-06-09T06:16:49Z")
            log_time_str = match.group(1)
            
            try:
                # Convert string to a timezone-aware datetime object
                # Note: 'Z' is replaced with +00:00 natively by %z in newer Python versions, 
                # or we can handle it via fromisoformat if it ends with Z.
                log_time = datetime.fromisoformat(log_time_str.replace('Z', '+00:00'))
                
                # If the log time is GREATER (newer) than the threshold, we KEEP it
                if log_time >= threshold_time:
                    filtered_upf_log.append(line)

            except ValueError:
                # If a line has a weirdly formatted time string, skip or handle it here
                continue
        else:
            # Decide what to do with lines that don't have a time="..." stamp at all.
            # Keeping them here as a safety measure, remove if you want them dropped.
            filtered_upf_log.append(line)

    return filtered_upf_log
