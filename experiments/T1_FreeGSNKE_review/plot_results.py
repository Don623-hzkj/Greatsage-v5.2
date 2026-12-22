"""Read the saved T1 diagnostics and static summaries. No solver reruns."""
import csv
import json
import sys
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

OUT = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]) if len(sys.argv)>1 else OUT.parents[2]/"FreeGSNKE"
PILOT = ROOT/"outputs/t1_diag/T1P_037"
font = Path("/System/Library/Fonts/STHeiti Light.ttc")
if font.exists():
    plt.rcParams["font.family"] = FontProperties(fname=font).get_name()
plt.rcParams.update({"axes.spines.top":False,"axes.spines.right":False,
    "axes.unicode_minus":False,"font.size":11,"axes.titlesize":14,"axes.titlelocation":"left",
    "axes.labelcolor":"#394b54","text.color":"#1e333e","savefig.facecolor":"white"})
d = np.load(PILOT/"sequences.npz",allow_pickle=False)
layout = json.loads((PILOT/"layout.json").read_text())
t = d["times"]*1000
teal,orange,grey = "#007e80","#bd602a","#647785"

def save(fig,name):
    fig.savefig(OUT/(name+".png"),dpi=180,bbox_inches="tight")
    plt.close(fig)

def title(ax,s):
    ax.set_title(s,pad=10)

fig, axs = plt.subplots(2,2,figsize=(13.4,8.1),layout="constrained",width_ratios=[1,1.5])
fig.suptitle("T1P_037   |   磁信号的变化集中在最后三个采样时刻",fontsize=21)
rows=[]
for i,(key,group,scale,unit,kind) in enumerate([
        ("pickup","pickups",1e6,"μT","磁探针"),("floop","flux_loops",1e3,"mWb/rad","磁通环")]):
    a=d[key]
    assert np.isfinite(a).all() and len(a)==len(t)
    delta=(a-a[0])*scale
    names=[v["name"] for v in layout[group]]
    peak=np.ptp(a,axis=0)
    j=int(peak.argmax())
    ax=axs[i,0]
    ax.axvspan(60,72,color="#f8ecd8",zorder=-1)
    ax.plot(t,delta,color="#aebec3",lw=.8)
    ax.plot(t,delta[:,j],".-",color=teal if i==0 else orange,lw=2,label=names[j])
    ax.legend(frameon=False); ax.set(xlabel="时间 (ms)",ylabel=f"相对首帧的变化 ({unit})")
    title(ax,f"{'A' if i==0 else 'C'}  {kind} · 全时窗")
    ax=axs[i,1]
    vmax=np.abs(delta).max()
    im=ax.imshow(delta[-4:].T,extent=(58,74,len(names)-.5,-.5),cmap="RdBu_r",
        aspect="auto",vmin=-vmax,vmax=vmax,interpolation="nearest")
    ax.set_xticks(t[-4:]);ax.set_yticks(np.arange(0,len(names),3 if i==0 else 1))
    ax.set(xlabel="采样时刻 (ms)",ylabel="通道编号")
    title(ax,f"{'B' if i==0 else 'D'}  {len(names)} 个通道 · 驱动段局部放大")
    fig.colorbar(im,ax=ax,label=f"相对首帧 ({unit})",shrink=.88)
    for k,name in enumerate(names):
        rows.append([name,unit,float(a[0,k]*scale),float(peak[k]*scale),float(delta[-1,k])])
save(fig,"01_signals")
with (OUT/"channels.csv").open("w",newline="") as f:
    w=csv.writer(f);w.writerow(["channel","unit","first_value","peak_to_peak","last_minus_first"]);w.writerows(rows)

fig,axs=plt.subplots(1,3,figsize=(14.6,5.3),layout="constrained",width_ratios=[1.1,1.1,1.1])
fig.suptitle("T1P_037   |   布局、逐帧收敛与磁轴读出",fontsize=20)
ax=axs[0]; p=d["pickup_pos"]; loops=d["floop_pos"]; n=d["pickup_normals"]
ax.quiver(*p.T,*n.T,angles="xy",scale_units="xy",scale=4.8,color=teal,width=.006)
ax.scatter(*p.T,s=18,c=teal,label="磁探针及法向")
ax.scatter(*loops.T,s=48,marker="s",facecolors="none",edgecolors=orange,label="磁通环")
ax.scatter(*d["axis"][0],marker="x",c=grey,s=42,label="首帧磁轴读数")
for pos,label,offset in [(p[20],"P20",(5,3)),(loops[4],"F04",(5,0)),(loops[0],"F00 / F07",(5,4))]:
    ax.annotate(label,pos,xytext=offset,textcoords="offset points",fontsize=9)
ax.legend(fontsize=9,frameon=False);ax.set(aspect="equal",xlabel="R (m)",ylabel="Z (m)")
title(ax,"A  探头安装位置")
ax=axs[1];ax.plot(t,d["residual"]*1e8,"o-",color=teal,ms=4);ax.axhline(10,color=orange,ls="--",label="目标阈值");ax.legend(frameon=False)
ax.set(xlabel="时间 (ms)",ylabel="求解器 relative_change (×1e−8)",ylim=(0,11))
title(ax,"B  19 帧残差均低于阈值")
ax=axs[2]
for j,c,nm in [(0,teal,"R"),(1,orange,"Z")]:
    ax.plot(t,(d["axis_t1"][:,j]-d["axis_t1"][0,j])*1000,".-",c=c,label=f"T1 参考 Δ{nm}")
ax.axhline(0,c=grey,ls="--",label="导出磁轴 ΔR、ΔZ");ax.legend(frameon=False,fontsize=9)
ax.set(xlabel="时间 (ms)",ylabel="相对首帧的位移 (mm)")
title(ax,"C  导出磁轴重复首帧")
save(fig,"02_geometry")
records={x["machine_id"][-3:]:x for x in [json.loads(f.read_text()) for f in (ROOT/"outputs/t1").glob("*_repro2.json")]}
ids=sorted(set(records)|{"044","098"})
fig,ax=plt.subplots(figsize=(10,5.5),layout="constrained")
for i,id_ in enumerate(ids):
    if id_ not in records:
        ax.text(.3,i,"无静态结果文件",va="center",color=grey);continue
    x=records[id_];err=100*x["rel_l2"];res=x["residual"]
    color=grey if not np.isfinite(res) else teal if res<1e-8 else orange
    ax.barh(i,err,color=color,height=.58)
    label=f"{err:.1f}%   ·   "+("残差缺失" if not np.isfinite(res) else f"残差 {res:.1e}")
    ax.text(err+.35,i,label,va="center",fontsize=10)
ax.set(yticks=np.arange(len(ids)),yticklabels=["T1P_"+s for s in ids],xlim=(0,43),
       xlabel="各自缩放至 [0, 1] 后的全网格 ψ 均方根差 (%)")
ax.set_ylim(len(ids)-.5,-.5);ax.grid(axis="x",alpha=.15);ax.set_axisbelow(True)
ax.set_title("10 台虚拟装置的静态对照  |  3 台留下了满足 1e−8 阈值的残差",fontsize=17)
save(fig,"03_static")
