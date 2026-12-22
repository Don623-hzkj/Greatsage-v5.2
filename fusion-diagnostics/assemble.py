"""Compile the offline laboratory from the equilibrium library and two local exhibits."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import numpy as np
from contourpy import contour_generator

ROOT = Path(__file__).resolve().parent
POINTS = [.53,.65,.85,1.01,1.17,1.29]


def response_table():
    with np.load(ROOT / "data/extended.npz") as lib:
        r, z = lib["r"], lib["z"]
        profiles = lib["flux_shapes"]
        if not np.isfinite(profiles).all() or not np.all(lib["residuals"] < 1e-7):
            raise ValueError("Check free-boundary solutions before assembling the viewer.")
        powers = np.linspace(.65, 1.85, 49)
        table = []
        for base in profiles:
            row = []
            for power in powers:
                density = base ** power
                chords = np.interp(lib["chord_r"], r, np.trapezoid(density, x=z, axis=1))
                points = np.interp(POINTS, r, density[:, np.argmin(abs(z))])
                row.append(np.r_[chords, points])
            table.append(row)
        assert np.allclose(table[-1][24][:6], lib['truth_response'][10:])
        contours=[]
        for base in profiles:
            generator = contour_generator(r,z,base.T)
            contours.append([max(generator.lines(level),key=len).round(5).tolist()
                             for level in [.035,.16,.32,.48,.64,.8,.95]])
        libdata = {k:lib[k].tolist() for k in ['ip','names','pickup_rz','loop_rz',
                    'pickup_orientation','chord_r','truth_ip','residuals','revision']}
        libdata['spatial'] = dict(r=r.tolist(), z=z.tolist(),
                                  shapes=[a.T.ravel().tolist() for a in profiles])
        libdata.update(points=POINTS, limiter=np.c_[lib['limiter_r'],lib['limiter_z']].tolist(),
                       contours=contours, powers=powers.tolist(), unit=np.array(table).tolist(),
                       mag=np.vstack([lib['responses'],lib['truth_response']])[:,:10].tolist())
        return libdata


def assemble():
    text=(ROOT / 'lab.html.in').read_text()
    for name in ('nucz-tec.svg', 'icon.svg'):
        encoded = base64.b64encode((ROOT / 'brand' / name).read_bytes()).decode('ascii')
        text = text.replace('@@'+name+'@@', 'data:image/svg+xml;base64,' + encoded)
    # Preserve a separate physics fingerprint across UI-only changes.
    h=sha256()
    for name in ('engine.js','tomography_engine.js','spectra.js','ece.js','radiative.js',
                 'neutron.js','diagnostics.js','data/extended.npz','data/tomography.json'):
        h.update(name.encode()+b'\x00'+sha256((ROOT/name).read_bytes()).digest())
    for name in ('engine.js','tomography_engine.js','lab.js','t1.js','lab.css',
                 'diagnostic.html.in','diagnostic.css','spectra.js','ece.js','radiative.js',
                 'neutron.js','diagnostics.js','diagnostic_view.js','scan.html.in','scan.css','scan.js',
                 'experiments.js','report.js','workspace.html.in','workspace.js','workspace.css'):
        text=text.replace('@@'+name+'@@',(ROOT / name).read_text())
    text=text.replace('@@fingerprint@@',h.hexdigest())
    data={'lib':response_table()}
    for name in ('tomography','t1'):
        data[name]=json.loads((ROOT / 'data' / (name+'.json')).read_text())
    text=text.replace('@@data@@',json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<',r'\u003c'))
    if '@@' in text:
        raise ValueError('Unresolved template marker')
    (ROOT / 'results').mkdir(exist_ok=True)
    (ROOT / 'results/Greatsage.html').write_text(text)


if __name__ == '__main__':
    assemble()
