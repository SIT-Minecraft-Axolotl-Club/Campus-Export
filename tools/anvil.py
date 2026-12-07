"""Read Java Edition Anvil NBT and padded palette indices without loading a game server."""
import struct
import zlib
from functools import lru_cache
import numpy as np

class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0
    def take(self, n):
        i=self.pos
        self.pos+=n
        return self.data[i:i+n]
    def number(self, fmt):
        value=struct.unpack_from(fmt,self.data,self.pos)[0]
        self.pos+=struct.calcsize(fmt)
        return value
    def string(self):
        return self.take(self.number('>H')).decode('utf8','replace')
    def tag(self, kind):
        if kind in (1,2,3,4,5,6):
            return self.number(['','>b','>h','>i','>q','>f','>d'][kind])
        if kind in (7,11,12):
            return self.take(self.number('>i') * {7:1,11:4,12:8}[kind])
        if kind==8:
            return self.string()
        if kind==9:
            subtype=self.number('>B')
            return [self.tag(subtype) for _ in range(self.number('>i'))]
        if kind==10:
            out={}
            while (subtype:=self.number('>B')):
                name=self.string()
                out[name]=self.tag(subtype)
            return out
        raise ValueError(kind)

def read_chunk(region,slot):
    offset=int.from_bytes(region[slot*4:slot*4+3],'big')*4096
    if not offset:
        return None
    length, codec = struct.unpack_from('>IB',region,offset)
    payload=region[offset+5:offset+length+4]
    if codec==2:data=zlib.decompress(payload)
    elif codec==1:data=zlib.decompress(payload,31)
    elif codec==3:data=payload
    else:raise ValueError(f"区块压缩类型 {codec} 暂未支持，请使用新版 Java 导出为常规 zlib Anvil 存档")
    reader=Reader(data)
    kind=reader.number('>B')
    reader.string()
    return reader.tag(kind)

@lru_cache(20)
def index_arrays(n,bits):
    i=np.arange(n,dtype='uint64')
    return (i//(64//bits)).astype(int),(i%(64//bits))*bits

def unpack(data,bits,n):
    indices,shift=index_arrays(n,bits)
    return ((np.frombuffer(data,dtype='>u8')[indices] >> shift) & ((1<<bits)-1)).astype(np.uint16)
