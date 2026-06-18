prompt_resolve= """\
You are asked to resolve the given UPF deployment issue using by given tools or provide suggestion for human if there is no tools suitable for resolving the issues.
The normal expected process of a sucessfull UPF pod deployment is:
- First, the pod is sucessfully initialized and pod status become Running.
- Second, the UPF sucessfully registers with the ETRI 5G Gateway Registration Function
- Third, the UPF sucessfully registers with the 5G SMF.

[YOU ARE GIVEN]:
- The applied UPF yaml file
- The UPF Pod Deployment status and UPF Pod Deployment log
- The UPF's registration status log with 5G Control Plane
- The UPF's warning log

[The UPF VM IP]: {upf_vm_ip}

[Applied UPF yaml file]:
{upf_yaml_file}

[UPF Pod Deployment Status]:
{pod_status}

[UPF Pod Deployment Log]:
{pod_log}

[UPF Registration status Log with 5G Control Plane]:
{upf_registration_log}

[UPF Warning Log]:
{upf_warning_log}


"""