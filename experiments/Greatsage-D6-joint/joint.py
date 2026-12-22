"""Standalone Greatsage D6 joint magnetic inference. Requires NumPy and SciPy."""
from pathlib import Path
from dataclasses import dataclass
import argparse, csv, hashlib, json
import numpy as np
from scipy.linalg import cho_solve
from scipy.spatial.distance import cdist

BASE=Path(__file__).resolve().parent
LENGTHS=(.035,.06,.10,.16,.24,.36,.54,.80,1.20)
NUGGETS=(.003,.015,.06,.20,.50)
TYPES=('BP','FL')
TIMES=range(0,201,4)
Z95=1.959963984540054

def load(path):
    data={}
    with open(path,encoding='utf-8-sig') as fin:
        for row in csv.DictReader(fin):
            if row['operator']!='D6_archive': raise ValueError('Expected original D6 archive only')
            key=(row['device'],row['source_episode'])
            kind=row['channel'][:2]
            if kind not in TYPES or row['unit']!=('T' if kind=='BP' else 'Wb/rad'):
                raise ValueError('Invalid type or unit')
            a=float(row['angle_rad']) if kind=='BP' else np.nan
            if kind=='BP' and not np.isfinite(a): raise ValueError('Missing orientation')
            obs=[float(row[f't_{t}_ms']) for t in TIMES]
            if not np.all(np.isfinite(obs)): raise ValueError('Nonfinite signal')
            data.setdefault(key,[]).append((row['channel'],float(row['R_m']),float(row['Z_m']),a,
                                           int(row['point_flagged']),obs))
    return data

def geometry(rows):
    return np.array([row[1:4] for row in rows],dtype=float)

def operators(g):
    # Each local operator is b*psi + v.dot(grad psi). Angles run from +R to +Z.
    r,_,a=g.T
    if not np.isfinite(g[:,:2]).all() or (r<=0).any(): raise ValueError('Invalid coordinates')
    loop=np.isnan(a)
    v=np.zeros((len(a),2))
    v[~loop,0]=np.sin(a[~loop])/r[~loop]
    v[~loop,1]=-np.cos(a[~loop])/r[~loop]
    return loop.astype(float),v

def cov(x,y,length):
    # Apply operators on both arguments of a unit-squared-exponential kernel
    # plus a constant flux-offset component. No finite differences in the fit.
    bx,vx=operators(x); by,vy=operators(y)
    d=x[:,None,:2]-y[None,:,:2]
    k=np.exp(-.5*np.sum(d*d,axis=2)/length**2)
    sx=np.einsum('ijk,ik->ij',d,vx)/length**2
    sy=np.einsum('ijk,jk->ij',d,vy)/length**2
    return (bx[:,None]*by[None,:]+k*((bx[:,None]-sx)*(by[None,:]+sy)+(vx@vy.T)/length**2))

def variance(g,length):
    b,v=operators(g)
    return 2*b*b+np.sum(v*v,axis=1)/length**2

def sample(g,length,amplitude,noise,frames,seed):
    """Forward draw from the same latent-field prior and sensor likelihood."""
    k=cov(g,g,length)
    l=np.linalg.cholesky(k+np.diag(noise**2*variance(g,length)))
    return amplitude*(l@np.random.default_rng(seed).standard_normal((len(g),frames)))

@dataclass
class Model:
    g:np.ndarray
    length:float
    noise:float
    amp2:float
    factor:np.ndarray
    weights:np.ndarray

    def predict(self,target):
        h=cov(target,self.g,self.length)
        mean=h@self.weights
        pv=variance(target,self.length)*(1+self.noise**2)
        pv-=np.sum(h.T*cho_solve((self.factor,True),h.T),axis=0)
        if (pv < -1e-9).any(): raise ArithmeticError('negative posterior variance')
        return mean,np.sqrt(np.maximum(0,pv)*self.amp2)

def fit(g,observations,width):
    """Empirical Bayes on available source sensors only, all 51 columns at once."""
    if not len(g) or not width>0: raise ValueError('Invalid source')
    best=np.inf;model=None
    for frac in LENGTHS:
        length=frac*width
        k=cov(g,g,length)
        for eta in NUGGETS:
            factor=np.linalg.cholesky(k+np.diag(variance(g,length)*eta**2))
            weights=cho_solve((factor,True),observations)
            amp2=max(1e-30,float(np.mean(observations*weights)))
            score=2*np.log(np.diag(factor)).sum()+len(g)*np.log(amp2)
            if score<best:
                best=score;model=Model(g,length,eta,amp2,factor,weights)
    return model

def metrics(y,mu,sd):
    diff=y-mu
    return dict(mae=float(np.mean(abs(diff))),rmse=float(np.sqrt(np.mean(diff**2))),
                relative_l2=float(np.linalg.norm(diff)/np.linalg.norm(y)) if y.any() else None,
                coverage95=float(np.mean(abs(diff)<=Z95*sd[:,None])),mean_sd=float(sd.mean()))

