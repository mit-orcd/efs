"""Admission only: match efs_listen_tcp SO_REUSEADDR; never retry or change ports."""
import socket,subprocess,time,json
from pathlib import Path
PORTS=[19820,19821,19822]
def probe_ports(ports,receipt):
    assert list(ports)==PORTS,'unexpected admission ports'
    held=[]
    try:
        for port in ports:
            sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
            held.append(sock)
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            sock.bind(('127.0.0.1',port))
    except OSError as error:
        evidence={'time':time.time(),'monotonic_ns':time.monotonic_ns(),'ports':list(ports),
            'errno':error.errno,'error':str(error),'SO_REUSEADDR':1,'retry':False}
        try:
            q=subprocess.run(['ss','-tanp'],capture_output=True,text=True,timeout=5)
            evidence.update(tcp_rc=q.returncode,tcp_rows=[x for x in q.stdout.splitlines() if any(':'+str(p) in x for p in ports)],tcp_stderr=q.stderr[-4096:])
        except Exception as exc:evidence['tcp_state_error']=str(exc)
        Path(receipt).write_text(json.dumps(evidence,indent=2)+'\n')
        raise
    finally:
        for sock in held:sock.close()
