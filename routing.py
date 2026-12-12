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
V4_NAME = "分流台 IPv4 直连"
V4_PROXY = {"name": V4_NAME, "type": "direct", "ip-version": "ipv4", "udp": True}
V4_LABEL = "兼容直连 · IPv4"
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

def compatible(row):
    return row["mode"] == "direct" and row.get("ipv4", False)

def route_label(row):
    return V4_LABEL if compatible(row) else LABELS[row["mode"]]

def bypass_hosts(rows):
    # These are exact destinations from a local diagnosis, never shared defaults.
    return {host for row in rows if compatible(row) for host in row.get("bypass_hosts", [])}

def bypass_loaded(rows, cfg):
    tun = cfg.get("tun") or {}
    return not tun.get("enable") or bypass_hosts(rows).issubset(tun.get("route-exclude-address") or [])

def render_bypass(raw, old, new):
    """Merge only the app's host routes into the active or Sparkle-owned TUN section."""
    if not old and not new:
        return raw
    text = raw.decode("utf-8-sig")
    nodes = yaml.compose(text, Loader=yaml.CBaseLoader).value
    for i, (key, _) in enumerate(nodes):
        if key.value != "tun":
            continue
        start = key.start_mark.index
        end = nodes[i+1][0].start_mark.index if i+1 < len(nodes) else len(text)
        tun = yaml.load(text[start:end], Loader=LOAD)["tun"] or {}
        current = tun.get("route-exclude-address") or []
        remaining = [item for item in current if item not in old - new]
        updated = remaining + sorted(new.difference(remaining))
        if updated == current:
            return raw
        tun["route-exclude-address"] = updated
        return (text[:start] + dump({"tun": tun}) + text[end:]).encode()
    return raw

def make_rules(rows):
    result = []
    for row in rows:
        match = row["match"]
        if compatible(row):
            # No DNS lookup can turn a literal IPv6 destination into an IPv4 host.
            # Fail public v6 promptly so dual-stack apps can retry their IPv4 targets.
            result.append([f"AND,(({match}),(IP-CIDR6,2000::/3,no-resolve)),REJECT", "REJECT"])
            result.append([match + "," + V4_NAME, V4_NAME])
            continue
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
  const ipv4 = IPV4_OUTBOUND;
  if (ipv4) {
    config.proxies = config.proxies || [];
    if (!config.proxies.some(p => p.name === ipv4.name)) config.proxies.push(ipv4);
  }
  const available = new Set([...(config["proxy-groups"] || []), ...(config.proxies || [])].map(p => p.name));
  const blocks = BLOCKS;
  const routes = blocks.filter(([group]) => !group || available.has(group)).flatMap(([,rules]) => rules);
  if (routes.length) {
    config["sub-rules"] = Object.assign({}, config["sub-rules"], {KEY: routes});
    config.rules = [ENTRY, ...(config.rules || []).filter(r => r !== ENTRY)];
  }
  return config;
}
""".replace("IPV4_OUTBOUND", json.dumps(V4_PROXY if any(map(compatible, rows)) else None)
            ).replace("BLOCKS", json.dumps(items,ensure_ascii=True)).replace("KEY",json.dumps(ID)).replace("ENTRY",json.dumps(ENTRY))

def render(raw, rules):
    text = raw.decode("utf-8-sig")
    doc = yaml.compose(text, Loader=yaml.CBaseLoader)
    fields = doc.value
    replacements = []
    seen = set()
    ipv4 = any(line.endswith("," + V4_NAME) for line in rules)
    for i,(key,node) in enumerate(fields):
        if key.value not in ("rules","sub-rules","proxies"): continue
        seen.add(key.value)
        end = fields[i+1][0].start_mark.index if i+1 < len(fields) else len(text)
        if key.value == "proxies":
            if not ipv4 and V4_NAME not in text[key.start_mark.index:end]:
                continue
            value = yaml.load(text[key.start_mark.index:end], Loader=LOAD)["proxies"] or []
            existing = next((p for p in value if p.get("name") == V4_NAME), None)
            if existing and existing != V4_PROXY:
                if ipv4:
                    raise ValueError("当前配置已有同名的 IPv4 出口，请先改名。")
                continue
            if ipv4 == bool(existing):
                continue
            if ipv4:
                value.append(V4_PROXY)
            else:
                value.remove(V4_PROXY)
        elif key.value == "rules":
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
    if "proxies" not in seen and ipv4: text += "\n" + dump({"proxies":[V4_PROXY]})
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
    try:
        os.replace(name,path)
    except OSError as exc:
        # Some Windows file systems return ERROR_INVALID_HANDLE for a rename
        # even though writing to the original file is supported.
        if getattr(exc, "winerror", None) != 6:
            raise
        previous = path.read_bytes() if path.exists() else None
        try:
            path.write_bytes(data)
            if path.read_bytes() != data:
                raise OSError("配置写入后校验失败。")
        except OSError:
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(previous)
            raise
    finally:
        Path(name).unlink(missing_ok=True)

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
        previous_rows = saved(root)
        records = {r["match"].casefold(): r for r in previous_rows}
        for key in removals: records.pop(key.casefold(),None)
        for row in updates:
            key = row["match"].casefold()
            if "bypass_hosts" in records.get(key, {}) and "bypass_hosts" not in row:
                row = dict(row, bypass_hosts=records[key]["bypass_hosts"])
            records[key] = row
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
        prior_hosts, hosts = bypass_hosts(previous_rows), bypass_hosts(rows)
        if prior_hosts or hosts:
            # Sparkle merges mihomo.yaml after global scripts, overriding arrays
            # set by JS. Keep both the generated profile and its source in sync.
            settings = root / "mihomo.yaml"
            originals[settings] = settings.read_bytes()
            writes[settings] = render_bypass(originals[settings], prior_hosts, hosts)
            writes[active] = render_bypass(writes[active], prior_hosts, hosts)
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
            if any(map(compatible, enabled)):
                outbound = call("GET", "/proxies")["proxies"].get(V4_NAME, {})
                if outbound.get("type", "").lower() != "direct":
                    raise RuntimeError("内核未加载 IPv4 直连出口。")
            if prior_hosts or hosts:
                after = call("GET", "/configs")
                tun = after.get("tun") or {}
                if not bypass_loaded(rows, after) or ((cfg.get("tun") or {}).get("enable") and not tun.get("enable")):
                    raise RuntimeError("内核未确认虚拟网卡的直连地址。")
        except Exception:
            for path in reversed(changed):
                if path.read_bytes() != writes[path]: continue
                if originals[path] is None: path.unlink()
                else: atomic(path,originals[path])
            if reload_attempted: call("PUT","/configs?force=true",{"path":str(active)})
            raise
        return rows
