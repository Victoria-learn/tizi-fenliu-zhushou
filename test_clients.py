"""Integration checks using the Windows cores from Clash Verge Rev and FlClash releases."""
import contextlib
import http.client
import json
import os
from pathlib import Path
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import win32file
import win32pipe

from clients import Client, FL, REV, VERGE, plain, active_prefix,render_flat
import routing as rt
from shortcuts import resolve

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]

@contextlib.contextmanager
def core(name, exe, root, active):
    opts=dict(creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if name==FL:
        pipe_name=r"\\.\pipe\fl-route-qa-"+str(os.getpid())
        pipe=win32pipe.CreateNamedPipe(pipe_name,win32pipe.PIPE_ACCESS_DUPLEX,
             win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_WAIT,1,65536,65536,5000,None)
        proc=subprocess.Popen([str(exe),pipe_name],**opts)
    else:
        pipe=None
        proc=subprocess.Popen([str(exe),"-d",str(root),"-f",str(active)],**opts)
    try:
        if pipe:
            win32pipe.ConnectNamedPipe(pipe,None)
            def recv(n):
                data=b""
                while len(data)<n: data+=win32file.ReadFile(pipe,n-len(data))[1]
                return data
            def rpc(method,args):
                msg=json.dumps({"id":method,"method":method,"arguments":args}).encode()
                win32file.WriteFile(pipe,struct.pack("<I",len(msg))+msg)
                until=time.monotonic()+12
                while time.monotonic()<until:
                    if not win32pipe.PeekNamedPipe(pipe,0)[1]:
                        time.sleep(.03);continue
                    packet=json.loads(recv(struct.unpack("<I",recv(4))[0]))
                    if packet.get("id")==method:
                        assert not packet.get("error"),packet
                        return
                raise RuntimeError("FlClashCore did not answer "+method)
            rpc("core.init",{"home-dir":str(root),"version":1})
            rpc("config.setup",{})
            rpc("listener.start",None)
        yield
    finally:
        if pipe:pipe.Close()
        if proc.poll() is None: proc.terminate()
        proc.wait(6)

def prepare(root,name,config,old_schema):
    def y(path,obj): path.write_text(rt.dump(obj),encoding="utf8")
    if name==FL:
        (root/"shared_preferences.json").write_text(json.dumps({"flutter.config":json.dumps({"currentProfileId":41})}))
        with contextlib.closing(sqlite3.connect(root/"database.sqlite")) as db:
            db.execute("create table profiles(id integer primary key)")
            db.execute("insert into profiles values(41)")
            if old_schema:
                db.execute("create table rules(id integer primary key,value text not null)")
                db.execute('create table profile_rule_mapping(id text primary key,profile_id int,rule_id int,scene text,"order" text)')
            else:
                db.execute('create table rules(id integer primary key,profile_id int,rule_action text not null,content text,rule_target text,"order" text)')
            db.commit()
        active=root/"config.yaml"
    else:
        (root/"profiles").mkdir()
        y(root/"profiles.yaml",{"current":"P1","items":[{"uid":"P1","option":{"rules":"r1"}},{"uid":"r1","file":"r1.yaml","type":"rules"}]})
        y(root/"profiles/r1.yaml",{"prepend":["DOMAIN,example.org,DIRECT"],"append":[],"delete":[]})
        active=root/"clash-verge.yaml"
    y(active,config)
    return active

def run(name,exe,old_schema=False):
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        app_port=free_port()
        cfg={"mode":"rule","mixed-port":app_port,"external-controller":"127.0.0.1:"+str(free_port()),
             "secret":"local-test","find-process-mode":"always","rules":["DOMAIN,example.org,DIRECT","MATCH,DIRECT"],
             "proxy-groups":[{"type":"select","name":"Test policy","proxies":["REJECT"]}]}
        if name==REV: cfg["external-controller-pipe"]=r"\\.\pipe\verge-mihomo-qa-"+str(os.getpid())
        active=prepare(root,name,cfg,old_schema)
        client=Client(name,root)
        row=dict(resolve(sys._base_executable),mode="proxy",group="Test policy")
        with core(name,exe,root,active):
            for _ in range(60):
                try:client.read();break
                except (RuntimeError,ConnectionError):time.sleep(.05)
            else:raise AssertionError("controller unavailable: "+name)
            class Handler(BaseHTTPRequestHandler):
                def log_message(self,*_): pass
                def do_GET(self):
                    self.send_response(200);self.end_headers();self.wfile.write(b"ok")
            server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
            threading.Thread(target=server.serve_forever,daemon=True).start()
            def direct():
                conn=http.client.HTTPConnection("127.0.0.1",app_port,timeout=2)
                try:
                    conn.request("GET",f"http://127.0.0.1:{server.server_port}/")
                    return conn.getresponse().read()==b"ok"
                except (http.client.HTTPException,OSError):return False
                finally:conn.close()
            try:
                for _ in range(40):
                    if direct(): break
                    time.sleep(.05)
                else: raise AssertionError("listener did not become ready")
                client.write([row])
                assert not direct() and client.read()[4]
                client.write([dict(row,mode="direct",group="")])
                assert direct()
                # Confirm precisely what each client's own persistence layer will consume.
                if name==FL:
                    with contextlib.closing(sqlite3.connect(root/"database.sqlite")) as db:
                        values=([i[0] for i in db.execute("select value from rules")] if old_schema else
                              [",".join(i) for i in db.execute("select rule_action,content,rule_target from rules")])
                elif name==REV:values=rt.read_yaml(root/"profiles/r1.yaml")["prepend"]
                else:
                    assert rt.ID in rt.read_yaml(root/"profiles.yaml")["chain"]
                    script=(root/"profiles"/(rt.ID+".js")).read_text()
                    runner=script+"\nprocess.stdout.write(JSON.stringify(main({rules:[]}).rules))"
                    values=json.loads(subprocess.check_output(["node","-e",runner]))
                assert values[0]==plain(client.read()[0])[0]
                # Rebuild from the client-native entries, as happens on a profile reload.
                current=client.read()[0]
                api=client.api(active)
                regenerated=rt.dump(dict(cfg,rules=values+cfg["rules"])).encode()
                if name==REV: regenerated=rt.dump(dict(cfg,rules=values+["MATCH,DIRECT"])).encode()
                rt.atomic(active,regenerated)
                api("PUT","/configs?force=true",{"path":str(active)})
                assert client.read()[4] and direct()
                # Test the conditional rule and HTTP fallback without opening a host TUN device.
                tun=[dict(current[0],mode="tun",group="Test policy")]
                rt.atomic(active,render_flat(regenerated,plain(current),plain(tun)))
                api("PUT","/configs?force=true",{"path":str(active)})
                assert active_prefix(tun,api("GET","/rules")["rules"]) and direct()
                rt.atomic(active,regenerated)
                api("PUT","/configs?force=true",{"path":str(active)})
                client.write([], [row["match"]])
                assert direct() and rt.read_yaml(active)["rules"]==cfg["rules"]
                if name==REV:assert rt.read_yaml(root/"profiles/r1.yaml")["prepend"]==["DOMAIN,example.org,DIRECT"]
                if name==FL:
                    with contextlib.closing(sqlite3.connect(root/"database.sqlite")) as db:assert db.execute("select count(*) from rules").fetchone()[0]==0
                from test_routes import test_drop
                test_drop(root,api,client)
            finally:
                server.shutdown();server.server_close()
        if name==FL:
            cfg["external-controller"]=""
            active.write_text(rt.dump(cfg),encoding="utf8")
            client.read(); client.write([row])
            assert client.pending and rt.read_yaml(active)==cfg
        print(name, "legacy DB" if old_schema else "", "passed")
if __name__=="__main__":
    if sys.argv[1]=="--case":
        run(sys.argv[2],Path(sys.argv[3]),"--old-db" in sys.argv)
    else:
        verge,fl,legacy=map(Path,sys.argv[1:])
        for case in [(REV,verge),(VERGE,legacy),(FL,fl),(FL,fl,"--old-db")]:
            subprocess.run([sys.executable,"-X","utf8",__file__,"--case",*case],check=True,timeout=45)
