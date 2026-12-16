// Pokrece provere iz index.html (validStat, validState, validCatalog) nad datotekama za stranicu.
const fs=require('fs');const [,,html,stanjeF,karteF,operF,strogo]=process.argv;
const h=fs.readFileSync(html,'utf8');
const S=JSON.parse(h.match(/<script id="snapshot" type="application\/json">([\s\S]*?)<\/script>/)[1]);
if(!strogo){S.state.broj_proizvoda=0;S.state.poslednji_datum='2000-01-01';}
const src=h.split('\n').filter(l=>/^(const percent|const idOK|function validCatalog)/.test(l)).join('\n');
const f=new Function('S',src+';return {validStat,validState,validCatalog};')(S);
const a=JSON.parse(fs.readFileSync(stanjeF,'utf8')),c=JSON.parse(fs.readFileSync(karteF,'utf8')),o=JSON.parse(fs.readFileSync(operF,'utf8'));
const losi=a.proizvodi.filter(p=>!['raw','qa1'].every(q=>f.validStat(p.pravila?.[q])));
console.log('validState',f.validState(a),'proizvoda',a.proizvodi.length,'broj',a.broj_proizvoda,'losih',losi.length,'poslednji',a.poslednji_datum);
console.log('validCatalog',f.validCatalog(c),'unosa',c.entries.length);
const labels=['updated','no_change','no_products','error'];
console.log('operativno',o.schema===1&&labels.includes(o.status)&&Number.isFinite(Date.parse(o.checked_utc)),JSON.stringify(o.latest));
