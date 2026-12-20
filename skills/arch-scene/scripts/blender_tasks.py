"""Blender-only worker. Use scene.py. No add-ons, no changes written to the supplied .blend."""
import array
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
import time
from collections import Counter, defaultdict
import bpy

def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

def save(p,obj):
    p=Path(p)
    tmp=p.with_suffix(p.suffix+".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
    os.replace(tmp,p)

def digest(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for buf in iter(lambda:f.read(1048576),b""):
            h.update(buf)
    return h.hexdigest()

def devices(scene,choice):
    pref=bpy.context.preferences.addons["cycles"].preferences
    attempts=["OPTIX","CUDA","HIP","METAL","ONEAPI"] if choice=="AUTO" else [choice]
    if choice!="CPU":
        for mode in attempts:
            try:
                pref.compute_device_type=mode
                pref.refresh_devices()
            except (TypeError,ValueError,RuntimeError):
                continue
            found=[d for d in pref.devices if d.type==mode]
            if found:
                for d in pref.devices:
                    d.use=(d==found[0])
                scene.cycles.device="GPU"
                return mode+" / "+found[0].name
        if choice!="AUTO":
            raise RuntimeError("设备不可用 "+choice+"，改用 --device AUTO 或 CPU")
    scene.cycles.device="CPU"
    return "CPU"

def mesh_signature(me):
    # Coordinates and topology only. Material/UV differences still require human review.
    h=hashlib.blake2b(digest_size=16)
    for seq,attr,n,typ in [(me.vertices,"co",3,"f"),(me.loops,"vertex_index",1,"i"),
                           (me.polygons,"loop_total",1,"i")]:
        buf=array.array(typ,[0])*(n*len(seq))
        seq.foreach_get(attr,buf)
        h.update(buf)
    return h.hexdigest()

def audit(scene,path):
    errors=[]
    warn=[]
    linked=[]
    builtin_brushes=[]
    library_paths={str(Path(bpy.path.abspath(lib.filepath)).resolve()) for lib in bpy.data.libraries}
    brush_dir=Path(bpy.utils.system_resource("DATAFILES",path="assets/brushes"))
    unknown=[]
    for s in sorted(set(bpy.utils.blend_paths(absolute=True,packed=False,local=False))):
        if not s or s.startswith("<"):
            continue
        p=Path(s)
        if (p.name.startswith("essentials_brushes-") and p.suffix==".blend"
                and p.parent.parts[-3:]==("datafiles","assets","brushes")
                and (brush_dir/p.name).is_file() and str(p.resolve()) not in library_paths):
            builtin_brushes.append(p.name)
            continue
        if "<UDIM>" in s or "####" in s or "<UVTILE>" in s:
            unknown.append(s)
        elif not p.exists():
            errors.append("外部依赖缺失 "+s)
        elif p.is_file():
            stat=p.stat()
            linked.append([s,stat.st_size,stat.st_mtime_ns])
        else:
            unknown.append(s)
    if unknown:
        warn.append("有序列、分块贴图或目录依赖，须核对所有帧与缓存")
    objs=list(scene.objects)
    placed=[o for o in objs if o.type=="MESH" and o.data]
    unique={o.data for o in placed}
    geom=defaultdict(list)
    skipped=0
    for me in sorted(unique,key=lambda m:m.name_full):
        if len(me.loops)>6000000:
            skipped+=1
            continue
        geom[mesh_signature(me)].append(me.name_full)
    dup=[g for g in geom.values() if len(g)>1]
    if dup:
        warn.append(f"{len(dup)} 组几何相同的独立网格，先比对材质和 UV 再决定链接")
    if skipped:
        warn.append(f"{skipped} 个超大网格跳过几何指纹以限制内存")
    mods=[]
    sims=[]
    for o in objs:
        if o.type=="MESH" and not o.data:
            errors.append("网格数据丢失 "+o.name)
        if not all(math.isfinite(t) for row in o.matrix_world for t in row):
            errors.append("变换含非有限数 "+o.name)
        for m in o.modifiers:
            if not m.show_render:
                continue
            if (m.type in {"SUBSURF","MULTIRES"} and m.render_levels>=3) or m.type in {
                    "REMESH","NODES","VOLUME_TO_MESH","FLUID","OCEAN","BOOLEAN","PARTICLE_SYSTEM"}:
                mods.append([o.name,m.name,m.type])
            if m.type in {"CLOTH","SOFT_BODY","FLUID","DYNAMIC_PAINT","PARTICLE_SYSTEM"}:
                pc=getattr(m,"point_cache",None)
                if m.type=="PARTICLE_SYSTEM":
                    pc=getattr(getattr(m,"particle_system",None),"point_cache",None)
                if not getattr(pc,"is_baked",False):
                    sims.append([o.name,m.type])
    if scene.rigidbody_world and not scene.rigidbody_world.point_cache.is_baked:
        sims.append(["Scene","RIGID_BODY"])
    if mods:
        warn.append(f"{len(mods)} 处修改器需核实求值开销，基础面数未含其增量")
    if sims:
        warn.append(f"{len(sims)} 处模拟缓存未烘焙或状态未知，分帧前复核")
    cams=[o.name for o in objs if o.type=="CAMERA"]
    if not scene.camera:
        warn.append("场景未设置活动相机")
    images=[]
    tex=0
    for im in bpy.data.images:
        if im.type in {"RENDER_RESULT","COMPOSITING"} or im.source=="VIEWER":
            continue
        w,h=im.size
        images.append([im.name,w,h])
        if max(w,h)>4096:
            warn.append(f"大贴图 {im.name} {w}×{h}，按屏占比复核")
        tex+=w*h*4*(4 if im.is_float else 1)
    unused=[x.name for group in (bpy.data.materials,bpy.data.meshes,bpy.data.images)
            for x in group if x.users==0 and not x.use_fake_user and getattr(x,"source","")!="VIEWER"]
    trans=Counter(o.data for o in placed)
    r=scene.render
    return {"scene":scene.name,"objects":len(objs),"types":dict(Counter(o.type for o in objs)),
            "meshes":len(unique),"unique_faces":sum(len(m.polygons) for m in unique),
            "placed_faces":sum(len(o.data.polygons) for o in placed),
            "shared_placements":len(placed)-len(unique),
            "shared_meshes":sum(v>1 for v in trans.values()),
            "collection_instances":sum(o.instance_type=="COLLECTION" for o in objs),
            "face_note":"活动场景基础多边形，含隐藏物体。不展开修改器、集合实例、粒子和几何节点。",
            "similar_geometry":dup,"skipped_meshes":skipped,"textures":images,
            "texture_MiB_est":round(tex/1048576,2),"costly_modifiers":mods,
            "unconfirmed_simulations":sims,"unused_candidates":unused,"external_files":linked,
            "builtin_brushes":builtin_brushes,"manual_dependencies":unknown,"cameras":cams,"active_camera":scene.camera.name if scene.camera else None,
            "range":[scene.frame_start,scene.frame_end],"fps":r.fps/r.fps_base,
            "resolution":[r.resolution_x,r.resolution_y],"blend_MiB":round(path.stat().st_size/1048576,3),
            "errors":errors,"warnings":warn}

def load_blend(path):
    t=time.perf_counter()
    bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=False,use_scripts=False)
    return bpy.context.scene,round(time.perf_counter()-t,3)

def configure(s,settings,job):
    preset=settings["preset"]
    r=s.render
    r.threads_mode="FIXED"
    r.threads=job["machine"]["cpu_thread_budget"]
    r.resolution_y=round(r.resolution_y*settings["width"]/r.resolution_x)
    r.resolution_x=settings["width"]
    r.resolution_percentage=100
    r.use_file_extension=True
    r.use_overwrite=True
    r.use_placeholder=False
    r.use_border=False
    r.use_crop_to_border=False
    r.use_sequencer=False
    r.use_multiview=False
    if s.use_nodes and s.node_tree:
        for node in s.node_tree.nodes:
            if node.type=="OUTPUT_FILE":
                node.mute=True
    if settings.get("roi"):
        l,t,right,b=settings["roi"]
        r.use_border=True
        r.use_crop_to_border=True
        r.border_min_x=l
        r.border_max_x=right
        r.border_min_y=1-b
        r.border_max_y=1-t
    if preset=="draft":
        r.engine="BLENDER_WORKBENCH"
        s.display.shading.light="STUDIO"
        s.display.shading.color_type="MATERIAL"
        s.display.shading.show_cavity=True
        s.display.render_aa="FXAA"
        s.view_settings.view_transform="Standard"
        backend="Workbench"
    else:
        r.engine="CYCLES"
        backend=devices(s,job["device"])
        c=s.cycles
        c.samples=settings["samples"] or {"look":16,"proof":64,"final":128}[preset]
        c.use_adaptive_sampling=True
        c.adaptive_min_samples=min(24,max(1,c.samples//2)) if c.samples<24 else 24
        c.adaptive_threshold=.01
        c.max_bounces=8
        c.use_denoising=True
        c.denoising_input_passes="RGB_ALBEDO_NORMAL"
        c.use_animated_seed=False
        s.view_settings.view_transform="AgX"
    img=r.image_settings
    if preset in ("proof","final"):
        img.file_format="OPEN_EXR"
        img.color_mode="RGBA"
        img.color_depth="16"
        img.exr_codec="ZIP"
    else:
        img.file_format="PNG"
        img.color_mode="RGBA" if r.film_transparent else "RGB"
        img.color_depth="8"
    return backend

def render_one(s,output):
    r=s.render
    r.filepath=str(output)
    t=time.perf_counter()
    if "FINISHED" not in bpy.ops.render.render(write_still=True):
        raise RuntimeError("渲染取消")
    elapsed=time.perf_counter()-t
    if not output.is_file() or output.stat().st_size<32:
        raise ValueError("渲染输出无效")
    image=bpy.data.images.load(str(output),check_existing=False)
    size=list(image.size)
    bpy.data.images.remove(image)
    if min(size)<=0 or (not r.use_border and size!=[r.resolution_x,r.resolution_y]):
        raise ValueError("回读图像尺寸异常 "+str(size))
    return {"seconds":round(elapsed,4),"bytes":output.stat().st_size,
            "size":size,"sha256":digest(output)}

def work(job):
    info={"blender":bpy.app.version_string,"action":job["action"]}
    if job["action"]=="init":
        stem=Path(job["smoke"])
        stem.mkdir(exist_ok=False,parents=True)
        s=bpy.context.scene
        s.render.resolution_x=320
        s.render.resolution_y=180
        s.render.filepath="//自检.png"
        path=stem/"自检.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(path))
        s,info["load_seconds"]=load_blend(path)
        info["backend"]=configure(s,{"preset":"look","width":320,"samples":4},job)
        info["image"]=str(stem/"自检.png")
        info["sample"]=render_one(s,Path(info["image"]))
        return info
    path=Path(job["blend"])
    s,info["load_seconds"]=load_blend(path)
    info["audit"]=a=audit(s,path)
    if job["action"]=="check" or a["errors"]:
        return info
    cfg=job["settings"]
    cam=cfg["camera"]
    if (cam and cam not in a["cameras"]) or (not cam and not s.camera):
        a["errors"].append("未指定有效的相机，可选 "+str(a["cameras"]))
        return info
    info["backend"]=configure(s,cfg,job)
    batch=read(job["manifest"])
    deps=[bpy.app.version_string,info["backend"],a["external_files"]]
    if batch.get("dependencies",deps)!=deps:
        a["errors"].append("Blender 版本、设备或外部依赖发生变化，另建批次")
        return info
    batch["dependencies"]=deps
    out=Path(job["output"])
    ext="exr" if cfg["preset"] in {"proof","final"} else "png"
    c=s.cycles
    info["actual"]={"engine":s.render.engine,"format":s.render.image_settings.file_format,
                    "color_depth":s.render.image_settings.color_depth,"fps":a["fps"],
                    "view":s.view_settings.view_transform,"seed":c.seed,
                    "samples":c.samples if s.render.engine=="CYCLES" else None,
                    "resolution":[s.render.resolution_x,s.render.resolution_y],"roi":cfg["roi"]}
    info["frames"]={}
    for n in job["frames"]:
        if shutil.disk_usage(out).free/1073741824<=job["machine"]["disk_reserve_GiB"]:
            raise RuntimeError("空间到预留线，已保存完成帧")
        s.frame_set(n)
        if cam:
            s.camera=s.objects[cam]
        final=out/f"{n:06d}.{ext}"
        temp=out/f".{n:06d}.rendering.{ext}"
        if final.exists() and str(n) not in batch["done"]:
            raise RuntimeError("发现未登记的同名帧，另建批次或先核对 "+str(final))
        rec=render_one(s,temp)
        if final.exists():
            backup=final.with_name(final.name+f".bak.{time.time_ns()}")
            final.rename(backup)
            print("回滚命令 Copy-Item -LiteralPath",repr(str(backup)),"-Destination",repr(str(final)),"-Force")
        os.replace(temp,final)
        rec["camera"]=s.camera.name
        batch["done"][str(n)]=rec
        info["frames"][str(n)]=rec
        save(job["manifest"],batch)
    return info

job=read(sys.argv[sys.argv.index("--")+1])
save(job["result"],work(job))
