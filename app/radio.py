"""Bounded, process-isolated asynchronous RTL capture. No EEPROM writes."""
import ctypes as C
import ctypes.util
import json
import os
import select
import struct
import subprocess
import sys
import threading
import time

HEADER = struct.Struct('!BI')
CALLBACK = C.CFUNCTYPE(None, C.POINTER(C.c_uint8), C.c_uint32, C.c_void_p)
READ_TIMEOUT = 6.0

def iq_from_bytes(raw):
    import numpy as np
    a = np.frombuffer(raw, dtype=np.uint8)
    z = (a.astype(np.float32)-127.5)/128
    return z[::2]+1j*z[1::2], float(np.mean((a<=1)|(a>=254)))

class NativeRTL:
    """Lives only in the isolated reader process. One callback thread per dongle."""
    def __init__(self, serial, rate, ppm, gain, mode="manual"):
        lib = ctypes.util.find_library('rtlsdr')
        if not lib:
            raise RuntimeError('librtlsdr não encontrada')
        self.lib = C.CDLL(lib)
        self.ptr = C.c_void_p()
        self.cv = threading.Condition()
        self.thread = None
        self.pending = None
        self.continuous = None
        self.overflow = False
        self.remaining = 0
        self.finished = False
        self.result = None
        self.callback = CALLBACK(self._samples)
        specs = {
            'rtlsdr_get_index_by_serial':([C.c_char_p],C.c_int),
            'rtlsdr_open':([C.POINTER(C.c_void_p),C.c_uint32],C.c_int),
            'rtlsdr_close':([C.c_void_p],C.c_int),
            'rtlsdr_set_sample_rate':([C.c_void_p,C.c_uint32],C.c_int),
            'rtlsdr_set_center_freq':([C.c_void_p,C.c_uint32],C.c_int),
            'rtlsdr_set_freq_correction':([C.c_void_p,C.c_int],C.c_int),
            'rtlsdr_set_agc_mode':([C.c_void_p,C.c_int],C.c_int),
            'rtlsdr_set_tuner_gain_mode':([C.c_void_p,C.c_int],C.c_int),
            'rtlsdr_set_tuner_gain':([C.c_void_p,C.c_int],C.c_int),
            'rtlsdr_get_tuner_type':([C.c_void_p],C.c_int),
            'rtlsdr_get_tuner_gains':([C.c_void_p,C.POINTER(C.c_int)],C.c_int),
            'rtlsdr_reset_buffer':([C.c_void_p],C.c_int),
            'rtlsdr_read_async':([C.c_void_p,CALLBACK,C.c_void_p,C.c_uint32,C.c_uint32],C.c_int),
            'rtlsdr_cancel_async':([C.c_void_p],C.c_int),
        }
        for name,(args,ret) in specs.items():
            fn=getattr(self.lib,name);fn.argtypes=args;fn.restype=ret
        idx=self.lib.rtlsdr_get_index_by_serial(serial.encode())
        if idx<0:raise RuntimeError('Serial não encontrado: '+serial)
        self._check(self.lib.rtlsdr_open(C.byref(self.ptr),idx),'open')
        try:
            self._call('set_sample_rate',rate)
            self._call('set_freq_correction',ppm,accepted=(-2,))
            if mode not in ('manual','native','smart'):raise ValueError('Modo de ganho inválido')
            self.mode=mode
            # Only tuner AGC. Keep the independent RTL2832 digital AGC disabled.
            self._call('set_agc_mode',0)
            self._call('set_tuner_gain_mode',0 if mode=='native' else 1)
            n=self.lib.rtlsdr_get_tuner_gains(self.ptr,None)
            if n<=0:raise RuntimeError('Nenhum ganho disponível')
            g=(C.c_int*n)();self._check(self.lib.rtlsdr_get_tuner_gains(self.ptr,g),'get_tuner_gains')
            self.gains=sorted(set(g));self.current_gain=None
            self.tuner={0:'desconhecido',1:'E4000',2:'FC0012',3:'FC0013',4:'FC2580',5:'R820T',6:'R828D'}.get(self.lib.rtlsdr_get_tuner_type(self.ptr),'desconhecido')
            if mode!='native':self.set_gain(gain)
        except BaseException:
            self.close();raise
    @staticmethod
    def _check(code,label,accepted=()):
        if code<0 and code not in accepted:raise RuntimeError(f'{label}: {code}')
    def _call(self,name,*args,accepted=()):
        self._check(getattr(self.lib,'rtlsdr_'+name)(self.ptr,*args),name,accepted)
    def _samples(self,buf,length,_):
        with self.cv:
            if getattr(self,'continuous',None) is not None:
                if len(self.continuous)+int(length)>4_800_000:
                    self.overflow=True
                elif not self.overflow:
                    self.continuous.extend(C.string_at(buf,length))
                self.cv.notify_all()
            elif self.pending is not None and self.remaining>0:
                take=min(int(length),self.remaining)
                self.pending.extend(C.string_at(buf,take))
                self.remaining-=take
                if self.remaining==0:self.cv.notify_all()
    def _stream(self):
        try:
            self.result=self.lib.rtlsdr_read_async(self.ptr,self.callback,None,8,32768)
        finally:
            with self.cv:self.finished=True;self.cv.notify_all()
    def _stop_stream(self):
        if self.thread is None:return
        # Never close native USB handle while callback thread is executing.
        if self.thread.is_alive():
            self.lib.rtlsdr_cancel_async(self.ptr)
            self.thread.join(2)
        if self.thread.is_alive():raise RuntimeError('cancelamento assíncrono não respondeu')
        self.thread=None
    def gain_info(self):
        return {'steps':[v/10 for v in self.gains],'current':self.current_gain,'mode':self.mode,'tuner':getattr(self,'tuner',None)}
    def set_gain(self,gain):
        if self.mode=='native':raise ValueError('Ganho manual indisponível em AGC nativo')
        target=min(self.gains,key=lambda x:abs(x-gain*10))
        if self.current_gain==target/10:return self.current_gain
        self._stop_stream()
        with self.cv:self.continuous=None;self.overflow=False
        self._call('set_tuner_gain',target)
        self._call('reset_buffer')
        self.current_gain=target/10
        return self.current_gain
    def tune(self,hz):
        self._stop_stream()
        with self.cv:self.continuous=None;self.overflow=False
        self._call('set_center_freq',int(hz))
        self._call('reset_buffer')
    def start_continuous(self):
        with self.cv:
            self.continuous=bytearray()
            self.overflow=False
            if self.thread is None:
                self.finished=False;self.result=None
                self.thread=threading.Thread(target=self._stream,daemon=True)
                self.thread.start()
    def read_continuous(self,n):
        deadline=time.monotonic()+4
        with self.cv:
            if self.continuous is None:raise RuntimeError('stream contínuo inativo')
            while len(self.continuous)<2*n and not self.overflow:
                if self.finished:raise RuntimeError(f'leitura assíncrona terminou: {self.result}')
                left=deadline-time.monotonic()
                if left<=0:raise TimeoutError('RTL sem amostras IQ por 4 segundos')
                self.cv.wait(left)
            if self.overflow:raise RuntimeError('IQ_OVERLOAD: fila contínua excedeu 1 segundo')
            out=bytes(self.continuous[:2*n]);del self.continuous[:2*n]
            return out
    def read(self,n):
        deadline=time.monotonic()+4
        with self.cv:
            self.pending=bytearray()
            self.remaining=2*n
            if self.thread is None:
                self.finished=False;self.result=None
                self.thread=threading.Thread(target=self._stream,daemon=True)
                self.thread.start()
            try:
                while self.remaining:
                    if self.finished:raise RuntimeError(f'leitura assíncrona terminou: {self.result}')
                    left=deadline-time.monotonic()
                    if left<=0:raise TimeoutError('RTL sem amostras IQ por 4 segundos')
                    self.cv.wait(left)
                return bytes(self.pending)
            finally:
                self.pending=None;self.remaining=0
    def close(self):
        if self.ptr:
            self._stop_stream()
            self._call('close')
            self.ptr=C.c_void_p()

