"""Build a fictional dry run, never a real PS/PLC study or trace."""
import argparse
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"skills/process-simulate-workflow/scripts"))
import motion
import orders
import signals
from common import dump, read_json, save_table

FAULTS = ["missing","address","stuck","mismatch","jump","owner","drift","slip","gap","extra"]


def design():
    return dict(operation="LAB_cycle", duration_s=4, step_s=.2, event_s=.025, tol_mm=.2, tol_deg=.3,
                tracks=[dict(name="Sleeve",max_mm_s=150,max_deg_s=90,
                    bounds_mm=[[-10,-10,0],[200,10,120]],
                    targets=[[0,0,0,20],[2,90,0,60],[3,180,0,20]],
                    spans=[dict(until_s=1,mode="park",at_mm=[0,0,20]),
                           dict(until_s=3,mode="held",parent="Jaw",offset_mm=[0,0,-20]),
                           dict(until_s=4,mode="park",at_mm=[180,0,20])])],
                gaps=[dict(a="Jaw",b="Fence",min_mm=12)])


def make(folder, faults=()):
    info=read_json(HERE/"brief.json")
    info["motion"]=design()
    job=orders.new(folder,info)
    e=folder/"evidence"
    d=folder/"delivery"
    names=["Tray","Gripped","AtBox"]
    pts, ps, plc, probes=[],[],[],[]
    for i,name in enumerate(names):
        pid=f"B{i+1}"
        loc=f"I12.{i}"
        det="Sense_"+name
        pts.append([pid, "图 A 第 1 页", det,name,"%"+loc,"Bool","010"])
        ps.extend([[det,"Bool","","False","Local"],[name,"Bool",loc,"True","Input"]])
        plc.append([name,"Bool","%"+loc])
        for j,value in enumerate([0,1,0]):
            v=0 if "stuck" in faults and i==1 else value
            controller=0 if "mismatch" in faults and i==2 else v
            probes.append([pid, i+j/4,v,v,controller])
    if "missing" in faults:
        pts.pop()
        probes=probes[:-3]
    if "address" in faults:
        ps[0][2:4]=["I","True"]
    for name,header,rows in [("points",signals.POINTS,pts),("ps",signals.SIGNALS,ps),
                             ("plc",signals.TAGS,plc),("probes",signals.PROBES,probes)]:
        save_table(e/(name+".csv"),header,rows)
    poses,gaps=[],[]
    axes=[1,0,0,0,1,0]
    for t in motion.plan(info["motion"])[0]:
        x=min(180,max(0,90*(t-1)))
        z=20+40*max(0,1-abs(t-2))
        owner="Jaw" if 1<=t<3 else ""
        if "jump" in faults and t==1.4:
            z+=500
        if "drift" in faults and t==3.6:
            x-=2
        if "owner" in faults and t==2.2:
            owner="Frame"
        world=[x,0,z]+axes
        local=[0,0,-18 if "slip" in faults and t==1.8 else -20]+axes if owner else world
        poses.append([t,"Sleeve",owner]+world+local)
        gaps.append([t,"Jaw","Fence",2 if "gap" in faults and t==2.4 else 60])
    save_table(e/"poses.csv",motion.POSE,poses)
    save_table(e/"gaps.csv",motion.GAPS,gaps)
    note="【虚构演练】仅用于检查器测试。不存在真实控制器、PS 工程或客户授权。\n"
    (d/"操作说明.txt").write_text(note+"打开测量摘要，核对 3 行输入。",encoding="utf-8")
    save_table(d/"测量摘要.csv","point symbol address",[[p[0],p[3],p[4]] for p in pts])
    if "extra" in faults:
        (d/"未约定文件.txt").write_text(note,encoding="utf-8")
    (e/"虚构记录.txt").write_text(note,encoding="utf-8")
    save_table(folder/"review.csv", orders.REVIEW,
               [[k,desc,"PASS","虚构记录.txt","只模拟表格填报，未连接任何软件"] for k,desc in orders.gates(job).items()])
    return job


if __name__=="__main__":
    p=argparse.ArgumentParser(description="练习接单与复测，数据全部虚构")
    p.add_argument("folder",type=Path)
    p.add_argument("--fault",nargs="+",choices=FAULTS,default=[])
    a=p.parse_args()
    make(a.folder,a.fault)
    print("已建立虚构演练",a.folder.resolve(),"注入故障",a.fault)
