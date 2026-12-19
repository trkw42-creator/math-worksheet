# 사용법: python3 measure.py index.html geometry.json  (playwright 필요)
import asyncio, json
from playwright.async_api import async_playwright
JS = r"""
async ([ti,vi,lay,ex])=>{
  const $=id=>document.getElementById(id);
  $('type').value=ti;$('type').dispatchEvent(new Event('change'));
  $('variant').value=vi;$('lay').value=lay;$('example').checked=!!ex;$('count').value=1;$('start').value=1;
  $('variant').dispatchEvent(new Event('change'));
  await new Promise(r=>setTimeout(r,50));
  const sh=document.querySelector('.pv .sheet');sh.style.zoom=1;
  const mm=96/25.4,o=sh.getBoundingClientRect();
  const R=e=>{const b=e.getBoundingClientRect();return [+(((b.left-o.left)/mm).toFixed(2)),+(((b.top-o.top)/mm).toFixed(2)),+((b.width/mm).toFixed(2)),+((b.height/mm).toFixed(2))]};
  const cells=[...sh.querySelectorAll('.grid .c')];
  const tpl_i=ex?1:0, c=cells[tpl_i], co=R(c);
  const rel=r=>[+(r[0]-co[0]).toFixed(2),+(r[1]-co[1]).toFixed(2),r[2],r[3]];
  const n=R(c.querySelector('.n'));
  const union=els=>{if(!els.length)return null;const rs=els.map(R);const x0=Math.min(...rs.map(r=>r[0])),y0=Math.min(...rs.map(r=>r[1])),x1=Math.max(...rs.map(r=>r[0]+r[2])),y1=Math.max(...rs.map(r=>r[1]+r[3]));return [x0,y0,+(x1-x0).toFixed(2),+(y1-y0).toFixed(2)]};
  const ans=[];const gA=[...c.querySelectorAll('.g i.a')];if(gA.length)ans.push({k:'main',r:rel(union(gA))});
  const rows=[];for(let k=0;k<8;k++){const e=[...c.querySelectorAll('.g i.k'+k)];if(!e.length)break;rows.push(rel(union(e)))}
  const w=[...c.querySelectorAll('.w')].map(e=>rel(R(e)));
  const grid=rel(R(c.querySelector('.g')));
  const inst=R(sh.querySelector('.sh-inst'));
  return {cells:cells.map(R),num:rel(n),ans,rows,w,grid,inst,
    marks:[...sh.querySelectorAll('.cm')].map(R), qr:R(sh.querySelector('.sh-qr'))};
}
"""
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(); pg=await b.new_page(viewport={'width':2400,'height':1600})
        await pg.goto('file://'+__import__('os').path.abspath(__import__('sys').argv[1])); await pg.wait_for_timeout(600)
        types=await pg.evaluate("[...document.getElementById('type').options].map((o,i)=>i)")
        out={}
        for ti in types:
            await pg.evaluate(f"(()=>{{const t=document.getElementById('type');t.value={ti};t.dispatchEvent(new Event('change'))}})()")
            nv=await pg.evaluate("document.getElementById('variant').options.length")
            tid=await pg.evaluate("document.querySelector('.pv .sheet .sh-id').textContent.split('-')[0]")
            for vi in range(nv):
                for lay in ['43','34']:
                    for ex in [1,0]:
                        r=await pg.evaluate(JS,[ti,vi,lay,ex])
                        out[f"{tid}|{vi}|{lay}|{ex}"]=r
        print(len(out)); json.dump(out,open(__import__('sys').argv[2],'w'),separators=(',',':'),ensure_ascii=False)
        k=list(out)[0]; print(k, json.dumps(out[k])[:600])
        await b.close()
asyncio.run(main())
