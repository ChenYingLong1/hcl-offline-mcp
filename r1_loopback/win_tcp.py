"""Read-only Windows IP Helper table. No scans: compare only the two designated local ports."""
import os,socket,struct
from .evidence import Blocked,need,Row

ST={1:'Closed',2:'Listen',3:'SynSent',4:'SynReceived',5:'Established',6:'FinWait1',
    7:'FinWait2',8:'CloseWait',9:'Closing',10:'LastAck',11:'TimeWait',12:'DeleteTCB'}
def decode(raw,version,wanted):
    need(version in (4,6) and len(raw)>=4,'unknown_tcp_table')
    size=24 if version==4 else 56
    n=struct.unpack_from('<I',raw)[0];need(4+n*size<=len(raw) and len(raw)<=8*1024*1024,'truncated_tcp_table')
    found=[]
    for i in range(n):
        o=4+i*size
        lp=int.from_bytes(raw[o+(8 if version==4 else 20):o+(10 if version==4 else 22)],'big')
        if lp not in wanted:continue  # never return/process another tuple's address or owner
        if version==4:
            st,pid=struct.unpack_from('<I',raw,o)[0],struct.unpack_from('<I',raw,o+20)[0]
            addr=socket.inet_ntop(socket.AF_INET,raw[o+4:o+8])
            remote=socket.inet_ntop(socket.AF_INET,raw[o+12:o+16]);rp=int.from_bytes(raw[o+16:o+18],'big')
        else:
            st,pid=struct.unpack_from('<II',raw,o+48);addr=socket.inet_ntop(socket.AF_INET6,raw[o:o+16])
            remote=socket.inet_ntop(socket.AF_INET6,raw[o+24:o+40]);rp=int.from_bytes(raw[o+44:o+46],'big')
        # Microsoft defines a listener's remote address/port as unspecified; not an identifier of the listener.
        if st==2:remote='0.0.0.0' if version==4 else '::';rp=0
        found.append(Row(addr,lp,ST.get(st,'Unknown'),pid,remote,rp))
    return tuple(found)

def table_pair(server,client=None):
    need(os.name=='nt' and type(server) is int and 1024<=server<=65535 and
         (client is None or type(client) is int and 0<client<=65535 and server!=client),'invalid_or_foreign_tcp_scope')
    import ctypes as c
    dll=c.WinDLL('iphlpapi',use_last_error=True)
    fun=dll.GetExtendedTcpTable
    fun.argtypes=(c.c_void_p,c.POINTER(c.c_uint32),c.c_int,c.c_uint32,c.c_int,c.c_uint32);fun.restype=c.c_uint32
    ret=[]
    for fam,ver in ((2,4),(23,6)):
        length=c.c_uint32()
        need(fun(None,c.byref(length),False,fam,5,0)==122,'tcp_table_unavailable')
        for tries in range(3):
            need(4<=length.value<=8*1024*1024,'tcp_table_too_large')
            buf=c.create_string_buffer(length.value);r=fun(buf,c.byref(length),False,fam,5,0)
            if r==0:
                ret.extend(decode(buf.raw,ver,{server,client}));break
            need(r==122 and tries<2,'tcp_table_unstable')
    return tuple(x for x in ret if x.port==server),tuple(x for x in ret if x.port==client)
