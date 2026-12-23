"""Build an arm64 macOS app with Apple system frameworks and no web runtime."""
import argparse, json, plistlib, shutil, subprocess, hashlib, tempfile
from pathlib import Path
NATIVE = Path(__file__).resolve().parent
ROOT = NATIVE.parent
dest = (ROOT.parent.parent / "01_客户端" / "开发构建"
        if ROOT.parent.name == "02_源码" else ROOT.parent / "outputs")
def run(*cmd):
    subprocess.run(list(map(str, cmd)),check=True)
def models(res):
    res.mkdir(exist_ok=True,parents=True)
    lib=json.loads((NATIVE/'Resources/EquilibriumLibrary.json').read_text())
    if lib['extended_sha256']!=hashlib.sha256((ROOT/'data/extended.npz').read_bytes()).hexdigest():
        raise ValueError("Regenerate the native equilibrium library after changing extended.npz")
    data={k:json.loads((ROOT/'data'/(k+'.json')).read_text()) for k in ['tomography','t1']}
    data['lib']=lib['lib']
    data['staticT1']=json.loads((NATIVE/'Resources/StaticT1.json').read_text())
    data['staticOpen21']=json.loads((NATIVE/'Resources/StaticOpen21.json').read_text())
    for name in ('D6.json','T1Fields.bin','Open21.json','Open21Fields.bin'):
        shutil.copyfile(NATIVE/'Resources'/name,res/name)
    files=['engine','tomography_engine','spectra','ece','radiative','neutron','diagnostics']
    fp=hashlib.sha256()
    for name in [s+'.js' for s in files]+['data/extended.npz','data/tomography.json']:
        fp.update(name.encode()+b'\0'+hashlib.sha256((ROOT/name).read_bytes()).digest())
    data['fingerprint']=fp.hexdigest()
    (res/'equilibria.json').write_text(json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False))
    api=(ROOT/'experiments.js').read_text()
    if 'await ' in api:
        raise ValueError('Review native synchronous persistence adapter')
    parts=[(ROOT/(name+'.js')).read_text() for name in files]
    parts += [api.replace('async function ','function '),(NATIVE/'AnalysisBridge.js').read_text(),(NATIVE/'FleetPhysics.js').read_text(),(NATIVE/'InversionEngine.js').read_text(),(NATIVE/'Bridge.js').read_text()]
    (res/'models.js').write_text('\n'.join(parts))
def icon(res,tmp):
    iset=tmp/'Greatsage.iconset'
    iset.mkdir()
    art=NATIVE/'Resources/Greatsage.png'
    for edge in (16,32,128,256,512):
        for factor in (1,2):
            out=iset/('icon_%dx%d'%(edge,edge)+('@2x' if factor==2 else '')+'.png')
            subprocess.run(['sips','-Z',str(edge*factor),str(art),'--out',str(out)],check=True,stdout=subprocess.DEVNULL)
    run('iconutil','-c','icns',iset,'-o',res/'Greatsage.icns')
    shutil.copy2(iset/'icon_256x256@2x.png',res/'Mark.png')
def build(target,capture=False):
    with tempfile.TemporaryDirectory(dir=target.parent) as d:
        tmp=Path(d)
        app=tmp/'Greatsage.app'
        contents=app/'Contents'
        exe=contents/'MacOS/Greatsage'
        exe.parent.mkdir(parents=True)
        res=contents/'Resources'
        models(res)
        icon(res,tmp)
        info=dict(CFBundleExecutable='Greatsage',CFBundleIdentifier='com.nucztec.greatsage.mac',
                  CFBundleName='Greatsage',CFBundleDisplayName='Greatsage',
                  CFBundleShortVersionString='6.0.0',CFBundleVersion='600',CFBundlePackageType='APPL',
                  CFBundleIconFile='Greatsage',NSPrincipalClass='NSApplication',
                  NSHighResolutionCapable=True,LSMinimumSystemVersion='14.0',
                  CFBundleDevelopmentRegion='en',CFBundleLocalizations=['en','zh-Hans','ja','ko'],
                  NSHumanReadableCopyright='NucZ-Tec · 核衷科技')
        (contents/'Info.plist').write_bytes(plistlib.dumps(info))
        flags = ['-D', 'GS_CAPTURE', '-Onone', NATIVE/'Tests/Preview.swift'] if capture else ['-O']
        run('swiftc','-parse-as-library','-swift-version','5','-target','arm64-apple-macosx14.0',
            *flags,'-j','6',*sorted((NATIVE/'Sources').glob('*.swift')),'-o',exe)
        run('codesign','--force','--sign','-','--timestamp=none',app)
        run('codesign','--verify','--deep','--strict',app)
        if target.exists():
            old=target/'Contents/Info.plist'
            if not old.exists() or plistlib.loads(old.read_bytes()).get('CFBundleIdentifier')!=info['CFBundleIdentifier']:
                raise ValueError("Refusing to overwrite a different application")
            target.rename(tmp/'previous.app')
        app.rename(target)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--models',type=Path)
    p.add_argument('--output',type=Path,default=dest/'Greatsage.app')
    p.add_argument('--capture',action='store_true',help='include debug-only window snapshot utilities')
    opt=p.parse_args()
    if opt.capture and opt.output == dest/'Greatsage.app':
        p.error('--capture needs a separate --output for the test app')
    if opt.models:models(opt.models)
    else:
        opt.output.parent.mkdir(parents=True,exist_ok=True)
        build(opt.output,opt.capture)
