"""Assemble the offline application and verify a release in an isolated directory."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import argparse
import os
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent

def run(directory, *command):
    env = os.environ.copy()
    env.pop('GREATSAGE_PREVIEW', None)
    subprocess.run(command, cwd=directory, check=True, env=env)

def files():
    names = ['results/Greatsage.html','GUIDE.md','requirements.txt','release.py',
             'assemble.py','tomography.py','build_library.py','t1.py','inputs.sha256',
             'benchmark.cjs','replay.cjs','data/extended.npz','data/t1.json','data/tomography.json']
    for pattern in ['*.css','*.js','*.html.in','brand/*.svg','docs/*.md','tests/*.cjs','examples/*.json']:
        names.extend(p.relative_to(ROOT).as_posix() for p in sorted(ROOT.glob(pattern))
                     if p.name != 'viewer.html.in')
    for name in names:
        if name.endswith('.md'):
            for link in re.findall(r'\]\(([^)]+)\)',(ROOT/name).read_text()):
                if not link.startswith(('http','#')) and not (ROOT/name).parent.joinpath(link).is_file():
                    raise ValueError(f'{name} missing link {link}')
    return {n:(ROOT/n).read_bytes() for n in names}

def package(dest):
    if dest.exists():
        raise FileExistsError(f'Output already exists: {dest}')
    run(ROOT, sys.executable, 'assemble.py')
    payload=files()
    sums=''.join(sha256(buf).hexdigest()+'  '+name+'\n' for name,buf in payload.items())
    payload['SHA256SUMS']=sums.encode('utf-8')
    dest.parent.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=dest.parent) as td:
        archive=Path(td)/'package.zip'
        with ZipFile(archive,'w') as z:
            for name,buf in payload.items():
                info=ZipInfo('Greatsage/'+name, (2026,12,14,0,0,0))
                info.external_attr=0o100644<<16
                z.writestr(info,buf,ZIP_DEFLATED,compresslevel=8)
        with ZipFile(archive) as z:
            if z.testzip() is not None:
                raise RuntimeError('Archive integrity check failed')
            z.extractall(td)
        root=Path(td)/'Greatsage'
        for line in (root/'SHA256SUMS').read_text().splitlines():
            expected,src=line.split('  ',1)
            if sha256((root/src).read_bytes()).hexdigest()!=expected:
                raise RuntimeError(f'Checksum mismatch: {src}')
        app=root/'results/Greatsage.html'
        app.unlink()
        run(root,sys.executable,'assemble.py')
        if app.read_bytes()!=payload['results/Greatsage.html']:
            raise RuntimeError('Rebuild differs from release')
        for test in sorted((root/'tests').glob('*.cjs')):
            print('Testing',test.name,flush=True)
            run(root,'node','tests/'+test.name)
        run(root,'node','replay.cjs','--out','verification','examples/baseline.json','examples/higher-Te.json')
        with dest.open('xb') as dst:
            dst.write(archive.read_bytes())
    print(dest,len(payload),'files',sha256(dest.read_bytes()).hexdigest())

if __name__=='__main__':
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument('output',type=Path)
    package(arg.parse_args().output)
