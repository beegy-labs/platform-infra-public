
from base64 import b64encode

settings = json.load(sys.stdin)
api = CloudStack(settings["admin_password"])
zone = next(item for item in api.call("listZones")["zone"] if item["name"] == settings["zone"])
zone_id = zone["id"]
assert zone["allocationstate"] == "Enabled"

name = "ubuntu-24.04-20261017"
templates = api.call("listTemplates", templatefilter="self", zoneid=zone_id).get("template", [])
template = next((item for item in templates if item["name"] == name), None)
if not template:
    os_type = next(
        item for item in api.call("listOsTypes", keyword="Ubuntu 24.04")["ostype"]
        if "Ubuntu 24.04" in item["description"]
    )
    api.call(
        "registerTemplate", zoneid=zone_id, name=name, displaytext=name, format="QCOW2",
        hypervisor="KVM", arch="x86_64", ostypeid=os_type["id"], ispublic="false",
        url="https://cloud-images.ubuntu.com/releases/noble/release-20261017/ubuntu-24.04-server-cloudimg-amd64.img",
        checksum="{SHA-256}04e8f2461a16a44e78a370284471f29616cdd9baf1893df25807b71f985b6c94",
    )
    print("Registered the signed Ubuntu image with secondary storage", flush=True)

offering_name = "local-smoke-1c-1g"
offering = api.ensure(
    "listServiceOfferings", "serviceoffering", {"name": offering_name}, "createServiceOffering",
    name=offering_name, displaytext=offering_name, cpunumber=1, cpuspeed=1000, memory=1024,
    storagetype="local",
)
network_name = "kr-home-smoke"
networks = api.call("listNetworks", zoneid=zone_id, name=network_name).get("network", [])
if not networks:
    candidates = api.call("listNetworkOfferings", guestiptype="Isolated", state="Enabled", zoneid=zone_id)
    network_offering = next(
        item for item in candidates["networkoffering"]
        if item["name"] == "DefaultIsolatedNetworkOfferingWithSourceNatService"
    )
    result = api.call(
        "createNetwork", name=network_name, displaytext=network_name, zoneid=zone_id,
        networkofferingid=network_offering["id"],
    )
    network = result.get("network", result)
else:
    network = networks[0]
assert network["type"] == "Isolated"
print("Isolated test network and host-local offering are ready", flush=True)

if "smoke_userdata" in settings:
    collector = urllib.parse.urlsplit(settings["secondary_url"]).hostname
    rules = api.call("listEgressFirewallRules", networkid=network["id"]).get("firewallrule", [])
    for port, destination in ((443, "0.0.0.0/0"), (18199, f"{collector}/32")):
        if not any(str(rule.get("startport")) == str(port) and rule.get("destcidrlist") == destination for rule in rules):
            api.call(
                "createEgressFirewallRule", networkid=network["id"], protocol="tcp",
                startport=port, endport=port, destcidrlist=destination,
            )
    deadline = time.monotonic() + 200
    while True:
        templates = api.call("listTemplates", templatefilter="self", zoneid=zone_id).get("template", [])
        template = next(item for item in templates if item["name"] == name)
        if template.get("isready"):
            break
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Template is not ready: {template.get('status', 'unknown')}")
        time.sleep(6)
    instance_name = "cloudstack-smoke"
    instances = api.call("listVirtualMachines", zoneid=zone_id, name=instance_name).get("virtualmachine", [])
    if not instances:
        host = next(item for item in api.call("listHosts", zoneid=zone_id)["host"] if item["name"] == settings["smoke_host"])
        api.call(
            "deployVirtualMachine", name=instance_name, displayname=instance_name, zoneid=zone_id,
            serviceofferingid=offering["id"], templateid=template["id"], networkids=network["id"],
            hostid=host["id"], userdata=b64encode(settings["smoke_userdata"].encode()).decode(),
        )
        instances = api.call("listVirtualMachines", zoneid=zone_id, name=instance_name)["virtualmachine"]
    instance = instances[0]
    print(f"Smoke VM: {instance['state']} on {instance.get('hostname')}", flush=True)
