// Real API gameplay checks for UI-03G (isolated iwui02 stack only).
import {chromium} from 'playwright';
import {createRequire} from 'node:module';
import {randomBytes} from 'node:crypto';
import assert from 'node:assert/strict';

const server=await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile:false,root:'output',build:{outDir:'ui-03a-dist'},
  preview:{host:'127.0.0.1',port:4188,strictPort:true,
    proxy:{'/api':{target:'http://127.0.0.1:8193',ws:true}},
  },
});
const player='play'+Date.now()+'@ui03.example.com', password=randomBytes(20).toString('hex');
const posts=[];
function track(page){
  page.on('request',r=>{
    if(r.method()!=='POST')return;
    posts.push({path:new URL(r.url()).pathname,body:JSON.parse(r.postData()||'{}'),key:r.headers()['idempotency-key']});
  });
}
async function login(page){
  await page.goto('http://127.0.0.1:4188/');
  await page.locator('[name=email]').fill(player);
  await page.locator('[name=password]').fill(password);
  await page.locator('[value=register]').click();
  await page.waitForResponse(r=>r.url().endsWith('/auth/register'));
  const loginWait=page.waitForResponse(r=>r.url().includes('/auth/login'));
  await page.locator('[value=login]').click();
  await loginWait;
  await page.locator('.world-card').first().waitFor();
}
async function joinWorld(page,world){
  await page.getByRole('button',{name:/worlds|serwery/i}).click();
  const response=page.waitForResponse(async r=>r.url().endsWith('/city') && r.status()===200 && (await r.json()).world.name===world);
  await page.locator('.world-card').filter({hasText:world}).locator('button').click();
  await page.locator('.join-panel input').fill(world+' Gameplay');
  await page.locator('.join-panel [type=submit]').click();
  return await (await response).json();
}
async function openTrial(page){
  await page.getByRole('button',{name:/UI-03A/}).click();
  await page.locator('.trial-playable').waitFor();
  await page.evaluate(()=>{const d=document.querySelector('.trial-diagnostics');if(d)d.open=false;});
}
async function waitCommandIdle(page){
  await page.waitForFunction(()=>{
    const n=document.querySelector('.command-feedback');
    if(!n)return true;
    const t=n.textContent||'';
    return !/pending|oczek|uncertain|niepewn/i.test(t);
  },{timeout:20000});
}
const browser=await chromium.launch({channel:'msedge',args:['--no-proxy-server']});
try{
  const page=await browser.newPage({viewport:{width:1672,height:941}});
  track(page);
  await login(page);
  const city=await joinWorld(page,'Nordhafen');
  await openTrial(page);
  const empty=city.plots.find(p=>p.unlocked && !p.building);
  assert.ok(empty, 'need empty plot for construction');
  await page.locator('[data-plot="'+empty.number+'"]').click();
  const construct=page.locator('.trial-plot-panel button').filter({hasText:/Start construction|Rozpocznij budowę/});
  assert.ok(await construct.isEnabled(), 'construction must be enabled');
  let delayResolve;
  const delay=new Promise(r=>{delayResolve=r;});
  await page.route('**/city/construction',async route=>{await delay;await route.continue();});
  const wait=page.waitForRequest(r=>r.method()==='POST' && r.url().includes('/city/construction'));
  await construct.focus();
  await page.keyboard.press('Enter');
  await construct.evaluate(button=>button.click());
  await wait;
  assert.equal(posts.filter(p=>p.path.endsWith('/city/construction')).length,1);
  delayResolve();
  await page.waitForResponse(r=>r.url().includes('/city/construction')).catch(()=>{});
  await page.unroute('**/city/construction');
  const cancel=page.locator('.queue .queue-row button').filter({hasText:/cancel|anuluj/i});
  await cancel.waitFor({state:'visible'});
  await cancel.focus();
  await page.keyboard.press('Enter');
  await page.waitForResponse(r=>r.request().method()==='POST' && r.url().includes('/cancel'));
  await page.waitForFunction(()=>!document.querySelector('.queue .queue-row'));
  await waitCommandIdle(page);
  const cc=city.plots.find(p=>p.building==='command_center'&&p.unlocked);
  await page.locator('[data-plot="'+cc.number+'"] .trial-pin').click({force:true});
  const upgrade=page.locator('.trial-plot-panel button').filter({hasText:/Start upgrade|Rozpocznij rozbudowę/});
  await upgrade.waitFor({state:'visible',timeout:15000});
  for(let i=0;i<20 && !await upgrade.isEnabled();i++)await page.waitForTimeout(500);
  assert.ok(await upgrade.isEnabled(),'upgrade must be enabled after queue clears');
  await upgrade.click();
  await page.waitForResponse(r=>r.request().method()==='POST' && r.url().includes('/city/construction'));
  assert.ok(posts.filter(p=>p.path.endsWith('/city/construction')).length>=2,'real API: construction + upgrade');
  await page.locator('.trial-bar button').last().click();
  await joinWorld(page,'Polaris');
  await openTrial(page);
  await page.locator('.trial-panel-tabs button').first().click();
  await page.locator('.survival .secondary').click();
  await page.locator('.survival-editor').waitFor();
  const heatWait=page.waitForResponse(r=>r.request().method()==='POST' && r.url().includes('/city/survival'));
  await page.locator('.survival-editor button').filter({hasText:/save|zapisz/i}).click();
  await heatWait;
  console.log('gameplay OK',posts.map(p=>p.path.replace(/.*\/api\/v1/,'')));
}finally{await browser.close();server.httpServer.close();}