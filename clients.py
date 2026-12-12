"""Windows client discovery, native rule storage, and Mihomo reload."""
import contextlib
import glob
import http.client
import json
import os
import sqlite3
import time
import re
import win32file
from pathlib import Path
from urllib.parse import urlsplit

import psutil
import yaml

import routing as rt

SPARKLE = "Sparkle"
REV = "Clash Verge Rev"
VERGE = "Clash Verge"
FL = "FlClash"
NAMES = [SPARKLE, REV, VERGE, FL]
STORE = Path(os.environ["LOCALAPPDATA"]) / "WindowsAppRouting" / "clients.json"
DISK_NOTICE = "已保存到 FlClash 当前配置。请重启 FlClash 加载；开启本机外部控制器可在以后拖入时立即生效。"

def preferences():
    return json.loads(STORE.read_text(encoding="utf8")) if STORE.exists() else {}

def choose(name, folder=None):
    data = preferences()
    data["client"] = name
    if folder: data.setdefault("folders", {})[name] = str(folder)
    rt.atomic(STORE, json.dumps(data, ensure_ascii=False).encode())

def default_roots():
    roaming = Path(os.environ["APPDATA"])
    return {SPARKLE: roaming/"sparkle", REV: roaming/"io.github.clash-verge-rev.clash-verge-rev",
            VERGE: Path.home()/".config"/"clash-verge", FL: roaming/"com.follow"/"clash"}

def root_for(name):
    return Path(preferences().get("folders", {}).get(name, default_roots()[name]))

def initial_client():
    prefs = preferences()
    if prefs.get("client") in NAMES: return prefs["client"]
    active = {p.info["name"].lower() for p in psutil.process_iter(["name"]) if p.info["name"]}
    for name, exe in [(FL,"flclash.exe"),(REV,"clash-verge.exe"),(VERGE,"clash-verge.exe"),(SPARKLE,"sparkle.exe")]:
        if exe in active and root_for(name).is_dir(): return name
    return next((name for name in NAMES if root_for(name).is_dir()), SPARKLE)

def json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2).encode("utf8")

def present(path):
    return path.read_bytes() if path.is_file() else None

def plain(rows):
    # A single OR term keeps rules distinct from ordinary user-authored PROCESS rules.
    result = []
    expanded=[dict(row,match=match) for row in rows for match in row.get("core_matches",[row["match"]])]
    for line, group in rt.make_rules(expanded):
        expr = line.rsplit(",", 1)[0]
        if not expr.startswith("AND,"): line = "OR,((" + expr + "))," + group
        result.append(line)
    return result

def legacy_row(row):
    # Clash.Meta 1.16 asks Windows for native device paths and compares them literally.
    kind,pattern=row["match"].split(",",1)
    if kind=="PROCESS-PATH-WILDCARD":
        if row.get("install_dir"):
            paths=list(Path(row["install_dir"]).rglob("*.exe"))
        elif pattern.endswith("\\*"):
            paths=list(Path(pattern[:-2]).rglob("*.exe"))
        else:
            paths=list(map(Path,glob.glob(pattern)))
    else:
        paths=[Path(row["detail"])]
    if not paths: raise ValueError("旧版内核未找到应用程序文件，请重新拖入快捷方式。")
    matches=[]
    for path in paths:
        drive=path.drive
        if not re.fullmatch("[A-Za-z]:",drive) or "," in str(path):
            raise ValueError("此路径需要新版 Mihomo；请改用 Clash Verge Rev。")
        device=win32file.QueryDosDevice(drive).split("\0")[0]
        matches.append("PROCESS-PATH,"+device+str(path)[len(drive):])
    return dict(row,core_matches=sorted(set(matches)))

def replace_block(values, old, new):
    rest = list(values)
    if old:
        for start in range(len(rest)-len(old)+1):
            if rest[start:start+len(old)] == old:
                del rest[start:start+len(old)]
                break
    return new + rest

def render_flat(raw, old, new):
    text = raw.decode("utf-8-sig")
    fields = yaml.compose(text, Loader=yaml.CBaseLoader).value
    for i,(key,seq) in enumerate(fields):
        if key.value == "rules":
            end = fields[i+1][0].start_mark.index if i+1 < len(fields) else len(text)
            rules = [n.value for n in seq.value]
            return (text[:key.start_mark.index] + rt.dump({"rules":replace_block(rules,old,new)}) + text[end:]).encode()
    return (text + "\n" + rt.dump({"rules":new})).encode()

