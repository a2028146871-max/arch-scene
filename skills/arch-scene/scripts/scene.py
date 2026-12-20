"""Local project, Blender process, audit history and resumable renders. Python 3.10+, stdlib."""
import argparse
import ctypes
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess as sp
import sys
import tempfile
import time
import struct
from contextlib import contextmanager

HERE = Path(__file__).resolve().parent
GIB = 1024 ** 3
PRESETS = {"draft": (960, "png"), "look": (1280, "png"),
           "proof": (1920, "exr"), "final": (3840, "exr")}
FOLDERS = ["00_简报", "01_原始资料", "02_资产", "03_工程", "04_预览", "05_成片",
           "06_报告", "07_源码", "08_缓存", "09_后期与声音"]

def read(path, default=None):
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8-sig"))
    return default

def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix+".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    os.replace(temp, path)

def fingerprint(file):
    h = hashlib.sha256()
    with file.open("rb") as f:
        for buf in iter(lambda: f.read(1048576), b""):
            h.update(buf)
    return h.hexdigest()

def locate(requested, config):
    local = read(HERE.parent / "local.json", {})
    order = [requested, os.getenv("ARCH_BLENDER"), config.get("blender"),
             local.get("blender"), shutil.which("blender")]
    if requested and not Path(requested).is_file():
        raise ValueError(f"指定的 Blender 不存在 {requested}")
    if os.name == "nt":
        order += sorted(Path(os.getenv("ProgramFiles","C:/Program Files")).glob(
            "Blender Foundation/Blender */blender.exe"), reverse=True)
    else:
        order += ["/Applications/Blender.app/Contents/MacOS/Blender"]
    for candidate in order:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    raise ValueError("找不到 Blender。可加 --blender 指定可执行文件，或设置 ARCH_BLENDER。")

def ram():
    if os.name == "nt":
        m = (ctypes.c_ulonglong * 8)()
        m[0] = ctypes.sizeof(m)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return round(m[1]/GIB, 2), round(m[2]/GIB, 2)
    if Path("/proc/meminfo").exists():
        d = dict(re.findall(r"(\w+):\s*(\d+)", Path("/proc/meminfo").read_text()))
        return tuple(round(int(d[k])/1048576, 2) for k in ("MemTotal","MemAvailable"))
    return None, None

def process_peak(p):
    if os.name != "nt":
        return None
    class Counters(ctypes.Structure):
        _fields_ = [("cb",ctypes.c_uint32),("faults",ctypes.c_uint32),("peak",ctypes.c_size_t),
                    ("other",ctypes.c_size_t*7)]
    buf = Counters()
    buf.cb = ctypes.sizeof(buf)
    if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(int(p._handle)),
            ctypes.byref(buf),buf.cb):
        return round(buf.peak / 1048576, 1)

def gpu():
    try:
        s = sp.check_output(["nvidia-smi","--query-gpu=name,memory.total,memory.free",
            "--format=csv,noheader,nounits"], timeout=4, stderr=sp.DEVNULL,
            creationflags=getattr(sp,"CREATE_NO_WINDOW",0)).decode("utf-8", "replace")
        model,total,free = s.splitlines()[0].rsplit(",",2)
        return {"name":model.strip(),"total_MiB":int(total),"free_MiB":int(free)}
    except (OSError, sp.SubprocessError, ValueError, IndexError):
        return {}

