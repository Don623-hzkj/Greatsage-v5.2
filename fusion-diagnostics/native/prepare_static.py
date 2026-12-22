"""Re-solve T1 frame-zero static equilibria and export core flux for Greatsage.

Run with Python from the FreeGSNKE project. Only configuration files and the
pilot initial guesses are read from the upstream dataset. The exported flux
comes from the new solve, never from the initial-guess function.
"""
import argparse
import contextlib
from importlib.metadata import version
import json
from pathlib import Path
import sys
import hashlib

import contourpy
import numpy as np
from scipy.interpolate import RectBivariateSpline
from threadpoolctl import threadpool_limits
from freegsnke import build_machine, equilibrium_update, GSstaticsolver
from freegsnke.jtor_update import ConstrainPaxisIp

HERE=Path(__file__).resolve().parent
PROJECT=(HERE.parents[3] if HERE.parents[1].name == "02_源码" else HERE.parents[2])/'FreeGSNKE'
# Recovered from the pilot grid node coordinates and corresponding argmax indices.
R0=0.02
Z0=-4.154635095679997
R1=R0 + 32*0.19919103647601794
Z1=Z0 + 64*0.13106947041788436

def setup(config):
    active={}
    for winding in config['windings']:
        entries={}
        for i,section in enumerate(winding['sections']):
            a=np.asarray(section,float)
            r,z=(a.min(0)+a.max(0))/2
            dr,dz=np.maximum(np.ptp(a,axis=0),1e-3)
            entries[str(i)]=dict(R=[float(r)],Z=[float(z)],dR=float(dr),dZ=float(dz),
                                 resistivity=1.55e-8,polarity=1,multiplier=1.0)
        active[winding['name']]=entries
    lim=[dict(R=r,Z=z) for r,z in config['limiter']]
    tok=build_machine.tokamak(active_coils_data=active,limiter_data=lim)
    currents=dict(zip(config['coil_names'],config['current_model'][0],strict=True))
    # Configuration circuits are keyed directly. A common sign reversal of MAST
    # currents does not reproduce the O-points in the geometry export.
    sign=1
    for w in config['windings']:
        if w['name']=='ECOILA':
            tok.set_coil_current(w['name'],0.)
        else:
            tok.set_coil_current(w['name'],sign*float(currents[w['circuit']]))
    return tok,sign

