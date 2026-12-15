"""Offline checks: no secrets, no network, no extraction. Python 3.11+."""
import argparse,csv,hashlib,json,re,zipfile
from pathlib import Path,PurePosixPath

def require(c,msg):
    if not c: raise ValueError(msg)
def digest(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def verify(path, row):
    y=int(row['godina']); sha=digest(path)
    require(sha==row['sha256_originalnog_artifact_zip'],f'{y}: SHA256 ZIP')
    require(path.stat().st_size==int(row['bajtova']),f'{y}: velicina ZIP')
    with zipfile.ZipFile(path) as z:
        names=[x.filename for x in z.infolist() if not x.is_dir()]
        require(len(names)==len(set(names)),f'{y}: duplikati putanja')
        for n in names:
            p=PurePosixPath(n)
            require(not p.is_absolute() and '..' not in p.parts and '\\' not in n,f'{y}: putanja')
        d=json.loads(z.read('USPESNO.json'))
        require(d['sezona']==f'{y}/{y+1}',f'{y}: sezona')
        manifest=[json.loads(line) for line in z.read('manifest.jsonl').splitlines() if line.strip()]
        require(len(manifest)==d['datoteke']==int(row['datoteke']),f'{y}: broj slojeva')
        expected={'USPESNO.json','manifest.jsonl','granica_radna.geojson','granica_meta.json'}
        for m in manifest:
            n=m['datoteka']; require(n not in expected,f'{y}: duplikat manifesta')
            require(hashlib.sha256(z.read(n)).hexdigest()==m['sha256_izlaza'],f'{y}: SHA256 {n}')
            expected.add(n)
        require(set(names)==expected,f'{y}: sadrzaj ZIP')
        require(d['proizvodi']==int(row['proizvodi']),f'{y}: proizvodi')
        require(hashlib.sha256(z.read('granica_radna.geojson')).hexdigest()==row['granica_sha256'],f'{y}: granica')
        return {'godina':y,'proizvodi':d['proizvodi'],'datoteke':len(manifest),'rasteri':sum(n.endswith('.tif') for n in expected),'sha256':sha,'status':'OK'}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);p.add_argument('--inventar',type=Path,default=Path(__file__).with_name('github-arhive.csv'));p.add_argument('--year',type=int);a=p.parse_args()
    rows=list(csv.DictReader(a.inventar.open(encoding='utf-8-sig')))
    rows=[r for r in rows if a.year is None or int(r['godina'])==a.year]
    require(bool(rows),'Nema trazenih sezona')
    result=[verify(a.directory/r['naziv_zip'],r) for r in rows]
    print(json.dumps(result,ensure_ascii=False,indent=2))
