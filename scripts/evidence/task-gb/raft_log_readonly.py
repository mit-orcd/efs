#!/usr/bin/env python3
"""Incremental read-only parser of current RFL1 files; never opens an EFS store.
Reports framed bytes, command attribution, and replay-derived logical retention.
Live tail CRC/short/zero frames stop at the prior valid prefix; not corruption
verdicts. A changed inode causes a replay. No command bodies are retained.
CLI: raft_log_readonly.py FILE (use stopped owned fixtures/copies for proof).
"""
import collections, json, os, struct, sys, zlib
from pathlib import Path

WINDOW = 512 << 20

class LogReader:
    def __init__(self):
        self.inode = None
        self.offset = 8
        self.groups = {}
        self.frames = collections.Counter()
        self.physical_commands = collections.Counter()
        self.physical_command_bytes = collections.Counter()

    def group(self, n):
        return self.groups.setdefault(n, dict(entries={}, snap=0, base=0))

    def consume(self, payload):
        typ, group = payload[0], struct.unpack_from('>I',payload,1)[0]
        g = self.group(group); entries = g['entries']
        if typ == 2:
            idx, term, clen = struct.unpack_from('>QQI',payload,5)
            if len(payload) != 25+clen: raise ValueError('bad command length')
            op = payload[25] if clen else 0
            sub = payload[26] if clen>1 and op==9 else -1
            key = f'{group}:{op}:{sub}'
            entries[idx] = (clen, op, sub, term)
            self.physical_commands[key] += 1
            self.physical_command_bytes[key] += clen
        elif typ == 3:
            idx = struct.unpack_from('>Q',payload,5)[0]
            for i in [i for i in entries if i>=idx]: del entries[i]
        elif typ == 4:
            idx,term = struct.unpack_from('>QQ',payload,5)
            covered = sorted(i for i in entries if i<=idx)
            total = sum(entries[i][0] for i in covered)
            for i in covered:
                if total<=WINDOW: break
                total-=entries.pop(i)[0]; g['base']=i
            if not entries or max(entries)<idx:
                entries.clear(); g['base']=struct.unpack_from('>Q',payload,21)[0] if len(payload)==29 else idx
            g['snap']=idx
        elif typ not in (1,5): raise ValueError(f'unknown frame type {typ}')
        self.frames[str(typ)] += 1

    def sample(self, path):
        with Path(path).open('rb') as f:
            begin=os.fstat(f.fileno()); inode=(begin.st_dev,begin.st_ino)
            if self.inode!=inode or begin.st_size<self.offset:
                self.__init__(); self.inode=inode
            if f.read(8)!=struct.pack('>II',0x52464c31,1): raise ValueError('not current RFL1')
            f.seek(self.offset); tail='eof'
            while self.offset<begin.st_size:
                h=f.read(8)
                if len(h)<8: tail='short-header';break
                crc,n=struct.unpack('>II',h)
                if not crc and not n: tail='zero-preallocation';break
                if not 5<=n<=(8<<20)+64: tail='bad-frame-length';break
                p=f.read(n)
                if len(p)!=n: tail='short-payload';break
                if zlib.crc32(p)!=crc: tail='crc-mismatch';break
                self.consume(p);self.offset+=8+n
            end=os.fstat(f.fileno())
        summaries={}
        for n,g in self.groups.items():
            e=g['entries']; counts=collections.Counter(); sizes=collections.Counter()
            for clen,op,sub,term in e.values():
                key=f'{op}:{sub}';counts[key]+=1;sizes[key]+=clen
            summaries[n]=dict(entries=len(e),floor=min(e) if e else g['base']+1,
                              last=max(e) if e else g['snap'],snap=g['snap'],
                              command_bytes=sum(v[0] for v in e.values()),
                              new_command_bytes=sum(v[0] for i,v in e.items() if i>g['snap']),
                              commands=counts,command_bytes_by_op=sizes)
        return dict(valid_prefix_bytes=self.offset,file_bytes=begin.st_size,allocated_bytes=begin.st_blocks*512,
                    inode=inode,stable_during_read=(begin.st_size,begin.st_mtime_ns)==(end.st_size,end.st_mtime_ns),
                    tail=tail,frames=self.frames,groups=summaries,
                    physical_commands=self.physical_commands,physical_command_bytes=self.physical_command_bytes)

if __name__=='__main__': print(json.dumps(LogReader().sample(sys.argv[1]),sort_keys=True))