def active_prefix(rows, live):
    rules=plain(rows)
    if len(live)<len(rules): return False
    for rule, actual in zip(rules,live):
        op,body=rule.split(",",1)
        expr,group=body.rsplit(",",1)
        # Mihomo prints logical children with display names and operator separators.
        expected=expr.replace("),(PROCESS",") && (PROCESS")
        for a,b in [("IN-TYPE","InType"),("PROCESS-PATH-WILDCARD","ProcessPathWildcard"),
                    ("PROCESS-PATH-REGEX","ProcessPathRegex"),("PROCESS-PATH","ProcessPath"),("PROCESS-NAME","ProcessName")]:
            expected=expected.replace(a+",",b+",",1)
        if (actual["type"].upper()!=op or actual["proxy"]!=group or
            actual["payload"].casefold()!=expected.casefold()): return False
    return True

def controller(name, config, root=None):
    pipe = config.get("external-controller-pipe") or ""
    if pipe.startswith("\\\\.\\pipe\\") and name != FL:
        if pipe.casefold()==rt.PIPE.casefold(): raise ValueError("所选目录指向 Sparkle，请检查客户端数据目录。")
        def call(method, route, payload=None):
            try: return rt.request(method,route,payload,pipe)
            except RuntimeError as ex: raise RuntimeError(str(ex).replace("Sparkle",name)) from ex
        return call
    address = config.get("external-controller")
    if not address:
        if name == FL: return None
        raise ValueError("请启动客户端并在内核设置中启用本机外部控制器。")
    url=urlsplit("//"+str(address))
    host=url.hostname
    if host in {"0.0.0.0","*","localhost"}: host="127.0.0.1"
    if host=="::": host="::1"
    if host not in {"127.0.0.1","::1"} or not url.port:
        raise ValueError("请在客户端把外部控制器设为 127.0.0.1:端口。")
    port=url.port
    owners={c.pid for c in psutil.net_connections(kind="tcp") if c.status=="LISTEN" and c.laddr.port==port
            and c.laddr.ip in {host,"::","0.0.0.0"} and c.pid}
    allowed=({"flclashcore.exe","flclash.exe"} if name==FL else
             {"verge-mihomo.exe","verge-mihomo-alpha.exe","clash-meta.exe","clash.exe","mihomo.exe"})
    def belongs(pid):
        try:
            proc=psutil.Process(pid)
            if proc.name().lower() not in allowed: return False
            if root and name!=FL:
                args=proc.cmdline()
                if "-d" in args and args.index("-d")+1<len(args):
                    return Path(args[args.index("-d")+1]).resolve()==root.resolve()
            return True
        except psutil.NoSuchProcess:
            return False
        except psutil.AccessDenied:
            # Service-mode cores can hide their command line; the local listener and image name identify them.
            return proc.name().lower() in allowed
    if not any(belongs(pid) for pid in owners):
        raise RuntimeError(f"{name} 的控制器未运行，或该端口由其他程序使用。")
    headers={"Content-Type":"application/json"}
    if config.get("secret"): headers["Authorization"]="Bearer "+str(config["secret"])
    def call(method,route,payload=None):
        conn=http.client.HTTPConnection(host,port,timeout=12)
        try:
            conn.request(method,route,json.dumps(payload).encode() if payload else None,headers)
            response=conn.getresponse()
            raw=response.read()
            if response.status>=300:
                detail=json.loads(raw).get("message","") if raw.startswith(b"{") else ""
                raise RuntimeError(f"{name} 控制器返回 HTTP {response.status}。{detail[:150]}")
            return json.loads(raw) if raw else {}
        finally: conn.close()
    return call

def fl_context(root):
    prefs=json.loads((root/"shared_preferences.json").read_text(encoding="utf-8-sig"))
    value=prefs.get("flutter.config",prefs.get("config",{}))
    data=json.loads(value) if isinstance(value,str) else value
    profile=data.get("currentProfileId")
    if not isinstance(profile,int): raise ValueError("请在 FlClash 中选择一个配置。")
    return profile

def meta_state(root,scope):
    if not str(scope).replace("-","").replace("_","").isalnum(): raise ValueError("无法识别配置编号。")
    return root/"app-routing"/(str(scope)+".json")