def _serve():
    # Preserve a dedicated binary output pipe; native library stdout goes to journal.
    out=os.fdopen(os.dup(1),'wb',buffering=0)
    os.dup2(2,1)
    def send(status,payload=b''):
        for data in (HEADER.pack(status,len(payload)),payload):
            view=memoryview(data)
            while view:
                sent=out.write(view)
                if not sent:raise OSError('pipe fechado')
                view=view[sent:]
    native=None
    try:
        params=json.loads(sys.stdin.buffer.readline())
        native=NativeRTL(*params)
        send(0)
        for line in sys.stdin.buffer:
            cmd,args=json.loads(line)
            if cmd=='tune':native.tune(*args);send(0)
            elif cmd=='read':send(0,native.read(*args))
            elif cmd=='gain_info':send(0,json.dumps(native.gain_info()).encode())
            elif cmd=='gain':send(0,json.dumps(native.set_gain(*args)).encode())
            elif cmd=='stream':native.start_continuous();send(0)
            elif cmd=='stream_read':send(0,native.read_continuous(*args))
            elif cmd=='close':native.close();native=None;send(0);return
            else:raise ValueError('comando interno inválido')
    except Exception as e:
        try:send(1,str(e).encode('utf-8')[:4096])
        except OSError:pass
    finally:
        if native is not None:
            try:native.close()
            except Exception:pass