def solve(project,name):
    nx=65
    c=json.loads((project/'outputs/t1_config'/f'{name}.json').read_text())
    cond=c['summary']['condition']
    tok,sign=setup(c)
    eq=equilibrium_update.Equilibrium(tokamak=tok,Rmin=R0,Rmax=R1,Zmin=Z0,Zmax=Z1,nx=nx,ny=2*nx-1)
    r,z=eq.R[:,0],eq.Z[0,:]
    metal=tok.getPsitokamak(vgreen=eq._vgreen)
    guess_path=project/'outputs/t1_diag'/name/'sequences.npz'
    if c['machine_id']!=name:
        raise ValueError('Mismatched device ID')
    with np.load(guess_path,allow_pickle=False) as a:
        guess=a['psi'][0].astype(float)
        if guess.shape!=(33,65) or a['frame_ids'][0]!=0:
            raise ValueError('Unexpected initial grid or frame index')
    # t1_diag_pilot.py flipped the sign of 098 based on a global extremum.
    # Undo this transformation only for the *initial guess*.
    guess_sign=-1 if name=='T1P_098' else 1
    guess*=guess_sign
    # psi() is total flux. The solver expects only the plasma contribution.
    interp=RectBivariateSpline(np.linspace(R0,R1,33),np.linspace(Z0,Z1,65),guess)
    eq.plasma_psi=interp(r,z)-metal
    prof=ConstrainPaxisIp(eq=eq,paxis=cond['paxis_Pa'],Ip=cond['Ip_A'],
                          fvac=cond['fvac'],alpha_m=cond['alpha_m'],alpha_n=cond['alpha_n'])
    solver=GSstaticsolver.NKGSsolver(eq,seed=17)
    solver.solve(eq=eq,profiles=prof,target_relative_tolerance=1e-8,max_solving_iterations=110,suppress=True)
    eq._updatePlasmaPsi(eq.plasma_psi)
    psi=eq.psi()
    if not np.allclose(psi,metal+eq.plasma_psi):
        raise RuntimeError('Unexpected decomposition')
    # Explicitly recompute the nonlinear residual at the returned equilibrium.
    trial=eq.plasma_psi.ravel()
    residual_vector=solver.F_function(trial,metal.ravel(),prof)
    residual=float(solver.relative_del_residual(residual_vector,trial)[0])
    axis=prof.opt[0]
    core=np.asarray(prof.limiter_core_mask,dtype=bool)
    shape=np.where(core,np.clip((psi-prof.psi_bndry)/(axis[2]-prof.psi_bndry),0,1),0)

    if not 0<=residual<=1.e-8 or not np.isfinite(psi).all():
        raise RuntimeError(f'{name}: invalid residual {residual}')
    drift=float(np.linalg.norm(axis[:2]-c['axis_traj'][0]))
    if drift>0.05 or not np.isfinite(shape).all() or shape.max()<0.95 or np.count_nonzero(shape)<100:
        raise RuntimeError(f'{name}: degenerate core or O-point off reference branch')
    # Keep the physical coordinate system. Removing only the first, empty R column
    # ensures a positive inner cell face for the X2 radiometer.
    if shape[0].any():
        raise RuntimeError('Unexpected plasma on radial boundary')
    r,shape,psi=r[1:],shape[1:],psi[1:]
    k=int(np.argmin(abs(z-axis[1])))
    inside=np.flatnonzero(shape[:,k]>0)
    if len(inside)<6 or np.any(np.diff(inside)!=1):
        raise RuntimeError(f'{name}: incomplete cross section')
    # Interior points on each side of the magnetic axis. Include the near-axis ray.
    lo,hi=r[inside[[0,-1]]]
    center=axis[0]
    points=np.r_[center-(center-lo)*np.array([.9,.6,.3]),center,center+(hi-center)*np.array([.45,.9])]
    if np.any(np.diff(points)<=0) or np.min(np.interp(points,r,shape[:,k]))<=0:
        raise RuntimeError(f'{name}: sample outside plasma')
    cg=contourpy.contour_generator(x=r,y=z,z=shape.T)
    levels=[.035,.16,.32,.48,.64,.8,.95]
    surfaces=[]
    for level in levels:
        line=max(cg.lines(level),key=len)
        if not np.allclose(line[0],line[-1]):
            raise RuntimeError(f'{name}: open flux contour')
        surfaces.append(line.round(7).tolist())
    ip_check=float(prof.jtor.sum()*(r[1]-r[0])*(z[1]-z[0]))
    if not np.isclose(ip_check,cond['Ip_A'],rtol=1e-6):
        raise RuntimeError(f'{name}: integrated current {ip_check}')
    row=dict(r=r.tolist(),z=z.tolist(),shape=shape.T.ravel().round(10).tolist(),
             psi=psi.T.ravel().round(12).tolist(),contours=surfaces,levels=levels,
             axis=axis[:2].tolist(),psi_axis=float(axis[2]),psi_boundary=float(prof.psi_bndry),
             ip=ip_check/1000 if abs(ip_check-cond['Ip_A'])>1e-6 else cond['Ip_A']/1000,
             paxis=cond['paxis_Pa'],fvac=cond['fvac'],alpha_m=cond['alpha_m'],alpha_n=cond['alpha_n'],
             sampleZ=float(z[k]),points=points.round(7).tolist(),frame=0,residual=residual,
             source='FreeGSNKE '+version('freegsnke'),profile='ConstrainPaxisIp',grid=[nx,2*nx-1],
             coil_sign=sign,initial_psi_sign=guess_sign,passive_currents=False,
             reference_axis=c['axis_traj'][0],axis_difference_m=drift,
             input_sha256={str(file.relative_to(project)):hashlib.sha256(file.read_bytes()).hexdigest()
                           for file in (project/'outputs/t1_config'/f'{name}.json',guess_path)})
    print(f"{name}  I={ip_check/1e3:.3f} kA  residual={residual:.3g}  O-point=({axis[0]:.5f},{axis[1]:.5f})"
          f"  offset={drift*1000:.2f} mm  sample Z={z[k]:.5f} m  cells={len(inside)}",file=sys.stderr,flush=True)
    return row


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',type=Path,default=PROJECT)
    parser.add_argument('--output',type=Path,default=HERE/'Resources'/'StaticT1.json')
    args=parser.parse_args()
    if version('freegsnke')!='3.1.1':
        raise RuntimeError('Expected FreeGSNKE 3.1.1')
    names=sorted(p.stem for p in (args.project/'outputs/t1_config').glob('T1P_*.json'))
    if not names:
        raise RuntimeError('No virtual devices in project')
    with threadpool_limits(limits=1),contextlib.redirect_stdout(sys.stderr):
        records={name:solve(args.project,name) for name in names}
    args.output.parent.mkdir(exist_ok=True,parents=True)
    args.output.write_text(json.dumps(records,allow_nan=False,separators=(',',':')),encoding='utf8')


if __name__=='__main__':
    main()
