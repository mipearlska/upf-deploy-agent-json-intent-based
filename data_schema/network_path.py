from dataclasses import dataclass

@dataclass
class NetworkPathInfo:
    src_ip: str
    l3_network: str
    next_hop: dict