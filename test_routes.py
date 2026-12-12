"""Run against a temporary Mihomo instance, leaving Sparkle untouched."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import routing as rt

def test_drop(root,call,client=None):
    import app
    from PySide6.QtCore import QMimeData, QUrl, Qt, QPoint
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from PySide6.QtTest import QTest
    from win32com.shell import shell
    import pythoncom
    from types import SimpleNamespace
    shortcut=root/"示例 应用.lnk"
    link=pythoncom.CoCreateInstance(shell.CLSID_ShellLink,None,pythoncom.CLSCTX_INPROC_SERVER,shell.IID_IShellLink)
    link.SetPath(sys._base_executable)
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(shortcut),True)
    ui=app.QApplication.instance() or app.QApplication([])
    ui.setStyle("Fusion")
    client=client or SimpleNamespace(name="Sparkle",pending=False,read=lambda:(rt.saved(root),*rt.status(call),True,""),
                           write=lambda u,r=():rt.change(u,r,root,call))
    window=app.Window(client)
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    def settle():
        deadline=time.monotonic()+12
        while window.busy and time.monotonic()<deadline:
            ui.processEvents()
            time.sleep(.015)
        ui.processEvents()
        assert not window.busy
    try:
        settle()
        sky=window.sky
        sky.paused=True
        left=Qt.MouseButton.LeftButton
        empty=QPoint(30,28)
        QTest.mousePress(sky,left,pos=empty)
        QTest.mouseMove(sky,empty+QPoint(65,45))
        QTest.mouseRelease(sky,left,pos=empty+QPoint(65,45))
        assert sky.yaw and sky.pitch and not window.rows
        window.centerButton.click()
        assert sky.yaw==sky.pitch==0
        data=QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(shortcut))])
        proxy=sky.geometryFor(1)[0]
        for event_type in (QDragEnterEvent,QDropEvent):
            event=event_type(proxy,Qt.DropAction.CopyAction,data,left,Qt.KeyboardModifier.NoModifier)
            ui.sendEvent(sky,event)
            assert event.isAccepted()
        settle()
        assert window.rows and window.rows[0]["mode"]=="proxy",window.feedback.text()
        point=next(hit[0].toPoint() for hit in sky.hits if hit[3]==0)
        target=sky.geometryFor(0)[0].toPoint()
        QTest.mousePress(sky,left,pos=point)
        QTest.mouseMove(sky,target)
        QTest.mouseRelease(sky,left,pos=target)
        settle()
        assert window.rows[0]["mode"]=="direct",window.feedback.text()
        window.listButton.click()
        if client.name == "Sparkle":
            window.tree.selectRow(0)
            window.v4Button.click()
            settle()
            assert rt.compatible(window.rows[0]) and window.tree.item(0,1).text()==rt.V4_LABEL
            window.tree.selectRow(0)
            window.controls[0].click()
            settle()
            assert not rt.compatible(window.rows[0]) and window.rows[0]["mode"]=="direct"
        else:
            assert window.v4Button.isHidden() and not window.addV4.isVisible()
        window.tree.selectRow(0)
        window.controls[1].click()
        settle()
        assert window.rows[0]["mode"]=="proxy",window.feedback.text()
        window.tree.selectRow(0)
        window.controls[-1].click()
        settle()
        assert not client.read()[0]
        print("View rotation, shortcut drop, orbit transfer, list editing and restore passed.")
    finally:
        window.close()

def main():
    exe=Path(sys.argv[1])
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        work=root/"work"
        work.mkdir()
        (root/"config.yaml").write_text("{}")
        (root/"mihomo.yaml").write_text("tun:\n  enable: false\n  route-exclude-address: [192.0.2.1/32]\n")
        (root/"override.yaml").write_text("items: []")
        pipe=r"\\.\pipe\app-route-test-"+str(os.getpid())
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        # The probe uses HTTP only. A free TCP port may be reserved for UDP on Windows.
        initial={"mode":"rule","port":port,"find-process-mode":"always",
                 "proxy-groups":[{"name":"Test Group","type":"select","proxies":["REJECT"]}],
                 "rules":["MATCH,DIRECT"]}
        active=work/"config.yaml"
        active.write_text(rt.dump(initial),encoding="utf8")
        log=(root/"core.log").open("wb")
        proc=subprocess.Popen([str(exe),"-d",str(work),"-f",str(active),"-ext-ctl-pipe",pipe],
                              stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            def call(method,path,payload=None):
                return rt.request(method,path,payload,pipe)
            for _ in range(60):
                try: call("GET","/version");break
                except RuntimeError: time.sleep(.1)
            else: raise AssertionError("test control pipe did not become ready")
            from shortcuts import resolve
            row=dict(resolve(sys._base_executable),mode="proxy",group="Test Group")
            # Requests to our local TCP server must hit REJECT only when the process rule applies.
            from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
            from threading import Thread
            import http.client
            class Handler(BaseHTTPRequestHandler):
                def log_message(self,*_): pass
                def do_GET(self):
                    self.send_response(200);self.end_headers();self.wfile.write(b"app-route-test")
            server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
            Thread(target=server.serve_forever,daemon=True).start()
            def direct():
                conn=http.client.HTTPConnection("127.0.0.1",port,timeout=3)
                try:
                    conn.request("GET","http://127.0.0.1:%d/probe"%server.server_port)
                    return conn.getresponse().read()==b"app-route-test"
                except (http.client.HTTPException,OSError): return False
                finally:conn.close()
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                if direct(): break
                time.sleep(.05)
            else: raise AssertionError("test proxy listener did not become ready")
            rt.change([row],root=root,call=call)
            assert not direct(), "process rule did not select test proxy"
            print("Real proxy traffic selected the configured group.")
            assert rt.saved(root)==[row]
            rt.change([dict(row,mode="direct",group="")],root=root,call=call)
            assert direct(), "direct route failed"
            rt.change([dict(row,mode="direct",group="")],root=root,call=call)
            assert rt.read_yaml(active)["rules"].count(rt.ENTRY)==1
            # Exact host exceptions belong to a single local rule. The user's
            # existing exclusion must survive both reapply and ordinary direct.
            compat = dict(row,mode="direct",group="",ipv4=True,bypass_hosts=["198.51.100.2/32"])
            rt.change([compat],root=root,call=call)
            assert direct()
            assert call("GET","/proxies")["proxies"][rt.V4_NAME]["type"].lower()=="direct"
            rt.change([],root=root,call=call)
            exclusions = rt.read_yaml(root/"mihomo.yaml")["tun"]["route-exclude-address"]
            assert exclusions == ["192.0.2.1/32","198.51.100.2/32"]
            assert rt.read_yaml(active)["proxies"].count(rt.V4_PROXY)==1
            rt.change([dict(row,mode="direct",group="")],root=root,call=call)
            assert rt.read_yaml(root/"mihomo.yaml")["tun"]["route-exclude-address"]==["192.0.2.1/32"]
            assert rt.V4_NAME not in call("GET","/proxies")["proxies"]
            print("IPv4 compatibility, host exceptions, reapply and ordinary direct passed.")
            tun=dict(row,mode="tun")
            def simulated_tun(method,path,payload=None):
                data=call(method,path,payload)
                if path=="/configs" and method=="GET": data["tun"]={"enable":True}
                return data
            rt.change([tun],root=root,call=simulated_tun)
            assert direct(),"HTTP entry for TUN-only application must be direct"
            expected=rt.read_yaml(active)
            js=rt.script_path(root).read_text(encoding="utf8")
            runner="const vm=require('vm'),fs=require('fs');const {code,cfg}=JSON.parse(fs.readFileSync(0));process.stdout.write(JSON.stringify(vm.runInNewContext(code+'\\nmain(cfg)',{cfg})));"
            result=subprocess.run(["node","-e",runner],input=json.dumps(dict(code=js,cfg=initial)),capture_output=True,text=True,check=True)
            rebuilt=json.loads(result.stdout)
            assert rebuilt["rules"]==expected["rules"] and rebuilt["sub-rules"]==expected["sub-rules"]
            # Reload failure must restore both the visible records and the live runtime file.
            old=active.read_bytes()
            def fail_once(method,path,payload=None):
                if method=="PUT" and not getattr(fail_once,"failed",False):
                    fail_once.failed=True
                    raise RuntimeError("test failure")
                return call(method,path,payload)
            try: rt.change([], [row["match"]], root=root,call=fail_once)
            except RuntimeError:pass
            else:raise AssertionError("expected reload failure")
            assert active.read_bytes()==old
            assert rt.saved(root)==[dict(tun, bypass_hosts=compat["bypass_hosts"])]
            assert not rt.bypass_hosts(rt.saved(root))
            rt.change([], [row["match"]], root=root,call=call)
            assert rt.read_yaml(active)["rules"]==initial["rules"] and direct()
            test_drop(root,call)
            server.shutdown();server.server_close()
            print("Direct, TUN-only HTTP fallback, persistent override, repeat edits, rollback and removal passed.")
        except Exception:
            print((root/"core.log").read_text(encoding="utf8",errors="replace")[-1200:])
            raise
        finally:
            proc.terminate();proc.wait(timeout=5)
            log.close()
if __name__=="__main__": main()

