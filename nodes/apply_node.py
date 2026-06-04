from graph.state import AgentState

from pathlib import Path
TEMPLATES_DIR = Path("jinja_templates")
MANIFEST_DIR  = TEMPLATES_DIR / "manifest"
SNIPPET_DIR   = TEMPLATES_DIR / "snippet"

from jinja2 import Environment, FileSystemLoader, StrictUndefined
import paramiko
import json

async def apply_node(state: AgentState) -> dict:
    grounding = state["grounding"]

    if grounding.is_anchor == "yes":
        grounding.is_anchor = True
    else:
        grounding.is_anchor = False
        
    grounding.deployment_name = "upf-test"
        
    manifest_env = Environment(
        loader=FileSystemLoader(str(MANIFEST_DIR)),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )

    snippet_env = Environment(
        loader=FileSystemLoader(str(SNIPPET_DIR)),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )

    route_jinja = state["plan"]["upf_route_block"]+".sh.j2"
    nat_jinja = state["plan"]["upf_nat_block"]+".sh.j2"

    print(f"Rendering UPF yaml file with jinja templates: {route_jinja}, {nat_jinja}")

    route_block = snippet_env.get_template(route_jinja).render(grounding=state["grounding"])
    nat_block = snippet_env.get_template(nat_jinja).render(grounding=state["grounding"])
    preStop_cleanup_block = snippet_env.get_template("preStop_cleanup_standard.sh.j2").render(grounding=state["grounding"])

    manifest_yaml = manifest_env.get_template("upf_single.yaml.j2").render(
        grounding=state["grounding"],
        route_block=route_block,
        nat_block=nat_block,
        preStop_cleanup_block=preStop_cleanup_block,
    )
    print("Rendered UPF manifest yaml COMPLETED")
    print("Saving UPF manifest yaml file to output directory...")

    OUTPUT_DIR = Path("output")
    output_path = OUTPUT_DIR / f"upf-{state['grounding'].slice_definition['sd']}-{state['grounding'].upf_target_vm['ip']}.yaml"
    output_path.write_text(manifest_yaml)

    print(f"UPF manifest yaml file generated at: {output_path}")


    upf_ip = state["grounding"].upf_target_vm["ip"]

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

    sftp = ssh.open_sftp()
    remote_path = f"/home/upf1/upf-{state['grounding'].slice_definition['sd']}-{state['grounding'].upf_target_vm['ip']}.yaml"

    print(f"Copy UPF yaml file from:\n")
    print(f"From: {output_path}\n")
    print(f"To: {remote_path}\n")

    sftp.put(str(output_path), remote_path)
    sftp.close()

    print("Applying UPF manifest at UPF VM using kubectl...\n")
    command_route = "kubectl apply -f "+remote_path

    stdin, stdout, stderr = ssh.exec_command(command_route)

    output = stdout.read().decode().strip()

    print("Kubectl apply output:\n")
    print(output)

    return {}