def fl_native(db, profile, old_ids, rules):
    columns={r[1] for r in db.execute("pragma table_info(rules)")}
    profile_cols={r[1] for r in db.execute("pragma table_info(profiles)")}
    if not db.execute("select 1 from profiles where id=?",(profile,)).fetchone():
        raise ValueError("当前 FlClash 配置已切换或删除，请刷新。")
    old_schema="value" in columns
    if old_schema:
        mode_col=next((k for k in ("overwrite_type","extend_type") if k in profile_cols),None)
        if mode_col and db.execute("select "+mode_col+" from profiles where id=?",(profile,)).fetchone()[0]=="script":
            raise ValueError("此版 FlClash 的脚本模式与附加规则互斥。请选择标准覆写，或升级至 0.9.5。")
    elif not {"rule_action","profile_id","rule_target","content","order"} <= columns:
        raise ValueError("此 FlClash 版本的规则数据库格式尚未适配。")
    for rule_id in old_ids:
        if old_schema:
            link=db.execute("delete from profile_rule_mapping where rule_id=? and profile_id=? and scene='added'",(rule_id,profile))
            if link.rowcount:
                db.execute("delete from rules where id=? and not exists(select 1 from profile_rule_mapping where rule_id=?)",(rule_id,rule_id))
        else: db.execute("delete from rules where id=? and profile_id=?",(rule_id,profile))
    ids=[]
    for i,line in enumerate(rules):
        # Valid fractional-index keys, ahead of ordinary a0-based rows in the client's sort.
        order=("y"+"z"*25+"%08xV"%(0xffffffff-i) if old_schema
               else "B"+"0"*25+format(i+1,"08x")+"V")
        if old_schema:
            cur=db.execute("insert into rules(value) values(?)",(line,))
            rid=cur.lastrowid
            db.execute('insert into profile_rule_mapping(id,profile_id,rule_id,scene,"order") values(?,?,?, ?,?)',
                       (f"{profile}_{rid}_added",profile,rid,"added",order))
        else:
            action,body=line.split(",",1)
            content,target=body.rsplit(",",1)
            cur=db.execute('insert into rules(profile_id,rule_action,content,rule_target,"order") values(?,?,?,?,?)',
                           (profile,action,content,target,order))
            rid=cur.lastrowid
        ids.append(rid)
    return ids

