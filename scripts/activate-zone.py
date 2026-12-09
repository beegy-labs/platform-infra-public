
settings = json.load(sys.stdin)
api = CloudStack(settings["admin_password"])
zone = next(item for item in api.call("listZones")["zone"] if item["name"] == settings["zone"])
zone_id = zone["id"]
hosts = api.call("listHosts", zoneid=zone_id).get("host", [])
assert len(hosts) == 2 and all(host["state"] == "Up" for host in hosts)
pools = api.call("listStoragePools", zoneid=zone_id).get("storagepool", [])
assert len(pools) == 2 and all(pool["state"] == "Up" and pool["scope"] == "HOST" for pool in pools)
assert api.call("listImageStores", zoneid=zone_id).get("imagestore")
config_name = "system.vm.use.local.storage"
config = api.call("listConfigurations", name=config_name)["configuration"][0]
if config["value"] != "true":
    api.call("updateConfiguration", name=config_name, value="true")
network = next(
    item for item in api.call("listPhysicalNetworks", zoneid=zone_id)["physicalnetwork"]
    if item["name"] == settings["physical_network"]
)
providers = api.call("listNetworkServiceProviders", physicalnetworkid=network["id"])
provider = next(item for item in providers["networkserviceprovider"] if item["name"] == "VirtualRouter")
if provider["state"] != "Enabled":
    element = api.call("listVirtualRouterElements", nspid=provider["id"])["virtualrouterelement"][0]
    if not element["enabled"]:
        api.call("configureVirtualRouterElement", id=element["id"], enabled="true")
    api.call("updateNetworkServiceProvider", id=provider["id"], state="Enabled")
if zone["allocationstate"] != "Enabled":
    api.call("updateZone", id=zone_id, allocationstate="Enabled")
print("Zone allocation enabled with isolated guest routing and host-local system VM storage.")
