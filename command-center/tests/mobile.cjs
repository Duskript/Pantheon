const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const vm = require('node:vm');

async function workerChecks() {
  const handlers = {}, removed = [], messages = [], notifications = [];
  const scope = 'https://test.invalid/cc/';
  const active = {url:scope, focused:true, visibilityState:'visible', postMessage:m=>messages.push(m)};
  const self = {
    addEventListener:(type,fn)=>handlers[type]=fn,
    clients:{matchAll:async()=>[active], claim:async()=>{}},
    registration:{scope,showNotification:async(_,opts)=>notifications.push(opts)}
  };
  const caches = {
    keys:async()=>['cc-shell-v4','cc-shell-v5','other-app'],
    delete:key=>removed.push(key),
    open:async()=>({match:async()=>true})
  };
  vm.runInNewContext(fs.readFileSync('static/sw.js','utf8'),{self,caches,URL});
  let pending;
  const event = {waitUntil:p=>pending=p};
  handlers.activate(event);
  await pending;
  assert.deepEqual(removed,['cc-shell-v4']);
  for (const [path,intercept] of [['api/events',false],['api/panel/email',false],['api/media/demo',false],
    ['static/app.js',true],['../static/app.js',false],['',true]]) {
    let response;
    handlers.fetch({request:{method:'GET',url:new URL(path,scope).href},respondWith:p=>response=p});
    assert.equal(!!(await response),intercept);
  }
  handlers.push(event);
  await pending;
  assert.equal(messages[0].type,'refresh-events');
  assert.equal(notifications[0].silent,true);
  active.focused=false;
  handlers.push(event);
  await pending;
  assert.equal(messages.length,1);
  assert.equal(notifications[1].silent,false);
  console.log('Worker scope, cache ownership and push checks passed');
}

async function eventChecks() {
  const source = fs.readFileSync('static/app.js','utf8');
  let events = [{panel:'email',id:1}], requests = 0;
  const played = [], listeners = {};
  const document = {hidden:false,hasFocus:()=>true,addEventListener:(k,f)=>listeners[k]=f};
  const context = {
    document,window:{addEventListener:()=>{}},AbortSignal,
    categories:{email:true,social:true,tasks:true},audio:{state:'running'},
    $:selector=>({value:selector.endsWith('tasks')?'silent':'ping'}),
    playTone:name=>played.push(name),
    fetch:async(path,opts)=>{
      requests++;
      assert.equal(path,'api/events');
      assert.equal(opts.cache,'no-store');
      return {ok:true,json:async()=>({events})};
    }
  };
  vm.runInNewContext(source.slice(source.indexOf('const seen ='),source.indexOf('async function openInitialPanel')),context);
  await context.pollEvents();
  assert.equal(played.length,0);
  events = [{panel:'email',id:2},{panel:'social',id:1},{panel:'tasks',id:1}];
  await Promise.all([context.pollEvents(),context.pollEvents()]);
  assert.equal(played.length,2);
  await context.pollEvents();
  assert.equal(played.length,2);
  assert.equal(requests,3);
  document.hidden=true;
  listeners.visibilitychange();
  events=[{panel:'email',id:3}];
  await context.pollEvents();
  assert.equal(requests,3);
  document.hidden=false;
  listeners.visibilitychange();
  await context.pollEvents();
  assert.equal(played.length,2);
  console.log('Event identity, coalescing, mute and visibility checks passed');
}

async function actionChecks() {
  const source = fs.readFileSync('static/app.js','utf8');
  const field = {dirty:true};
  const editor = {querySelectorAll:()=>[field]};
  const posts = [];
  let ok = false, refreshed = 0;
  const context = {
    navigator:{onLine:false},state:{busy:false,current:'tasks'},requestNumber:0,
    toast:()=>{},refreshNav:async()=>{},loadPanel:async()=>refreshed++,
    fetch:async(path,opts)=>{
      posts.push([path,JSON.parse(opts.body)]);
      return {ok:true,json:async()=>({ok})};
    }
  };
  vm.runInNewContext(source.slice(source.indexOf('async function dispatch'),source.indexOf('function startAutoRefresh')),context);
  const submit=()=>context.dispatch('tasks','save',{version:3},editor);
  await submit();
  assert.equal(posts.length,0);
  context.navigator.onLine=true;
  await Promise.all([submit(),submit()]);
  assert.deepEqual(posts,[['api/action',{panel:'tasks',action:'save',payload:{version:3}}]]);
  assert(field.dirty && !field.disabled);
  assert.equal(refreshed,0);
  ok=true;
  await submit();
  assert(!field.dirty && !field.disabled);
  assert.equal(refreshed,1);
  // An accepted write whose panel read-back fails stays locked so the operator
  // cannot repeat a send or invoice while status is ambiguous.
  context.loadPanel=async()=>false;
  field.dirty=true; field.disabled=false; posts.length=0;
  await submit();
  assert.equal(posts.length,1);
  assert(!field.dirty && field.disabled);
  assert(!source.includes('if (!$(\"#main :focus\")) loadPanel'));
  console.log('Offline, duplicate submission, rejection, success and refresh-failure checks passed');
}