def environment(root):
    total, avail = ram()
    disk = round(shutil.disk_usage(root).free / GIB,2)
    n = os.cpu_count() or 2
    # Local planning margins, not targets imposed by the render engine.
    return {"logical_threads":n,"ram_GiB":total,"available_GiB":avail,
            "disk_free_GiB":disk,"gpu0":gpu(),"parallel_blender_jobs":1,
            "cpu_thread_budget":max(1,min(n//2, int((avail or 3)*4),16)),
            "disk_reserve_GiB":round(min(max(1,disk*.08),12),2),
            "low_memory":avail is not None and avail < min(4,(total or 8)*.18)}

@contextmanager
def job_lock():
    # One running job per user across projects, released by OS on crash.
    p = Path(tempfile.gettempdir())/"arch-scene-render.lock"
    with p.open("a+b") as f:
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise ValueError("已有一项 arch-scene 任务在运行。等待该任务结束后重试。") from e
        yield

def parse_frames(raw):
    out = set()
    for term in raw.split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?",term.strip())
        if not m:
            raise ValueError("帧号示例 1,12-16,24")
        start, end = int(m[1]), int(m[2] or m[1])
        if end < start or end > 1048574 or end-start > 100000:
            raise ValueError("帧范围无效或批次过大")
        out.update(range(start,end+1))
    return sorted(out)

def roi_arg(raw):
    roi = list(map(float, raw.split(",")))
    if len(roi)!=4 or not (0<=roi[0]<roi[2]<=1 and 0<=roi[1]<roi[3]<=1):
        raise ValueError("局部框使用左上为原点的 0–1 坐标，按 左,上,右,下 传入")
    return roi

def valid_image(file, record):
    if not record or not file.is_file() or file.stat().st_size!=record["bytes"]:
        return False
    with file.open("rb") as f:
        head = f.read(24)
        if file.suffix==".png":
            if head[:8]!=b"\x89PNG\r\n\x1a\n" or struct.unpack(">II",head[16:24])!=tuple(record["size"]):
                return False
            f.seek(-12,2)
            if f.read()!=b"\x00\x00\x00\x00IEND\xaeB\x60\x82":
                return False
        elif head[:4]!=b"v/1\x01":
            return False
    return fingerprint(file)==record["sha256"]

def frame_path(folder, n, ext):
    return folder/f"{n:06d}.{ext}"

def missing(folder, manifest, frames):
    ext = PRESETS[manifest["settings"]["preset"]][1]
    return [n for n in frames if not valid_image(frame_path(folder,n,ext),
            manifest.get("done",{}).get(str(n)))]

def estimate(manifest, frames):
    rec = list(manifest.get("done",{}).values())
    if not rec:
        return {"note":"暂无同设置的完整样帧，不能外推。"}
    times = [r["seconds"] for r in rec]
    sizes = [r["bytes"] for r in rec]
    return {"sample_count":len(rec),"target_frames":frames,
        "seconds_median":round(statistics.median(times),3),
        "hours_at_median":round(statistics.median(times)*frames/3600,4),
        "hours_at_slowest_test":round(max(times)*frames/3600,4),
        "disk_GiB_at_max_frame":round(max(sizes)*frames/GIB,4),
        "note":"按相同工程、画幅和采样的已完成帧外推。另计排队、载入、缓存和后期空间。局部框只能估同区域。"}

def run_blender(exe, job, base):
    spec = base.with_suffix(".json")
    log = base.with_suffix(".log")
    result = base.with_suffix(".result.json")
    job["result"] = str(result)
    save(spec,job)
    cmd = [exe,"--background","--factory-startup","--disable-autoexec",
           "--python-exit-code","7","--python",str(HERE/"blender_tasks.py"),"--",str(spec)]
    start = time.perf_counter()
    gpu0 = job["machine"]["gpu0"]
    low = gpu0.get("free_MiB")
    minram = job["machine"]["available_GiB"]
    peak = None
    with log.open("wb") as f:
        p = sp.Popen(cmd, stdout=f, stderr=sp.STDOUT, creationflags=getattr(sp,"CREATE_NO_WINDOW",0))
        try:
            while p.poll() is None:
                peak = process_peak(p) or peak
                avail = ram()[1]
                if avail is not None:
                    minram = min(avail,minram or avail)
                if gpu0:
                    free = gpu().get("free_MiB")
                    if free is not None:
                        low = min(low,free)
                try:
                    p.wait(timeout=.72)
                except sp.TimeoutExpired:
                    pass
            peak = process_peak(p) or peak
        except BaseException:
            if p.poll() is None:
                p.terminate()
                p.wait()
            raise
    wall = time.perf_counter()-start
    if p.returncode!=0 or not result.is_file():
        tail = log.read_text(encoding="utf-8",errors="replace")[-900:]
        raise ValueError(f"Blender 失败，保留已完成帧。日志 {log}\n{tail}")
    res = read(result)
    res.update({"process_seconds":round(wall,3),"peak_working_set_MiB":peak,
                "system_min_available_GiB_sampled":minram,"gpu0_min_free_MiB_sampled":low,
                "gpu0_used_MiB_sampled":gpu0["total_MiB"]-low if gpu0 else None,
                "machine":job["machine"]})
    save(result,res)
    return res

def init(root, exe, device):
    for sub in FOLDERS:
        (root/sub).mkdir(parents=True,exist_ok=True)
    defaults = {"blender":exe,"device":device or "AUTO","blend":"03_工程/主场景.blend"}
    for f,source in [(root/"AGENTS.md","project.md"),
                     (root/FOLDERS[0]/"创作简报.md","brief.md"),
                     (root/FOLDERS[0]/"资料来源.md","sources.md")]:
        if not f.exists():
            shutil.copyfile(HERE.parent/"references"/source, f)
    if not (root/"project.json").exists():
        save(root/"project.json",defaults)
    return read(root/"project.json")

def batch_path(root, name):
    if not re.fullmatch(r"[\w-]{1,64}", name):
        raise ValueError("批次名仅用中英文、数字、下划线、短横线，最长 64 字")
    return root/"06_报告"/"批次"/(name+".json")

def audit_history(root,res,base,blend):
    report=root/"06_报告"
    if "audit" not in res:
        return
    audit=res["audit"]
    low=res.get("system_min_available_GiB_sampled")
    if low is not None and low<.5:
        audit["warnings"].append(f"系统内存余量曾低至 {low} GiB。高开销批次先等待余量恢复或改为局部测试")
    if res.get("gpu0_min_free_MiB_sampled") is not None and res["gpu0_min_free_MiB_sampled"]<512:
        audit["warnings"].append("首卡显存余量曾低于 512 MiB，批量前复测复杂帧")
    res["source_blend"]=str(blend)
    smoke=blend.is_relative_to((report/"自检").resolve())
    before={} if smoke else read(report/"上次检查.json",{}).get("audit",{})
    delta={}
    for k in ("objects","meshes","unique_faces","placed_faces","blend_MiB","texture_MiB_est"):
        if k in before:
            delta[k]=round(audit[k]-before[k],2)
            if before[k]>0 and delta[k]/before[k]>.35 and delta[k]>1:
                audit["warnings"].append(f"{k} 比上次增幅超过 35%，核实变更范围")
    res["delta_vs_previous"]=delta
    save(base.with_suffix(".result.json"),res)
    if not smoke and not audit["errors"]:
        save(report/"上次检查.json",res)

def main(a):
    root=Path(a.project).resolve()
    if a.action=="init":
        root.mkdir(exist_ok=True,parents=True)
    elif not root.is_dir():
        raise ValueError("找不到工程目录")
    cfg=read(root/"project.json",{})
    if a.action in {"missing","estimate"}:
        if not a.batch:
            raise ValueError("指定 --batch 批次名")
        manifest=read(batch_path(root,a.batch))
        if not manifest:
            raise ValueError("批次尚未建立")
        wanted=parse_frames(a.frames) if a.frames else manifest["planned"]
        folder=root/manifest["folder"]
        need=missing(folder,manifest,wanted)
        ok={k:v for k,v in manifest["done"].items() if valid_image(
            frame_path(folder,int(k),PRESETS[manifest["settings"]["preset"]][1]),v)}
        print(json.dumps({"batch":a.batch,"checked":len(wanted),"missing_or_damaged":need,
                          "measured_peak_working_set_MiB":manifest.get("max_working_set_MiB"),
                          "estimate":estimate(dict(manifest,done=ok),a.count or len(wanted))},ensure_ascii=False,indent=2))
        return int(a.action=="missing" and bool(need))*3
    exe=locate(a.blender,cfg)
    if a.action=="init":
        cfg=init(root,exe,a.device)
    elif not cfg:
        raise ValueError("请先 init，已有同名工程和简报不会被覆盖")
    host=environment(root)
    if host["disk_free_GiB"]<=host["disk_reserve_GiB"]:
        raise ValueError("磁盘可用空间已接近预留量")
    if host["low_memory"]:
        print("当前可用物理内存较少，限制线程、串行执行。重任务请先实测。")
    stamp=dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    base=root/"06_报告"/"运行"/f"{stamp}-{a.action}"
    blend=(root/(a.blend or cfg.get("blend","03_工程/主场景.blend"))).resolve()
    device=a.device or cfg.get("device","AUTO")
    job={"action":a.action,"machine":host,"blend":str(blend),"device":device}
    if not base.resolve().is_relative_to(root):
        raise ValueError("报告目录应在项目内")
    if a.action=="init":
        job["smoke"]=str(root/"06_报告"/"自检"/stamp)
    elif not blend.is_file() or blend.suffix.lower()!=".blend":
        raise ValueError(f"未找到 .blend 工程 {blend}")
    if a.action=="render":
        if not a.batch:
            raise ValueError("渲染须指定 --batch 名称，续渲时沿用原名")
        requested=parse_frames(a.frames or "1")
        if len(requested)>12 and a.preset in ("proof","final") and not a.approved:
            raise ValueError("先做 1–12 帧试样及时间、空间估算。长批次经用户确认后才传 --approved。")
        if (a.width is not None and not 16<=a.width<=16384) or (a.samples is not None and not 1<=a.samples<=4096):
            raise ValueError("宽度 16–16384，采样 1–4096")
        if a.preset=="draft" and a.samples:
            raise ValueError("draft 用 Workbench，请省略 --samples")
        if a.preset=="draft" and a.roi:
            raise ValueError("局部框请用 look、proof 或 final")
        file=batch_path(root,a.batch)
        prev=read(file,{})
        folder=("04_预览" if a.preset in ("draft","look") else "05_成片")+"/"+a.batch
        settings={"blend_sha256":fingerprint(blend),"preset":a.preset,
                  "width":a.width or PRESETS[a.preset][0],"samples":a.samples,
                  "camera":a.camera,"roi":a.roi,"device":device,"blender":exe,
                  "worker":fingerprint(HERE/"blender_tasks.py")}
        if prev and (settings!=prev["settings"] or prev["folder"]!=folder):
            raise ValueError("工程或渲染参数已变更。请换新 --batch，保留旧帧。")
        manifest=prev or {"folder":folder,"settings":settings,"planned":[],"done":{}}
        manifest["planned"]=sorted(set(manifest["planned"])|set(requested))
        output=root/folder
        if not output.resolve().is_relative_to(root):
            raise ValueError("输出目录应在项目内")
        if not prev and output.exists() and any(output.iterdir()):
            raise ValueError("目标目录已有未登记文件，请换新 --batch")
        need=missing(output,manifest,requested)
        total=estimate(manifest,len(need))
        peak=manifest.get("max_working_set_MiB",0)
        available=host["available_GiB"]
        if len(need)>1 and peak and available is not None and available*1024<peak+512:
            raise ValueError(f"当前可用 {available} GiB，同批样帧工作集曾达 {peak} MiB。批量先留 512 MiB 余量，待内存恢复，或只测一帧。")
        if total.get("disk_GiB_at_max_frame",0)>host["disk_free_GiB"]-host["disk_reserve_GiB"]:
            raise ValueError("预计帧序列空间超出可用预算，请缩小批次")
        if len(need)>12 and not manifest["done"]:
            raise ValueError("请先在同一批次渲染代表帧以测算开销")
        output.mkdir(exist_ok=True,parents=True)
        save(file,manifest)
        job.update({"settings":settings,"manifest":str(file),"output":str(output),
                    "frames":need,"requested":requested})
    res=run_blender(exe,job,base)
    audit_history(root,res,base,blend)
    if a.action=="init":
        save(root/"06_报告"/"环境.json",res)
    if "audit" in res:
        d=res["audit"]
        print(f"物体 {d['objects']} / 独立网格 {d['meshes']} / 放置面数 {d['placed_faces']} / 共享网格放置 {d['shared_placements']}")
        for w in d["warnings"][:12]:
            print("核对",w)
        if d["errors"]:
            print("\n".join(d["errors"][:20]))
            print("报告",base.with_suffix(".result.json"))
            return 2
    print("设备",res.get("backend","体检未渲染"),"耗时",res["process_seconds"],"秒，工作集峰值 MiB",res["peak_working_set_MiB"])
    if a.action=="render":
        current=read(file)
        if need and res["peak_working_set_MiB"]:
            current["max_working_set_MiB"]=max(res["peak_working_set_MiB"],current.get("max_working_set_MiB",0))
            save(file,current)
        lost=missing(output,current,requested)
        print("新增",len(need),"有效",len(requested)-len(lost),"输出",output)
        if lost:
            raise ValueError(f"待补帧 {lost[:30]}")
    if a.action=="init":
        print("保存、重开与试渲通过",res["image"])
    print("报告",base.with_suffix(".result.json"))
    return 0

if __name__=="__main__":
    p=argparse.ArgumentParser(description="建模与渲染 · 工程、体检、分级渲染和补帧")
    p.add_argument("action",choices=["init","check","render","missing","estimate"])
    p.add_argument("project",help="项目根目录")
    p.add_argument("--blender",help="可执行文件路径")
    p.add_argument("--blend",help="相对项目根目录的 .blend 或绝对路径")
    p.add_argument("--device",choices=["AUTO","CPU","OPTIX","CUDA","HIP","METAL","ONEAPI"])
    p.add_argument("--batch",help="每个镜位和参数组合独立命名")
    p.add_argument("--frames",help="例如 1,12-15,24")
    p.add_argument("--count",type=int,help="估算目标总帧数")
    p.add_argument("--camera")
    p.add_argument("--preset",choices=PRESETS,default="look")
    p.add_argument("--width",type=int,help="按原工程比例调整尺寸")
    p.add_argument("--samples",type=int)
    p.add_argument("--roi",type=roi_arg,help="归一化左,上,右,下")
    p.add_argument("--approved",action="store_true",help="正式长渲已由用户明确确认")
    try:
        args=p.parse_args()
        if args.count is not None and args.count<=0:
            raise ValueError("总帧数须为正数")
        with job_lock():
            sys.exit(main(args))
    except (ValueError, OSError, KeyError) as exc:
        print("停止",exc,file=sys.stderr)
        sys.exit(2)
