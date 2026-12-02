// WebQuiz revision-monitor regression checks, using the production runtime.
// Copyright (C) Andrew Mathas. GNU General Public License, version 3 or later.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(process.argv[2],'utf8').replace(
 '    // Existing HTML uses these handlers by name.',
 '    window.testRevision = revisionMonitor;\n    // Existing HTML uses these handlers by name.');
const old='a'.repeat(64), next='b'.repeat(64);
function fixture({version=old,ready=true,href='https://example.test/course/quiz.html?theme=blue#question2',bad=false,blocked=false,etag=null}={}) {
 const events={},redirects=[],requests=[],warnings=[],intervals=[];
 const document={hidden:false,forms:{},documentElement:{dataset:{}},getElementById:()=>null,
 querySelector:()=>null,createElement:()=>({setAttribute(){},style:{}}),body:{appendChild:w=>warnings.push(w)},
 addEventListener:(name,f)=>events['doc:'+name]=f};
 const page=vm.createContext({URL,AbortController,setTimeout,clearTimeout,console,document,
 location:{href,replace:url=>{if(blocked)throw Error('navigation blocked');redirects.push(url);}},addEventListener:(name,f)=>events[name]=f,
 setInterval:(fn,ms)=>{intervals.push({fn,ms});return 1;},
 DOMParser:class {parseFromString(html){assert.ok(!html.includes('<img'));return {querySelector:()=>{
 const match=/content="([^"]*)"/.exec(html);return match?{content:match[1]}:null;}};}},
 fetch:async(url,options)=>{requests.push({url,options});if(bad)throw Error('offline');
 const unchanged=etag && !etag.startsWith('W/') && requests.length>1;
 return {ok:!unchanged,status:unchanged?304:200,headers:{get:()=>etag},text:async()=>{
 if(unchanged)throw Error('304 body must not be read');return ready?
 `<meta name="version" content="99.0"><meta name="webquiz-data-version" content="${version}"><img src="unused.png">`:'old page';}};}});
 page.window=page;vm.runInContext(source,page);
 const monitor=page.testRevision('quiz/wq-'+old+'.js');
 return {monitor,events,redirects,requests,warnings,intervals,page};
}
(async()=>{
 assert.equal(fixture({href:'not a URL'}).monitor,null);
 let f=fixture();assert.equal(await f.monitor.check(),false);assert.equal(f.redirects.length,0);
 f=fixture({version:next});assert.equal(await f.monitor.check(),true);
 const target=new URL(f.redirects[0]);assert.equal(target.searchParams.get('webquiz-version'),next);
 assert.equal(target.searchParams.get('theme'),'blue');assert.equal(target.hash,'#question2');
 assert.equal(await f.monitor.check(),false);assert.equal(f.redirects.length,1);
 assert.ok(f.requests.every(r=>r.options.cache==='no-store'));
 f=fixture({etag:'"strong"'});await f.monitor.check();await f.monitor.check();
 assert.deepEqual(f.requests.map(r=>r.options.headers['If-None-Match']),[undefined,'"strong"']);
 f=fixture({etag:'W/"weak"'});await f.monitor.check();await f.monitor.check();
 assert.deepEqual(f.requests.map(r=>r.options.headers['If-None-Match']),[undefined,undefined]);
 f=fixture({version:next,ready:false});assert.equal(await f.monitor.check(),false);assert.equal(f.redirects.length,0);
 f=fixture({version:next,href:'https://example.test/course/quiz.html?webquiz-version='+next});
 assert.equal(await f.monitor.check(),true);assert.equal(f.redirects.length,0);assert.equal(f.warnings.length,1);
 assert.equal(f.page.document.documentElement.dataset.webquizStatus,'webquiz_failed');
 f=fixture({version:next,blocked:true});assert.equal(await f.monitor.check(),true);assert.equal(f.warnings.length,1);
 for(const options of [{bad:true},{version:'https://evil.test/'},{version:null}]) {
  f=fixture(options);assert.equal(await f.monitor.check(),false);assert.equal(f.redirects.length,0);
 }
 f=fixture();f.page.document.hidden=true;await f.monitor.check();assert.equal(f.requests.length,0);
 f.monitor.start();assert.equal(f.intervals[0].ms,60000);
 assert.ok(f.events.focus&&f.events.pageshow&&f.events['doc:visibilitychange']);
 console.log('Revision reload, publication window, cache guard, offline and lifecycle checks passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
