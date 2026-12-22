"""Pack D6 archives & actual T1 geometry. Do not edit upstream files."""
from pathlib import Path
import argparse, hashlib, json
import numpy as np

here=Path(__file__).resolve().parent
group=(here.parents[3] if here.parents[1].name == "02_源码" else here.parents[2])
def pack(configs,sequences,out):
    devices=[]
    for folder in sorted(sequences.glob('T1P_*')):
        cfg=json.loads((configs/(folder.name+'.json')).read_text())
        assert cfg['machine_id']==folder.name
        cond=cfg['summary']['condition']
        # Geometry exports contain 21 snapshots vs 101 quality flags.
        # Keep only finite LCFS polygons as a sampled envelope, not instantaneous boundaries.
        boundaries=[x for x in cfg['lcfs'] if np.isfinite(x).all()]
        d=dict(id=folder.name,route=cfg['summary']['source_route'],ip=cond['Ip_A']/1000,
               windings=len(cfg['windings']),wall=cfg['limiter'],boundaries=boundaries,
               coils=[p for w in cfg['windings'] for p in w['sections']],
               passive=[p for v in cfg['passive'].values() for p in v],episodes=[])
        for i in range(3):
            f=folder/f'ep{i:02}'/'sequence.npz'
            with np.load(f,allow_pickle=False) as x:
                meta=json.loads(f.with_name('layout_meta.json').read_text())
                assert meta['device_id']==folder.name and meta['episode']==i
                assert meta['seed']==int(x['seed']) and meta['style']==str(x['style'])
                assert np.array_equal(x['frames'],np.arange(0,101,2))
                assert np.allclose(x['times'],x['frames']*.002,rtol=0,atol=1e-10)
                assert x['pickup'].shape==(51,len(x['probe_angle'])) and x['floop'].shape==(51,len(x['loop_RZ']))
                coords=np.vstack((x['probe_RZ'],x['loop_RZ']))
                a=x['probe_angle']
                sensors=[dict(r=r,z=z,angle=float(a[j]) if j<len(a) else None) for j,(r,z) in enumerate(coords)]
                values=np.hstack([x['pickup'],x['floop']]).T
                assert values.shape==(len(sensors),51)
                d['episodes'].append(dict(seed=str(int(x['seed'])),style=str(x['style']),sensors=sensors,
                    signals=values.tolist(),sha=hashlib.sha256(f.read_bytes()).hexdigest()))
        devices.append(d)
    assert len(devices)==10
    raw=json.dumps(devices,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    out.write_text(raw)
    print(len(devices),'devices,',sum(len(e['signals'])for d in devices for e in d['episodes']),'traces')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--configs',type=Path,default=group/'FreeGSNKE/outputs/t1_config')
    p.add_argument('--sequences',type=Path,default=group/'D6_诊断布局项目_20261201/02_结果/d6_work/sequences')
    p.add_argument('--output',type=Path,default=here/'Resources/D6.json')
    a=p.parse_args()
    pack(a.configs,a.sequences,a.output)