class Client:
    def __init__(self,name,root=None):
        self.name=name
        self.root=Path(root) if root else root_for(name)
        self.pending=False
        self.view_scope=None

    def context(self):
        root=self.root
        if self.name==FL:
            if not (root/"database.sqlite").is_file(): raise ValueError("找不到 FlClash 数据目录。请启动 FlClash，或点击「目录」选择包含 database.sqlite 的文件夹。")
            return fl_context(root),root/"config.yaml",None
        if not (root/"profiles.yaml").is_file(): raise ValueError(f"找不到 {self.name} 数据目录。请启动客户端，或点击「目录」选择包含 profiles.yaml 的文件夹。")
        index=rt.read_yaml(root/"profiles.yaml")
        current=index.get("current")
        if not current: raise ValueError("请先在客户端选择订阅。")
        if self.name==VERGE: return "verge-chain",root/"clash-verge.yaml",None
        items={item["uid"]:item for item in index["items"] if item.get("uid")}
        item=items.get(current,{})
        uid=(item.get("option") or {}).get("rules") or ("Rules" if "Rules" in items else "AppRoutes-"+str(current))
        rule_file=items.get(uid,{}).get("file")
        file=(root/"profiles"/(rule_file or str(uid)+".yaml")).resolve()
        if file.parent!=(root/"profiles").resolve(): raise ValueError("订阅的规则文件位置无效。")
        return uid,root/"clash-verge.yaml",file

    def api(self,path):
        return controller(self.name,rt.read_yaml(path),self.root)

    def read(self):
        if self.name==SPARKLE:
            rows=rt.saved(self.root)
            cfg,groups,system=rt.status()
            live=rt.request("GET","/rules")["rules"][:1] if rows else []
            loaded = not rows or bool(live and live[0]["proxy"] == rt.ID and rt.bypass_loaded(rows, cfg))
            return rows,cfg,groups,system,loaded,""
        scope,path,_=self.context()
        self.view_scope=scope
        state=self.state(scope)
        cfg=rt.read_yaml(path)
        call=self.api(path)
        self.pending=call is None
        if call:
            cfg,groups,system=rt.status(call)
            live=call("GET","/rules")["rules"] if state["rows"] else []
            registered=active_prefix(state["rows"],live)
        else:
            groups=[g["name"] for g in cfg.get("proxy-groups",[]) if "," not in g["name"]]
            system=rt.system_proxy()
            registered=False
        return state["rows"],cfg,groups,system,registered,""

    def state(self,scope):
        data=present(meta_state(self.root,scope))
        return json.loads(data) if data else {"rows":[],"ids":[]}

    def write(self,updates,removals=()):
        if self.name==SPARKLE: return rt.change(updates,removals,root=self.root)
        with rt.writer(),contextlib.ExitStack() as stack:
            scope,active,native=self.context()
            if self.view_scope is not None and scope!=self.view_scope: raise ValueError("当前订阅已改变，请先刷新。")
            original=active.read_bytes()
            cfg=yaml.load(original,Loader=rt.LOAD)
            call=self.api(active)
            if call:
                if self.name==VERGE:
                    version=call("GET","/version")
                    if not version.get("meta"): raise ValueError("请在 Clash Verge 中选择 Clash.Meta 内核。")
                    old_core=re.search(r"v?1\.(\d+)",version.get("version",""))
                    if old_core and int(old_core[1])<=16: updates=[legacy_row(r) for r in updates]
                live,groups,_=rt.status(call)
            else:
                live=cfg
                groups=[g["name"] for g in cfg.get("proxy-groups",[])]
            rt.validate_updates(updates,live,groups)
            state=self.state(scope)
            old=state["rows"]
            records={r["match"].casefold():r for r in old}
            for key in removals: records.pop(key.casefold(),None)
            for row in updates: records[row["match"].casefold()]=row
            rows=list(records.values())
            before,after=plain(old),plain(rows)
            if any(r["mode"]!="direct" and r["group"] not in groups for r in rows):
                raise ValueError("有规则引用已移除的策略组，请更改该规则或恢复原规则。")
            writes={}
            def stage(file,expected,new):
                writes[file]=(expected,new)
            ids=[]
            db=None
            if self.name==FL:
                db=stack.enter_context(contextlib.closing(sqlite3.connect((self.root/"database.sqlite").as_uri()+"?mode=rw",uri=True,timeout=3)))
                db.execute("pragma foreign_keys=ON")
                db.execute("begin immediate")
                ids=fl_native(db,scope,state.get("ids",[]),after)
            elif self.name==REV:
                index_file=self.root/"profiles.yaml"
                index_raw=index_file.read_bytes()
                index=yaml.load(index_raw,Loader=rt.LOAD)
                if not any(i.get("uid")==scope for i in index["items"]):
                    current=next(i for i in index["items"] if i.get("uid")==index["current"])
                    current["option"]=dict(current.get("option") or {},rules=scope)
                    index["items"].append(dict(uid=scope,type="rules",name="应用分流台",file=native.name,updated=int(time.time())))
                    stage(index_file,index_raw,rt.dump(index).encode())
                raw=present(native)
                seq=yaml.load(raw,Loader=rt.LOAD) if raw else {}
                seq=seq or {}
                seq["prepend"]=replace_block(seq.get("prepend") or [],before,after)
                seq.setdefault("append",[])
                seq.setdefault("delete",[])
                stage(native,raw,rt.dump(seq).encode())
            else:
                index_file=self.root/"profiles.yaml"
                raw=index_file.read_bytes()
                index=yaml.load(raw,Loader=rt.LOAD)
                index["items"]=[i for i in index["items"] if i.get("uid")!=rt.ID]
                chain=[uid for uid in (index.get("chain") or []) if uid!=rt.ID]
                script_file=self.root/"profiles"/(rt.ID+".js")
                if rows:
                    blocks=[[r["group"],plain([r])] for r in rows]
                    source=("function main(c) { var names = (c['proxy-groups'] || []).concat(c.proxies || []).map(function(g){return g.name;}); "
                            "var rules=[]; "+json.dumps(blocks)+".forEach(function(b){if(!b[0] || names.indexOf(b[0])>=0) rules=rules.concat(b[1]);}); "
                            "c.rules=rules.concat(c.rules || []); return c; }\n")
                    stage(script_file,present(script_file),source.encode())
                    index["items"].append(dict(uid=rt.ID,type="script",name="应用分流台",file=script_file.name,updated=int(time.time())))
                    chain.append(rt.ID)
                index["chain"]=chain
                stage(index_file,raw,rt.dump(index).encode())
            state_path=meta_state(self.root,scope)
            last_live=state.get("live_rules",before)
            stage(state_path,present(state_path),json_bytes(dict(rows=rows,ids=ids,live_rules=after if call else last_live)))
            if call:
                base=original
                if last_live and last_live!=before:
                    base=render_flat(base,last_live,[])
                stage(active,original,render_flat(base,before,after))
            changed=[]
            attempted=False
            try:
                if self.context()[0]!=scope: raise ValueError("客户端刚切换了订阅，请刷新。")
                for file,(previous,new) in writes.items():
                    if present(file)!=previous: raise ValueError("客户端同时更新了配置，请刷新后重试。")
                    if new!=previous:
                        rt.atomic(file,new)
                        changed.append(file)
                if call:
                    attempted=True
                    call("PUT","/configs?force=true",{"path":str(active)})
                    live=call("GET","/rules")["rules"]
                    if not active_prefix(rows,live) or (not rows and old and active_prefix(old,live)):
                        raise ValueError("内核未确认新规则。")
                if db: db.commit()
            except Exception:
                if db: db.rollback()
                for file in reversed(changed):
                    previous,new=writes[file]
                    if present(file)!=new: continue
                    if previous is None: file.unlink(missing_ok=True)
                    else: rt.atomic(file,previous)
                if attempted and present(active)==original: call("PUT","/configs?force=true",{"path":str(active)})
                raise
            self.pending=call is None
            return rows
