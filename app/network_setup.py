"""Select an assigned RFC1918 address; never default to every interface."""
import argparse
import ipaddress
import json
import subprocess

PRIVATE = tuple(ipaddress.IPv4Network(s) for s in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))

def eligible(address):
    try:
        ip=ipaddress.IPv4Address(address)
        return any(ip in network for network in PRIVATE)
    except (ValueError,TypeError):
        return False

def choose_address(interfaces, default_routes, requested=None):
    by_interface={}
    for iface in interfaces:
        for entry in iface.get('addr_info',[]):
            addr=entry.get('local')
            if entry.get('family')=='inet' and eligible(addr):
                by_interface.setdefault(iface['ifname'],[]).append(addr)
    addresses=set(a for vals in by_interface.values() for a in vals)
    if requested:
        if requested=='127.0.0.1':return requested
        if requested not in addresses:raise ValueError('IP informado não é IPv4 privado atribuído ao servidor')
        return requested
    # Prefer the primary default route; only choose a unique private address.
    default_routes=sorted(default_routes,key=lambda x:x.get('metric',0))
    if default_routes:
        best_metric=default_routes[0].get('metric',0)
        best=[r for r in default_routes if r.get('metric',0)==best_metric]
        candidates=set()
        for route in best:
            vals=by_interface.get(route.get('dev'),[])
            preferred=route.get('prefsrc')
            if preferred in vals:candidates.add(preferred)
            else:candidates.update(vals)
        if len(candidates)==1:return next(iter(candidates))
        if len(candidates)>1:return None
    return next(iter(addresses)) if len(addresses)==1 else None

def detect_address(requested=None):
    if requested=='127.0.0.1':return requested
    def query(*args):
        return json.loads(subprocess.check_output(['ip','-j','-4',*args],text=True))
    return choose_address(query('address','show','up'),query('route','show','default'),requested)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--bind')
    args=p.parse_args()
    try:
        address=detect_address(args.bind)
        if not address:
            print('127.0.0.1')
            import sys
            print('Nenhum IPv4 LAN privado inequívoco. Use --bind IP_PRIVADO para selecionar.',file=sys.stderr)
        else:print(address)
    except (ValueError,OSError,subprocess.CalledProcessError) as e:p.error(str(e))