(async () => {
  await actionChecks();
  await workerChecks();
  await eventChecks();
  const browser = await chromium.launch({executablePath:'/usr/bin/google-chrome'});
  try {
    const page = await browser.newPage({viewport:{width:390,height:800}, serviceWorkers:'block'});
    page.setDefaultTimeout(3000);
    const errors = [], posts = [];
    page.on('pageerror', e => errors.push(e.message));
    let events = [{panel:'email',id:'a'}];
    const panels = ['now','email','social','tasks','invoices','prospecting','custom'].map(id=>({id,title:id,badge:2}));
    const blocks = [
      {type:'table',columns:['Owner','Record'],rows:[['A','x'.repeat(120)]]},
      {type:'form',action:'save',confirm:true,confirmText:'Review?',payload:{version:3},fields:[
        {name:'body',label:'Body',type:'textarea',value:'initial',required:true},
        {name:'choice',label:'Choice',type:'select',required:true,options:[{label:'First',value:'one'}]}]},
      {type:'cards',items:[{title:'Test',image_url:'test.png',image_alt:'Example',actions:[{kind:'prompt',label:'Reply',action:'reply'}]}]}
    ];
    await page.route('**/*',route=>{
      const req = route.request(), url = new URL(req.url());
      if (!url.href.startsWith('https://test.invalid/cc/')) return route.abort();
      const path = url.pathname.slice(4);
      if (['','static/app.js','static/styles.css'].includes(path))
        return route.fulfill({path:path || 'static/index.html'});
      if (path==='api/panels') return route.fulfill({json:{panels}});
      if (path==='api/events') return route.fulfill({json:{events}});
      if (path==='api/action') {
        posts.push(req.postDataJSON());
        return route.fulfill({json:{ok:false,message:'Rejected'}});
      }
      if (path.startsWith('api/panel/')) return route.fulfill({json:{id:path.slice(10),title:path.slice(10),blocks}});
      return route.abort();
    });
    await page.addInitScript(()=>{
      window.notes = [];
      const start = OscillatorNode.prototype.start;
      OscillatorNode.prototype.start = function(...args){ notes.push(this.frequency.value); return start.apply(this,args); };
    });
    await page.goto('https://test.invalid/cc/');
    const el = s=>page.locator(s);
    await el('main h2').waitFor();
    assert.equal(await el('#nav').isVisible(),false);
    await el('#menu').click();
    await el('#nav').waitFor();
    assert.equal(await el('[aria-current=page] .badge').innerText(),'2');
    await page.goBack();
    await el('#nav').waitFor({state:'hidden'});
    assert.equal(await el('main h2').innerText(),'now');
    await page.setViewportSize({width:320,height:700});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=320));
    assert.equal(await el('td').first().evaluate(e=>getComputedStyle(e).display),'grid');
    await el('#menu').click();
    await page.keyboard.press('Escape');
    await el('#nav').waitFor({state:'hidden'});
    await el('#menu').click();
    await page.mouse.click(310,200);
    await el('#nav').waitFor({state:'hidden'});
    await el('#menu').click();
    await el('[data-id=email]').click();
    await page.waitForURL('**/#email');
    await el('img[alt=Example]').waitFor({state:'attached'});
    assert.equal(await el('textarea').inputValue(),'initial');
    assert(!await el('form').evaluate(f=>f.checkValidity()));
    await el('textarea').fill('draft');
    await el('form select').selectOption('one');
    await el('.prompt-row input').fill('pending');
    await Promise.all([page.waitForResponse(/refresh=1/),el('#refresh-btn').click()]);
    page.once('dialog',d=>{assert.equal(d.message(),'Review?');return d.accept()});
    await el('[type=submit]').click();
    await el('.toast.show').waitFor();
    assert.deepEqual(posts,[{panel:'email',action:'save',payload:{version:3,body:'draft',choice:'one'}}]);
    assert.equal(await el('.prompt-row input').inputValue(),'pending');
    await el('#bell').click();
    const choice=el('#tone-email');
    assert.equal(await choice.inputValue(),'silent');
    await choice.selectOption('chime');
    await el('[aria-label="Preview Email"]').click();
    assert(await page.evaluate(()=>notes.length>0));
    await page.reload();
    await el('main h2').waitFor();
    assert.equal(await el('main h2').innerText(),'email');
    await el('#bell').click();
    assert.equal(await choice.inputValue(),'chime');
    await el('#tone-social').selectOption('ping');
    await page.keyboard.press('Escape');
    const poll=()=>page.evaluate(async()=>{await pollEvents();return notes.length});
    await poll();
    events=[{panel:'email',id:'b'},{panel:'social',id:'a'}];
    await page.waitForFunction(()=>audio?.state==="running");
    const count=await poll();
    assert.equal(count,3);
    assert.equal(await poll(),count);
    await page.setViewportSize({width:1200,height:800});
    await el('#nav').waitFor();
    assert(!await el('#menu').isVisible());
    assert.deepEqual(errors,[]);
    console.log('Mobile, desktop, forms and sound checks passed');
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
