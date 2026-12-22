"""Pack original pilot T1 flux arrays. Optionally generate independent D6 check vectors."""
from pathlib import Path
import argparse, hashlib, json
import numpy as np

HERE = Path(__file__).resolve().parent
BASE = (HERE.parents[3] if HERE.parents[1].name == "02_源码" else HERE.parents[2])
DEVICES = ['T1P_'+d for d in '008 016 019 020 037 038 044 048 081 098'.split()]
R = .02 + np.arange(33) * .19919103647601794
Z = -4.154635095679997 + np.arange(65) * .13106947041788436
FRAMES = np.arange(0,101,2)

def vectors(folder, name, grids):
    from scipy.interpolate import RectBivariateSpline
    channels = []
    for ep in ('ep00','ep01','ep02'):
        with np.load(folder/name/ep/'sequence.npz',allow_pickle=False) as d:
            assert np.array_equal(d['frames'],FRAMES) and np.allclose(d['times'],FRAMES*.002)
            for pos,angle,arch in zip(d['probe_RZ'],d['probe_angle'],d['pickup'].T,strict=True):
                channels.append(dict(r=pos[0],z=pos[1],angle=angle,archive=arch.tolist()))
            for pos,arch in zip(d['loop_RZ'],d['floop'].T,strict=True):
                channels.append(dict(r=pos[0],z=pos[1],archive=arch.tolist()))
    for r,z in [(R[0],Z[0]),(R[-1],Z[-1]),(R[0]+.023,Z[-1]-.075),(R[-1]-.02,Z[0]+.06)]:
        channels.extend([dict(r=r,z=z),dict(r=r,z=z,angle=.7)])
    r,z,a=np.array([[x['r'],x['z'],x.get('angle',np.nan)] for x in channels]).T
    assert np.min(r)>=R[0] and np.max(r)<=R[-1] and np.min(z)>=Z[0] and np.max(z)<=Z[-1]
    values=[]
    for g in grids:
        s=RectBivariateSpline(R,Z,g)
        values.append(np.where(np.isnan(a),s.ev(r,z),
                     (np.sin(a)*s.ev(r,z,dx=1)-np.cos(a)*s.ev(r,z,dy=1))/r))
    for c,y in zip(channels,np.array(values).T,strict=True):
        c['expected']=y.tolist()
    return channels

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pilot',type=Path,default=BASE/'FreeGSNKE/outputs/t1_diag')
    parser.add_argument('--d6',type=Path,default=BASE/'D6_诊断布局项目_20261201/02_结果/d6_work/sequences')
    parser.add_argument('--check',type=Path,help='Optional path for temporary test vectors')
    parser.add_argument('--output',type=Path,default=HERE/'Resources/T1Fields.bin')
    opt=parser.parse_args()
    data=bytearray(b'GST1FL01')
    checks={}
    for name in DEVICES:
        with np.load(opt.pilot/name/'sequences.npz',allow_pickle=False) as d:
            p=d['psi']
            assert p.shape==(51,33,65) and np.isfinite(p).all()
            assert np.array_equal(d['frame_ids'],FRAMES) and np.allclose(d['times'],FRAMES*.002)
            if name in ('T1P_019','T1P_020','T1P_037','T1P_048','T1P_081'):
                u,v=np.unravel_index(p.reshape(51,-1).argmax(1),(33,65))
                np.testing.assert_allclose(d['axis'],np.c_[R[u],Z[v]],atol=1e-12,rtol=0)
            # Undo the sign change recorded by t1_diag_pilot only for 098.
            if name=='T1P_098':
                if 'psi sign flipped' not in (opt.pilot/(name+'.log')).read_text():
                    raise ValueError('Cannot confirm T1P_098 sign convention')
                p=-p
            data+=name.encode('ascii')+p.astype('<f4').tobytes()
            if opt.check:
                checks[name]=vectors(opt.d6,name,p)
    data+=hashlib.sha256(data).digest()
    opt.output.write_bytes(data)
    if opt.check:
        opt.check.write_text(json.dumps(checks,allow_nan=False,separators=(',',':')))
    print('T1 fields',len(data),'bytes, SHA-256',hashlib.sha256(data).hexdigest())

if __name__=='__main__':
    main()
