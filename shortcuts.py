import os
import re
import shutil
import subprocess
from pathlib import Path
import pythoncom
from win32com.shell import shell, shellcon

def packaged(appid, title):
    family, _, app = appid.rpartition("!")
    name, sep, publisher = family.rpartition("_")
    if not sep or not re.fullmatch(r"[A-Za-z0-9.-]+",name) or not re.fullmatch(r"[A-Za-z0-9]+",publisher):
        raise ValueError("无法识别该商店应用的包名。")
    program = (
        "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
        "$p=Get-AppxPackage -Name $env:APP_ROUTE_PACKAGE | Where-Object PackageFamilyName -eq $env:APP_ROUTE_FAMILY | Select-Object -First 1; "
        "if($p){[Console]::Write($p.InstallLocation)}"
    )
    env=dict(os.environ,APP_ROUTE_PACKAGE=name,APP_ROUTE_FAMILY=family)
    cmd=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    result=subprocess.run([str(cmd),"-NoProfile","-NonInteractive","-Command",program],
                          env=env,capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
    location=result.stdout.decode("utf8").strip()
    if not location: raise ValueError("找不到已安装的应用包：" + title)
    pattern=str(Path(location).parent / (name + "_*__" + publisher) / "*")
    return {"name":title,"match":"PROCESS-PATH-WILDCARD,"+pattern,"detail":str(Path(location).parent / (name + "_*__" + publisher)),"install_dir":location}

def resolve(file):
    file=Path(file)
    title=file.stem
    target=file
    args=""
    if file.suffix.lower()==".lnk":
        link=pythoncom.CoCreateInstance(shell.CLSID_ShellLink,None,pythoncom.CLSCTX_INPROC_SERVER,shell.IID_IShellLink)
        link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(file))
        target=Path(os.path.expandvars(link.GetPath(0)[0]))
        args=link.GetArguments().strip()
        if not target.is_file():
            pidl=link.GetIDList()
            identity=shell.SHGetNameFromIDList(pidl,shellcon.SIGDN_DESKTOPABSOLUTEPARSING) if pidl else ""
            if "!" in identity: return packaged(identity.split("\\")[-1],title)
        if target.name.lower()=="explorer.exe" and "shell:appsfolder\\" in args.lower():
            return packaged(args.strip('"').split("\\")[-1],title)
        if target.name.lower()=="cmd.exe":
            match=re.fullmatch(r'/[ck]\s+(?:"([^"]+)"|([\w.\\:-]+))',args,re.I)
            command=(match.group(1) or match.group(2)) if match else ""
            expanded=shutil.which(command) if command else None
            if not expanded and command and Path(command).name==command:
                local=Path.home()/".local"/"bin"/(command if command.lower().endswith(".exe") else command+".exe")
                expanded=str(local) if local.is_file() else None
            if not expanded: raise ValueError("这是命令启动器。请拖入实际联网程序的 .exe。")
            target=Path(expanded)
        if target.name.lower()=="update.exe":
            match=re.search(r'--processStart(?:=|\s+)(?:"([^"]+)"|(\S+))',args,re.I)
            if match:
                name=Path(match.group(1) or match.group(2)).name
                if not re.fullmatch(r'[^,*?()]+\.exe',name,re.I): raise ValueError("请拖入应用的 .exe。")
                pattern=str(target.parent/"app-*"/name)
                return {"name":title,"match":"PROCESS-PATH-WILDCARD,"+pattern,"detail":pattern}
            raise ValueError("这是更新程序的快捷方式，请拖入应用的 .exe。")
    if target.suffix.lower()!=".exe" or not target.is_file():
        raise ValueError("请拖入 Windows 应用的 .exe 或指向应用的 .lnk 快捷方式。")
    if target.name.lower() in {"explorer.exe","cmd.exe","powershell.exe","pwsh.exe","wscript.exe","cscript.exe","rundll32.exe"} and args:
        raise ValueError("这是共享启动器。请拖入实际联网程序的 .exe。")
    target=target.resolve()
    text=str(target)
    if any(ch in text for ch in ",()"):
        # Logical rule delimiters cannot occur literally; match by a path regex with hex escapes.
        import re as regexp
        escaped="".join("\\x%02x"%ord(c) if c in ",()" else regexp.escape(c) for c in text)
        return {"name":title,"match":"PROCESS-PATH-REGEX,(?i)^"+escaped+"$","detail":text}
    if target.name.lower() in {"deepseek harness.exe","workbuddy.exe"} and target.parent.name.lower() in {"deepseek harness","workbuddy"}:
        return {"name":title,"match":"PROCESS-PATH-WILDCARD,"+str(target.parent/"*"),"detail":str(target.parent)}
    # Versioned WindowsApps paths should keep working after a store update.
    for folder in target.parents:
        if folder.parent.name.lower()=="windowsapps":
            m=re.fullmatch(r"(.+?)_\d+(?:\.\d+){3}_[^_]+_[^_]*_([a-z0-9]+)",folder.name,re.I)
            if m:
                pattern=str(folder.parent / (m[1]+"_*__"+m[2]) / "*")
                return {"name":title,"match":"PROCESS-PATH-WILDCARD,"+pattern,"detail":pattern,"install_dir":str(folder)}
    return {"name":title,"match":"PROCESS-PATH,"+text,"detail":text}