class IQReadError(RuntimeError):
    """Acquisition failure, distinct from DSP or decoder errors."""

class RTL:
    """Public interface stays unchanged; all native operations have hard deadlines."""
    def __init__(self,serial,rate,ppm,gain,mode="manual"):
        self.proc=subprocess.Popen([sys.executable,'-u',os.path.abspath(__file__),'--worker'],
                                   stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
        try:self._exchange([serial,rate,ppm,gain,mode],timeout=12)
        except BaseException:self._terminate();raise
    def _exact(self,n,deadline):
        fd=self.proc.stdout.fileno()
        out=bytearray()
        while len(out)<n:
            left=deadline-time.monotonic()
            if left<=0 or not select.select([fd],[],[],left)[0]:
                raise TimeoutError('timeout USB/IQ: leitor RTL não respondeu')
            data=os.read(fd,min(n-len(out),65536))
            if not data:raise RuntimeError('processo leitor RTL encerrou inesperadamente')
            out.extend(data)
        return bytes(out)
    def _exchange(self,cmd,timeout=READ_TIMEOUT,max_payload=4096):
        deadline=time.monotonic()+timeout
        try:
            self.proc.stdin.write(json.dumps(cmd).encode()+b'\n')
            status,length=HEADER.unpack(self._exact(HEADER.size,deadline))
            if status not in (0,1) or length>max_payload:raise RuntimeError('resposta inválida do leitor RTL')
            payload=self._exact(length,deadline)
            if status:raise RuntimeError(payload.decode('utf-8','replace'))
            return payload
        except BaseException:
            self._terminate();raise
    def gain_info(self):
        return json.loads(self._exchange(['gain_info',[]]))
    def set_gain(self,gain):
        return json.loads(self._exchange(['gain',[float(gain)]]))
    def tune(self,hz):
        self._exchange(['tune',[int(hz)]])
    def read(self,n):
        n=int(n)
        if not 0<n<=4000000:raise ValueError('tamanho IQ inválido')
        try:
            raw=self._exchange(['read',[n]],max_payload=max(4096,2*n))
            if len(raw)!=2*n:self._terminate();raise RuntimeError('IQ incompleto')
        except (OSError,RuntimeError,TimeoutError) as e:
            raise IQReadError(str(e)) from e
        return iq_from_bytes(raw)
    def start_continuous(self):
        self._exchange(['stream',[]])
    def read_continuous(self,n):
        try:
            raw=self._exchange(['stream_read',[int(n)]],max_payload=2*int(n))
            if len(raw)!=2*n:raise RuntimeError('IQ incompleto')
        except (OSError,RuntimeError,TimeoutError) as e:
            if 'IQ_OVERLOAD' in str(e):raise RuntimeError(str(e)) from e
            raise IQReadError(str(e)) from e
        return iq_from_bytes(raw)
    def _terminate(self):
        p=self.proc
        if p.poll() is None:
            p.kill()
            try:p.wait(timeout=3)
            except subprocess.TimeoutExpired:pass
        for f in (p.stdin,p.stdout):
            if f and not f.closed:f.close()
    def close(self):
        try:
            if self.proc.poll() is None and not self.proc.stdin.closed:
                self._exchange(['close',[]],timeout=4)
                self.proc.wait(timeout=2)
        except (OSError,RuntimeError,TimeoutError,subprocess.TimeoutExpired):pass
        finally:self._terminate()

if __name__=='__main__' and sys.argv[1:]==['--worker']:
    _serve()
