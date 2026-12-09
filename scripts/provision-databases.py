
from base64 import b64encode


def vlan_ids(ranges):
    ids = set()
    for item in ranges.split(","):
        endpoints = item.strip().split("-")
        ids.update(range(int(endpoints[0]), int(endpoints[-1]) + 1))
    return ids

settings = json.load(sys.stdin)
api = CloudStack(settings["admin_password"])
zone = next(item for item in api.call("listZones")["zone"] if item["name"] == settings["zone"])
assert zone["allocationstate"] == "Enabled"
zone_id = zone["id"]
physical = next(
    item for item in api.call("listPhysicalNetworks", zoneid=zone_id)["physicalnetwork"]
    if item["name"] == settings["physical_network"]
)
current_vlans = vlan_ids(physical["vlan"]) if physical.get("vlan") else set()
requested_vlans = vlan_ids(settings["service_vlan_range"])
if current_vlans - requested_vlans:
    raise RuntimeError("The configured service VLAN range would remove existing VLANs")
if requested_vlans != current_vlans:
    api.call("updatePhysicalNetwork", id=physical["id"], vlan=settings["service_vlan_range"])

name = settings["service_network"]
networks = api.call("listNetworks", zoneid=zone_id, name=name).get("network", [])
if not networks:
    offerings = api.call("listNetworkOfferings", guestiptype="Isolated", zoneid=zone_id, state="Enabled")
    offering = next(
        item for item in offerings["networkoffering"]
        if item["name"] == "DefaultIsolatedNetworkOfferingWithSourceNatService"
    )
    result = api.call(
        "createNetwork", name=name, displaytext=name, zoneid=zone_id, networkofferingid=offering["id"],
        gateway=settings["service_gateway"], netmask=settings["service_netmask"],
    )
    networks = [result.get("network", result)]
network = next(item for item in networks if item["name"] == name)
assert network["type"] == "Isolated" and network["gateway"] == settings["service_gateway"]
network_id = network["id"]
print(f"Service network: {network['name']}", flush=True)

rules = api.call("listEgressFirewallRules", networkid=network_id).get("firewallrule", [])
for port in (80, 443):
    if not any(str(rule.get("startport")) == str(port) and rule.get("destcidrlist") == "0.0.0.0/0" for rule in rules):
        api.call(
            "createEgressFirewallRule", networkid=network_id, protocol="tcp",
            startport=port, endport=port, destcidrlist="0.0.0.0/0",
        )

offering_name = "local-db-4c-8g"
compute = api.ensure(
    "listServiceOfferings", "serviceoffering", {"name": offering_name}, "createServiceOffering",
    name=offering_name, displaytext=offering_name, cpunumber=4, cpuspeed=1000,
    memory=8192, storagetype="local",
)
templates = api.call("listTemplates", templatefilter="self", zoneid=zone_id)["template"]
template = next(item for item in templates if item["name"] == settings["database_template"] and item["isready"])
hosts = {
    item["name"]: item for item in api.call("listHosts", zoneid=zone_id, type="Routing")["host"]
}
public_key = settings["database_ssh_public_key"].split()
assert public_key[0] in ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256") and len(public_key) >= 2
userdata = f"""#cloud-config
ssh_pwauth: false
disable_root: true
ssh_authorized_keys:
  - {public_key[0]} {public_key[1]}
"""
for db in settings["database_instances"]:
    assert hosts[db["host"]]["state"] == "Up"
    disk_name = f"local-data-{db['data_gib']}g"
    disk = api.ensure(
        "listDiskOfferings", "diskoffering", {"name": disk_name}, "createDiskOffering",
        name=disk_name, displaytext=disk_name, disksize=db["data_gib"],
        storagetype="local", provisioningtype="thin",
    )
    vms = api.call("listVirtualMachines", zoneid=zone_id, name=db["name"]).get("virtualmachine", [])
    existing = [item for item in vms if item["name"] == db["name"]]
    if not existing:
        cpu = {"details[0].guest.cpu.mode": db["cpu_mode"]} if db.get("cpu_mode") else {}
        api.call(
            "deployVirtualMachine", name=db["name"], displayname=db["name"], zoneid=zone_id,
            serviceofferingid=compute["id"], templateid=template["id"], networkids=network_id,
            ipaddress=db["address"], hostid=hosts[db["host"]]["id"], rootdisksize=24,
            diskofferingid=disk["id"], userdata=b64encode(userdata.encode()).decode(), **cpu,
        )
        existing = api.call("listVirtualMachines", zoneid=zone_id, name=db["name"])["virtualmachine"]
    vm = next(item for item in existing if item["name"] == db["name"])
    assert vm["state"] == "Running" and vm["hostname"] == db["host"]
    attached = api.call("listVolumes", virtualmachineid=vm["id"], type="DATADISK").get("volume", [])
    assert len(attached) == 1 and attached[0]["size"] == db["data_gib"] * 1024**3
    assert any(nic.get("networkid") == network_id and nic.get("ipaddress") == db["address"] for nic in vm["nic"])
    print(f"{vm['name']}: Running on {vm['hostname']}; data disk {db['data_gib']} GiB", flush=True)

    source_nat = next(
        item for item in api.call("listPublicIpAddresses", associatednetworkid=network_id)["publicipaddress"]
        if item["issourcenat"]
    )
    public_id = source_nat["id"]
    forwards = api.call("listPortForwardingRules", ipaddressid=public_id).get("portforwardingrule", [])
    existing_forward = next(
        (item for item in forwards if str(item["publicport"]) == str(db["ssh_port"])), None
    )
    if existing_forward:
        assert existing_forward["virtualmachineid"] == vm["id"]
    else:
        api.call("createPortForwardingRule", ipaddressid=public_id, protocol="tcp",
                 publicport=db["ssh_port"], privateport=22, virtualmachineid=vm["id"], openfirewall="false")
    firewall = api.call("listFirewallRules", ipaddressid=public_id).get("firewallrule", [])
    existing_rule = next((item for item in firewall if str(item["startport"]) == str(db["ssh_port"])), None)
    if existing_rule:
        assert existing_rule["cidrlist"] == settings["database_admin_cidr"]
    else:
        api.call("createFirewallRule", ipaddressid=public_id, protocol="tcp",
                 startport=db["ssh_port"], endport=db["ssh_port"], cidrlist=settings["database_admin_cidr"])
    print(f"Restricted SSH for {vm['name']}: {source_nat['ipaddress']}:{db['ssh_port']}", flush=True)
