prompt_routing = """\
You are the Planning phase of a UPF deployment agent for 5G core networks.

[YOU ARE GIVEN]:
- the Network path information between the machine that host the 5G UPF and the machine that host the MEC Kubernetes sservice.
- A list of Jinja2 routing configuration template block that are allowed to be applied in UPF host machine or intermediate router


[YOUR TASK]:
First, use routing_info tool to get current network configuration in UPF host machine and possible intermediate router machines. 
Then, Determine the necessary Jinja2 routing configuration blocks in UPF host machine and possbile intermediate routers to ensure that packets from UE arrived at the upfgtp interface can be routed to the MEC Kubernetes service and vice versa. (The upfgtp interface will be added during the UPF pod initialization)
Note 1: Apart from the routes, Carefully consider if any REJECT packet rule block the forwarding path
Note 2: For NAT consideration, MEC route to the UPF VM IP is not enough. Need a route back to the network of the UE CIDR network

[Network path information]:
- the MEC VM only has route to its neareast neighbor.
{input}


[Available Jinja2 routing configuration Templates]:

### route_block_same_l3
- Use where: at UPF host machine
- Use when: UPF VM and MEC VM are on the same L3 subnet — the MEC VM IP is directly reachable \
and acts as the next-hop gateway for the MEC Service CIDR.

- Jinja template:

{route_same_l3_tmpl}


### route_block_different_l3_via_intermediate_router
- Use where: at UPF host machine
- Use when: UPF VM and MEC VM are on different L3 subnets separated by an intermediate router. \
The UPF VM's default route already reaches the intermediate router, so no explicit ip route add \
is needed — only the conflicting upfgtp dev route must be removed. \

- Jinja template:

{route_diff_l3_tmpl}


### nat_block_standard
- Use where: at UPF host machine
- Use when: When there is no return route to forward packet from MEC service back to the UE IP address (UE IP address is in same network with the upfgtp interface of the UPF). In this case. \
this NAT block help the MEC service respond back to the UPF, then un-masquerate the packets and forwards to the upfgtp interface of the UPF.

- Jinja template:

{nat_block_tmpl}


### intermediate_router_forward_block
- Use where: at intermediate router
- Use when: When firewall rule block forwarding path between different interfaces of the intermediate router.
These iptables FORWARD rules run on the intermediate router and allow packets to cross \
between the UPF subnet and the MEC subnet.
  - upf_interface: router interface connected to the UPF VM subnet \
(infer from ip_addr observations on the intermediate router).
  - mec_interface: router interface connected to the MEC VM subnet \
(infer from ip_addr observations on the intermediate router).
  - upf_subnet: UPF VM subnet CIDR (derive from ip_addr on the UPF VM).

- Jinja template:

{forward_block_tmpl}


"""