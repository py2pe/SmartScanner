"""Reset only the failed configured RTL, through existing USB device permissions."""
import argparse
import fcntl
import os
from pathlib import Path
import stat
import subprocess
import sys
import time

USBDEVFS_RESET=0x5514  # Linux x86_64: _IO('U',20)
RTL_IDS={('0bda','2832'),('0bda','2838')}

def locate(serial, root=Path('/sys/bus/usb/devices')):
    matches=[]
    for dev in root.iterdir():
        try:
            if ((dev/'idVendor').read_text().strip().lower(),(dev/'idProduct').read_text().strip().lower()) not in RTL_IDS:continue
            if (dev/'serial').read_text().strip()!=str(serial):continue
            bus=int((dev/'busnum').read_text());addr=int((dev/'devnum').read_text())
            major,minor=map(int,(dev/'dev').read_text().strip().split(':'))
            if not (1<=bus<=999 and 1<=addr<=127 and major==189):continue
            matches.append((dev,Path(f'/dev/bus/usb/{bus:03d}/{addr:03d}'),major,minor))
        except (OSError,ValueError):continue
    if len(matches)!=1:raise RuntimeError(f'USB serial {serial}: encontrados {len(matches)} dispositivos; reset cancelado')
    return matches[0]

def reset_serial(serial):
    dev,node,major,minor=locate(serial)
    fd=os.open(node,os.O_WRONLY|os.O_CLOEXEC|os.O_NOFOLLOW)
    try:
        # Revalidate after opening: USB addresses can change during enumeration.
        st=os.fstat(fd)
        if not stat.S_ISCHR(st.st_mode) or (os.major(st.st_rdev),os.minor(st.st_rdev))!=(major,minor):
            raise RuntimeError('Dispositivo USB mudou antes do reset')
        if locate(serial)!=(dev,node,major,minor):
            raise RuntimeError('Identidade USB mudou antes do reset')
        fcntl.ioctl(fd,USBDEVFS_RESET,0)
    finally:os.close(fd)
    return str(node)

def run_reset(serial):
    result=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--reset',str(serial)],
                          capture_output=True,text=True,timeout=10)
    if result.returncode:raise RuntimeError(result.stderr.strip() or 'Falha no reset USB')
    return result.stdout.strip()

class Watchdog:
    def __init__(self,threshold=3,cooldown=60):
        self.threshold=threshold;self.cooldown=cooldown
        self.failures=0;self.last_attempt=None;self.attempts=0;self.resets=0;self.recent=[]
    def healthy(self):
        self.failures=0
    def fault(self,now=None):
        now=time.monotonic() if now is None else now
        self.failures+=1
        self.recent=[t for t in self.recent if now-t<=120]+[now]
        if self.failures<self.threshold and len(self.recent)<self.threshold:return False
        if self.last_attempt is not None and now-self.last_attempt<self.cooldown:return False
        self.last_attempt=now;self.attempts+=1
        return True
    def success(self):
        self.resets+=1;self.failures=0;self.recent=[]

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--reset',required=True);a=p.parse_args()
    try:print(reset_serial(a.reset))
    except Exception as e:
        print(str(e),file=sys.stderr);sys.exit(1)
