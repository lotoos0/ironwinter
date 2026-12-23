// Compare classic City screen DOM (not city-trial) before/after shared extraction.
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {chromium} from 'playwright';
import {createRequire} from 'node:module';

const fixture=JSON.parse(readFileSync('tools/ui01/fixtures/classic-city-nordhafen.json','utf8'));
mkdirSync('output/playwright/ui-03g/parity',{recursive:true});
const server=await createRequire(import.meta.url)('../../apps/web/node_modules/vite').preview({
  configFile:false,root:'output',build:{outDir:'ui-03a-dist'},
  preview:{host:'127.0.0.1',port:4288,strictPort:true},
});
const browser=await chromium.launch({channel:'msedge',args:['--no-proxy-server']});
try{
  for(const lang of ['pl','en']){
    const page=await browser.newPage({viewport:{width:1672,height:941}});
    await page.route('**/api/v1/worlds/*/city',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(fixture)}));
    await page.route('**/api/v1/worlds/*/season',route=>route.fulfill({status:200,contentType:'application/json',
      body:JSON.stringify({phase:'winter',end_us:fixture.clock.game_us+86400000000,successor_id:null,archived:false})}));
    await page.goto('http://127.0.0.1:4288/');
    await page.locator('.language select').selectOption(lang);
    await page.evaluate(()=>{localStorage.setItem('ironwinter-world:'+document.querySelector('.identity span')?.textContent,fixture.world.id);});
    await page.evaluate((id)=>{localStorage.setItem('ironwinter-world:test@example.com',id);},fixture.world.id);
    await page.goto('http://127.0.0.1:4288/');
    await page.locator('.plot-grid').waitFor({timeout:15000});
    const digest=createHash('sha256').update(await page.locator('.city-layout').innerHTML()).digest('hex');
    writeFileSync('output/playwright/ui-03g/parity/classic-'+lang+'.sha256',digest+'\n');
    await page.screenshot({path:'output/playwright/ui-03g/parity/classic-'+lang+'.png',fullPage:true});
    await page.close();
  }
}finally{await browser.close();server.httpServer.close();}
console.log('classic parity snapshots written to output/playwright/ui-03g/parity/');