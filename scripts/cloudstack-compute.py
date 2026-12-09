#!/usr/bin/env python3
"""Prepare a disabled CloudStack zone or enroll a single KVM host.

Run on the management VM and pass the private deployment values as JSON on
standard input. The CloudStack API session stays on the management VM loopback.
"""
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


class CloudStack:
    def __init__(self, password):
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.session = None
        self.session = self.call("login", username="admin", password=password)["sessionkey"]

    def call(self, command, **parameters):
        body = {"command": command, "response": "json", **parameters}
        if self.session:
            body["sessionkey"] = self.session
        data = urllib.parse.urlencode(body).encode()
        try:
            with self.opener.open("http://127.0.0.1:8080/client/api", data, timeout=100) as response:
                envelope = json.load(response)
        except urllib.error.HTTPError as error:
            try:
                detail = next(iter(json.load(error).values()))
            except (ValueError, StopIteration):
                raise RuntimeError(f"{command}: HTTP {error.code}") from None
            raise RuntimeError(f"{command}: {detail.get('errortext', error.code)}") from None
        result = next(iter(envelope.values()))
        if "errorcode" in result:
            raise RuntimeError(f"{command}: {result.get('errortext', result['errorcode'])}")
        if "jobid" not in result or command == "queryAsyncJobResult":
            return result
        for _ in range(60):
            job = self.call("queryAsyncJobResult", jobid=result["jobid"])
            if job["jobstatus"] == 1:
                return job["jobresult"]
            if job["jobstatus"] == 2:
                raise RuntimeError(f"{command}: {job['jobresult'].get('errortext', 'job failed')}")
            time.sleep(2)
        raise RuntimeError(f"{command}: async job did not finish")

    def ensure(self, list_command, resource, select, create_command, **create_values):
        def existing():
            return [
                item for item in self.call(list_command).get(resource, [])
                if all(item.get(key) == value for key, value in select.items())
            ]
        matches = existing()
        if not matches:
            try:
                self.call(create_command, **create_values)
            except RuntimeError as error:
                # On 4.22.1.1, key-only addHost can start the agent and create
                # the host before failing to store an omitted password.
                if create_command != "addHost" or "Unable to persist the host_details key: password" not in str(error):
                    raise
                print("Key-only enrollment returned a password persistence error. Checking CloudStack host state.", flush=True)
            matches = existing()
        if len(matches) != 1:
            raise RuntimeError(f"Expected one {resource} matching {select}, found {len(matches)}")
        return matches[0]


def main():
    settings = json.load(sys.stdin)
    api = CloudStack(settings["admin_password"])
    zone_name = settings["zone"]
    zone = api.ensure(
        "listZones", "zone", {"name": zone_name}, "createZone",
        name=zone_name, networktype="Advanced", allocationstate="Disabled",
        dns1=settings["dns"], internaldns1=settings["dns"], localstorageenabled="true",
        guestcidraddress=settings["guest_cidr"],
    )
    zone_id = zone["id"]
    network_name = settings["physical_network"]
    networks = api.call("listPhysicalNetworks", zoneid=zone_id).get("physicalnetwork", [])
    network = next((item for item in networks if item["name"] == network_name), None)
    if not network:
        result = api.call(
            "createPhysicalNetwork", name=network_name, zoneid=zone_id,
            isolationmethods="VLAN", vlan=settings["guest_vlan"]
        )
        network = result.get("physicalnetwork", result)
    network_id = network["id"]
    traffic = api.call("listTrafficTypes", physicalnetworkid=network_id).get("traffictype", [])
    by_type = {item["traffictype"]: item for item in traffic}
    for traffic_type in ("Management", "Public", "Guest", "Storage"):
        current = by_type.get(traffic_type)
        if current and current.get("kvmnetworklabel") != settings["bridge"]:
            api.call("updateTrafficType", id=current["id"], kvmnetworklabel=settings["bridge"])
        if not current:
            api.call("addTrafficType", physicalnetworkid=network_id, traffictype=traffic_type,
                     kvmnetworklabel=settings["bridge"])
    if network["state"] != "Enabled":
        api.call("updatePhysicalNetwork", id=network_id, state="Enabled")

    pod_name = settings["pod"]
    pod = api.ensure(
        "listPods", "pod", {"name": pod_name, "zoneid": zone_id}, "createPod",
        name=pod_name, zoneid=zone_id, gateway=settings["gateway"], netmask=settings["netmask"],
        startip=settings["system_start"], endip=settings["system_end"],
    )
    existing_ranges = api.call("listVlanIpRanges", zoneid=zone_id).get("vlaniprange", [])
    if not any(item["startip"] == settings["public_start"] for item in existing_ranges):
        api.call(
            "createVlanIpRange", zoneid=zone_id, physicalnetworkid=network_id, vlan="untagged",
            gateway=settings["gateway"], netmask=settings["netmask"], forvirtualnetwork="true",
            startip=settings["public_start"], endip=settings["public_end"],
        )
    cluster_name = settings["cluster"]
    cluster = api.ensure(
        "listClusters", "cluster", {"name": cluster_name, "zoneid": zone_id}, "addCluster",
        clustername=cluster_name, hypervisor="KVM", clustertype="CloudManaged",
        zoneid=zone_id, podid=pod["id"],
    )
    print(f"{zone_name}: {zone['allocationstate']}; KVM cluster: {cluster_name}", flush=True)
    if "secondary_url" in settings:
        store = api.ensure(
            "listImageStores", "imagestore", {"url": settings["secondary_url"], "zoneid": zone_id},
            "addImageStore", provider="NFS", name=f"{zone_name}-secondary",
            zoneid=zone_id, url=settings["secondary_url"],
        )
        print(f"Secondary store: {store['name']}", flush=True)
    if "host" in settings:
        address = settings["host"]
        host = api.ensure(
            "listHosts", "host", {"ipaddress": address, "clusterid": cluster["id"]}, "addHost",
            zoneid=zone_id, podid=pod["id"], clusterid=cluster["id"],
            url=f"http://{address}", username=settings["host_user"], hypervisor="KVM",
        )
        print(f"Host {host['name']}: {host['state']}", flush=True)
        if host["state"] != "Up":
            raise RuntimeError("The host has not connected to management")


if __name__ == "__main__":
    main()
