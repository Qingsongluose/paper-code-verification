// Replay measured evidence into the production renderer. No new execution/API trial.
const fs=require('fs'), path=require('path');
const {chromium}=require('playwright');
const root=process.cwd(), output=process.argv[2];
const summary=JSON.parse(fs.readFileSync(path.join(output,'summary.json'),'utf8'));
const names=['liblinear','bhtsne','GloVe','fastText','deepwalk','node2vec','CNN_sentence'];
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const checks=[];
 try{
  for(const row of summary.cases)for(const variant of ['control','mutant']){
   const dir=path.join(output,'PCV-'+String(row.index).padStart(2,'0'),variant);
   const audit=JSON.parse(fs.readFileSync(path.join(dir,'output-audit.json'),'utf8'));
   const result=JSON.parse(fs.readFileSync(audit.result,'utf8'));
   const draft=JSON.parse(fs.readFileSync(path.join(dir,'pi-proposal.json'),'utf8')).draft;
   const taskId='PCV-WEB-'+String(row.index).padStart(8,'0');
   const task={task_id:taskId,candidate:names[row.index-1],index:row.index,label:row.repository+' — test replay',mode:'saved',
    created_at:new Date().toISOString(),state:'completed',draft,result,output_audit:audit,
    verification_passed:['success','success_with_modifications'].includes(result.outcome)&&audit.artifact_checks_passed,
    limits:result.resource_limits,modifications:[],dockerfile:'Test replay of measured output evidence'};
   const context=await browser.newContext({viewport:{width:1440,height:1000}});
   const page=await context.newPage();
   await page.addInitScript(({id,name})=>{sessionStorage.setItem('pcv-task',id);sessionStorage.setItem('pcv-candidate',name)}, {id:taskId,name:task.candidate});
   await page.route('http://127.0.0.1:8765/**', async route=>{
    const url=new URL(route.request().url()), p=url.pathname;
    if(p==='/api/catalog')return route.fulfill({json:{candidates:[{index:row.index,candidate:task.candidate,label:task.label,description:'Recorded evidence replay',has_saved_plan:false}],tasks:[task],health:{docker:{ready:false},model:{ready:false}},token:'replay-only'}});
    if(p==='/api/catalog/'+taskId)return route.fulfill({json:task});
    if(p==='/api/catalog/'+taskId+'/logs')return route.fulfill({json:{}});
    const allowed={'/':'index.html','/index.html':'index.html','/catalog.js':'catalog.js','/catalog.css':'catalog.css'};
    if(allowed[p])return route.fulfill({path:path.join(root,'runtime_tests/ui',allowed[p])});
    return route.fulfill({status:404,body:''});
   });
   await page.goto('http://127.0.0.1:8765');
   await page.waitForFunction(()=>document.querySelector('#result-title').textContent.length>0);
   const title=await page.locator('#result-title').innerText();
   const expected=variant==='control'?(result.outcome==='success_with_modifications'?'Completed with recorded changes':'Test completed'):
     result.execution.run_exit_code!==0?'Program stopped':result.outcome==='partial'?'Only part completed':'Output check failed';
   const failures=await page.locator('#result-checks .fail').count();
   checks.push({repository:row.repository,variant,scope:'Browser rendering of recorded evidence; intercepted API responses',title,expected,failed_checks:failures,
       passed:title===expected&&(variant==='control'?failures===0:failures>0)});
   if(variant==='mutant')await page.screenshot({path:path.join(output,'PCV-'+String(row.index).padStart(2,'0')+'-mutant-page.png'),fullPage:true});
   await context.close();
  }
 }catch(error){checks.push({passed:false,error:String(error)});}
 finally{await browser.close();fs.writeFileSync(path.join(output,'browser-render-checks.json'),JSON.stringify(checks,null,2));}
 console.log(JSON.stringify(checks));process.exitCode=checks.every(c=>c.passed)?0:1;
})();
