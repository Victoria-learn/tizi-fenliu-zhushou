"""Sparkle application routes. Only the dedicated sub-rule and override are owned here."""
import contextlib
import http.client
import json
import os
import re
import tempfile
import time
import winreg
from pathlib import Path
import yaml
import win32event
import win32api

ROOT = Path(os.environ["APPDATA"]) / "sparkle"
PIPE = r"\\.\pipe\Sparkle\mihomo"
ID = "windows-drop-routing"
ENTRY = "SUB-RULE,(OR,((NETWORK,TCP),(NETWORK,UDP)))," + ID
HEADER = "// Windows 应用分流台 / 1\nconst apps = "
LABELS = {"direct": "直连", "proxy": "走代理", "tun": "仅 TUN 代理"}
LOAD = yaml.CSafeLoader
DUMP = yaml.CSafeDumper

def read_yaml(p):
    return yaml.load(p.read_bytes(), Loader=LOAD) or {}

def dump(val):
    return yaml.dump(val, Dumper=DUMP, allow_unicode=True, sort_keys=False, width=10000)

def request(method, path, payload=None, pipe=PIPE):
    body = json.dumps(payload).encode() if payload else b""
    head = (f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n").encode()
    try:
        stream = open(pipe, "r+b", buffering=0)
    except OSError as ex:
        raise RuntimeError("无法连接 Sparkle。请启动 Sparkle 和 Mihomo 内核，再点刷新。") from ex
    with stream:
        stream.write(head + body)
        class Reader:
            def makefile(self, *_):
                import io
                return io.BufferedReader(stream)
        reply = http.client.HTTPResponse(Reader())
        reply.begin()
        raw = reply.read()
        if reply.status >= 300:
            msg = json.loads(raw).get("message", "") if raw.startswith(b"{") else ""
            raise RuntimeError(f"内核拒绝加载（HTTP {reply.status}） {msg[:320]}")
        return json.loads(raw) if raw else {}

def status(call=request):
    cfg = call("GET", "/configs")
    proxies = call("GET", "/proxies")["proxies"]
    groups = [k for k,v in proxies.items() if v.get("all") and k != "GLOBAL" and "," not in k]
    if not groups:
        groups = [k for k,v in proxies.items() if v.get("type","").lower() not in
                  {"pass","direct","reject","rejectdrop","compatible","dns"} and k != "GLOBAL" and "," not in k]
    return cfg, groups, system_proxy()

def system_proxy():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as key:
        def value(name):
            try: return winreg.QueryValueEx(key, name)[0]
            except OSError: return ""
        return bool(value("ProxyEnable") or value("AutoConfigURL"))

def script_path(root):
    return root / "override" / (ID + ".js")

def saved(root=ROOT):
    file = script_path(root)
    if not file.exists(): return []
    text = file.read_text(encoding="utf-8")
    if not text.startswith(HEADER): raise ValueError("覆写文件名称已被其他配置使用。")
    return json.loads(text[len(HEADER):].split(";\n",1)[0])

def make_rules(rows):
    result = []
    for row in rows:
        match = row["match"]
        if row["mode"] == "tun":
            result.append(["AND,((IN-TYPE,TUN),(" + match + "))," + row["group"],row["group"]])
        policy = row["group"] if row["mode"] == "proxy" else "DIRECT"
        result.append([match + "," + policy,policy])
    return result

def script(rows):
    # If a profile lacks a selected group, let that application use its original rules.
    items = [[row.get("group","") if row["mode"] != "direct" else "",
              [r for r,_ in make_rules([row])]] for row in rows]
    return HEADER + json.dumps(rows,ensure_ascii=True) + ";\n" + """
function main(config) {
  const available = new Set([...(config["proxy-groups"] || []), ...(config.proxies || [])].map(p => p.name));
  const blocks = BLOCKS;
  const routes = blocks.filter(([group]) => !group || available.has(group)).flatMap(([,rules]) => rules);
  if (routes.length) {
    config["sub-rules"] = Object.assign({}, config["sub-rules"], {KEY: routes});
    config.rules = [ENTRY, ...(config.rules || []).filter(r => r !== ENTRY)];
  }
  return config;
}
""".replace("BLOCKS", json.dumps(items,ensure_ascii=True)).replace("KEY",json.dumps(ID)).replace("ENTRY",json.dumps(ENTRY))

def render(raw, rules):
    text = raw.decode("utf-8-sig")
    doc = yaml.compose(text, Loader=yaml.CBaseLoader)
    fields = doc.value
    replacements = []
    seen = set()
    for i,(key,node) in enumerate(fields):
        if key.value not in ("rules","sub-rules"): continue
        seen.add(key.value)
        end = fields[i+1][0].start_mark.index if i+1 < len(fields) else len(text)
        if key.value == "rules":
            original = [item.value for item in node.value if item.value != ENTRY]
            value = ([ENTRY] if rules else []) + original
        else:
            value = yaml.load(text[key.start_mark.index:end], Loader=LOAD)["sub-rules"] or {}
            value.pop(ID,None)
            if rules: value[ID] = rules
        replacements.append((key.start_mark.index,end,dump({key.value:value})))
    for start,end,replacement in reversed(replacements):
        text = text[:start] + replacement + text[end:]
    if "rules" not in seen and rules: text += "\n" + dump({"rules":[ENTRY]})
    if "sub-rules" not in seen and rules: text += "\n" + dump({"sub-rules":{ID:rules}})
    return text.encode("utf-8")

def atomic(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        name = temp.name
        try: temp.write(data)
        except BaseException:
            temp.close()
            Path(name).unlink(missing_ok=True)
            raise
    try: os.replace(name,path)
    finally: Path(name).unlink(missing_ok=True)

@contextlib.contextmanager
def writer():
    lock = win32event.CreateMutex(None, False, r"Local\SparkleWindowsDropRouting")
    result = win32event.WaitForSingleObject(lock,8000)
    if result not in (0,128):
        win32api.CloseHandle(lock)
        raise RuntimeError("另一窗口正在应用分流，请稍后重试。")
    try: yield
    finally:
        win32event.ReleaseMutex(lock)
        win32api.CloseHandle(lock)

def work_file(root):
    data = read_yaml(root/"config.yaml")
    folder = root/"work"
    if data.get("diffWorkDir"):
        folder /= str(read_yaml(root/"profile.yaml").get("current") or "default")
    return folder/"config.yaml"

def validate_updates(updates,cfg,groups):
    if cfg.get("mode","").lower() != "rule":
        raise ValueError("请先在代理客户端选择「规则」模式，再应用分流。")
    if str(cfg.get("find-process-mode","")).lower() == "off":
        raise ValueError("请先在代理客户端开启进程识别。")
    for row in updates:
        if row["mode"]=="tun" and not (cfg.get("tun") or {}).get("enable"):
            raise ValueError("请先在代理客户端开启虚拟网卡，再添加仅 TUN 代理规则。")
        if row["mode"]!="direct" and row["group"] not in groups:
            raise ValueError("请先选择当前订阅可用的代理策略组。")

def change(updates, removals=(), root=ROOT, call=request):
    with writer():
        cfg, groups, system = status(call)
        validate_updates(updates,cfg,groups)
        records = {r["match"].casefold(): r for r in saved(root)}
        for key in removals: records.pop(key.casefold(),None)
        for row in updates: records[row["match"].casefold()] = row
        rows = list(records.values())
        active = work_file(root)
        index_file = root/"override.yaml"
        js = script_path(root)
        originals = {p:p.read_bytes() if p.exists() else None for p in [active,index_file,js]}
        index = yaml.load(originals[index_file] or b"items: []",Loader=LOAD)
        entries = index.get("items") or []
        existing = next((i for i in entries if i["id"]==ID),None)
        if existing and not originals[js]: raise ValueError("已有同名覆写，请在 Sparkle 检查覆写列表。")
        entries = [i for i in entries if i["id"]!=ID]
        entries.append(dict(id=ID,name="应用分流台",type="local",ext="js",**{"global":True},updated=int(time.time()*1000)))
        index["items"] = entries
        enabled = [row for row in rows if row["mode"]=="direct" or row["group"] in groups]
        rules = [r for r,_ in make_rules(enabled)]
        writes = {js:script(rows).encode(),index_file:dump(index).encode(),active:render(originals[active],rules)}
        changed = []
        reload_attempted = False
        try:
            for path,data in writes.items():
                current = path.read_bytes() if path.exists() else None
                if current != originals[path]: raise RuntimeError("Sparkle 同时更新了配置，请重试。")
                if current != data:
                    atomic(path,data)
                    changed.append(path)
            reload_attempted = True
            call("PUT","/configs?force=true",{"path":str(active)})
            live = call("GET","/rules").get("rules",[])
            present = bool(live and live[0].get("proxy")==ID)
            if bool(rules) != present: raise RuntimeError("内核回读与预期规则不一致。")
        except Exception:
            for path in reversed(changed):
                if path.read_bytes() != writes[path]: continue
                if originals[path] is None: path.unlink()
                else: atomic(path,originals[path])
            if reload_attempted: call("PUT","/configs?force=true",{"path":str(active)})
            raise
        return rows