def write(path,records):
    with path.open('w',newline='',encoding='utf-8') as out:
        w=csv.DictWriter(out,fieldnames=list(records[0]));w.writeheader();w.writerows(records)

def run(path,folder):
    data=load(path)
    ids=sorted({k[0] for k in data})
    folder.mkdir(exist_ok=True,parents=True)
    pairs=[]; fits=[]; report=[]; details=[]; skipped=[]
    for device in ids:
        layouts=sorted(k[1] for k in data if k[0]==device)
        if len(layouts)!=3: raise ValueError('Expected three layouts per device')
        for src in layouts:
            rows=data[device,src]
            train=geometry(rows); y=np.asarray([r[-1] for r in rows])
            width=np.ptp(train[:,0])
            models={}
            for mode in ('joint',*TYPES):
                mask=np.array([mode=='joint' or r[0].startswith(mode) for r in rows])
                model=fit(train[mask],y[mask],width)
                models[mode]=model
                fits.append(dict(device=device,src=src,inputs=mode,n=int(mask.sum()),length_m=model.length,
                                 noise_fraction=model.noise,amplitude=np.sqrt(model.amp2)))
            for dest in layouts:
                if src==dest:continue
                target=data[device,dest]
                test=geometry(target)
                distance=cdist(test[:,:2],train[:,:2]).min(axis=1)
                for kind in TYPES:
                    candidates=np.array([r[0].startswith(kind) for r in target])
                    use=np.where(candidates & (distance>=.02))[0]
                    row=dict(device=device,src=src,target=dest,kind=kind,
                             unit='T' if kind=='BP' else 'Wb/rad',held=len(use),
                             excluded=int(candidates.sum()-len(use)))
                    if not len(use):
                        skipped.append(row)
                        continue
                    predictions={}
                    for name,mode in [('same',kind),('joint','joint')]:
                        predictions[name]=models[mode].predict(test[use])
                    # The reference readings for the target layout first enter here.
                    truth=np.array([target[j][-1] for j in use])
                    for name,(mu,sd) in predictions.items():
                        row.update({name+'_'+k:v for k,v in metrics(truth,mu,sd).items()})
                    pairs.append(row)
                    for j,index in enumerate(use):
                        mu,sd=predictions['joint']
                        base=predictions['same'][0]
                        tag,r,z,angle,flag,_=target[index]
                        details.append(dict(device=device,src=src,target=dest,channel=tag,unit=row['unit'],
                            R_m=r,Z_m=z,theta_rad='' if np.isnan(angle) else angle,
                            distance_m=distance[index],point_flagged=flag,joint_sd=sd[j],
                            same_mae=np.mean(abs(base[j]-truth[j])),joint_mae=np.mean(abs(mu[j]-truth[j])),
                            covered95=int(np.sum(abs(mu[j]-truth[j])<=Z95*sd[j]))))
        for kind in TYPES:
            trials=[p for p in pairs if p['device']==device and p['kind']==kind]
            report.append(summary(trials,device,kind,skipped))
    for kind in TYPES:
        trials=[p for p in pairs if p['kind']==kind]
        report.append(summary(trials,'ALL',kind,skipped))
    write(folder/'summary.csv',report);write(folder/'pairs.csv',pairs)
    write(folder/'hyperparameters.csv',fits);write(folder/'channels.csv',details)
    (folder/'manifest.json').write_text(json.dumps(dict(input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        skipped=skipped,devices=len(ids),layouts=len(data),frames=len(TIMES),distance_m=.02,length_grid=LENGTHS,
        noise_grid=NUGGETS,operator='psi and directional gradients',test_channel_instances=len(details)),indent=2))
    print(*report[-2:],sep='\n')

def summary(trials,device,kind,skipped):
    scale=1000
    empty=[p for p in skipped if p['kind']==kind and (device=='ALL' or p['device']==device)]
    weights=[p['held'] for p in trials]
    a=np.array([p['same_mae'] for p in trials])*scale
    b=np.array([p['joint_mae'] for p in trials])*scale
    return dict(device=device,type=kind,unit='mT' if kind=='BP' else 'mWb/rad',
                pairs=len(trials),channel_instances=sum(p['held'] for p in trials),
                empty_pairs=len(empty),exclusions=sum(p['excluded'] for p in trials+empty),
                same_mae=a.mean(),joint_mae=b.mean(),
                change_percent=100*(b.mean()/a.mean()-1),joint_wins=int((b<a).sum()),
                same_mae_channel_weighted=np.average(a,weights=weights),
                joint_mae_channel_weighted=np.average(b,weights=weights),
                mean_coverage95=np.mean([p['joint_coverage95'] for p in trials]))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--data',type=Path,default=BASE/'D6-archive-30.csv')
    p.add_argument('--out',type=Path,default=BASE/'results')
    args=p.parse_args()
    run(args.data,args.out)
