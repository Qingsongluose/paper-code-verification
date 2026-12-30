// Browser assertions against real saved Docker outcomes from the isolated campaign.
const fs=require('fs');
const path=require('path');
const {chromium}=require('playwright');
const output=process.argv[2];
const cases=JSON.parse(fs.readFileSync(path.join(output,'summary.json'),'utf8')).cases;
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  const checks=[];
  try {
    for(const row of cases){
      await page.goto('http://127.0.0.1:8765');
      await page.evaluate(id=>{sessionStorage.setItem('pcv-candidate','liblinear');sessionStorage.setItem('pcv-task',id)},row.task_id);
      await page.reload();
      await page.waitForFunction(id=>document.querySelector('#task-id').textContent===id,row.task_id);
      if(row.case==='invalid_plan'){
        await page.getByText('Inspect Dockerfile and structured plan',{exact:true}).click();
        await page.locator('#draft-json').fill(JSON.stringify(row.invalid_draft,null,2));
        await page.locator('#edit-reason').fill('Synthetic missing input test through the webpage');
        await page.locator('#save-plan').click();
        await page.waitForFunction(()=>document.querySelector('#page-error').textContent.length>0);
        checks.push({case:row.case,error:await page.locator('#page-error').innerText(),passed:await page.locator('#result-section').isHidden()});
      } else {
        const title=await page.locator('#result-title').innerText();
        let downloaded;
        await page.locator('#downloads a').filter({hasText:'JSON evidence'}).click({trial:true});
        const [download]=await Promise.all([page.waitForEvent('download'),page.locator('#downloads a').filter({hasText:'JSON evidence'}).click()]);
        const filename=path.join(output,row.case+'-browser-download.json');
        await download.saveAs(filename);downloaded=JSON.parse(fs.readFileSync(filename,'utf8'));
        const expected=JSON.parse(fs.readFileSync(path.join(output,row.case+'-download.json'),'utf8'));
        const runtime=await page.locator('#budget-runtime').innerText();
        checks.push({case:row.case,title,runtime,passed:title===row.expected_title && runtime===expected.result.resource_limits.timeout_seconds+' seconds' && JSON.stringify(downloaded.result)===JSON.stringify(expected.result)});
      }
      await page.screenshot({path:path.join(output,row.case+'-page.png'),fullPage:true});
    }
    const failed=cases.find(row=>row.case==='run_failure');
    await page.evaluate(id=>sessionStorage.setItem('pcv-task',id),failed.task_id);
    await page.reload();
    await page.waitForFunction(id=>document.querySelector('#task-id').textContent===id,failed.task_id);
    await page.locator('#retry-plan').click();
    await page.waitForFunction(id=>document.querySelector('#task-id').textContent!==id && document.querySelector('#task-state').textContent==='Ready for review',failed.task_id);
    const retryId=await page.locator('#task-id').innerText();
    const retry=await page.evaluate(id=>fetch('/api/catalog/'+id).then(r=>r.json()),retryId);
    checks.push({case:'retry',task_id:retryId,passed:retryId!==failed.task_id && retry.approval===null && !retry.result && retry.source_task_id===failed.task_id});
    await page.screenshot({path:path.join(output,'retry-page.png'),fullPage:true});
  } catch(error){ checks.push({passed:false,error:String(error)}); }
  finally {fs.writeFileSync(path.join(output,'browser-checks.json'),JSON.stringify(checks,null,2));await browser.close();}
  console.log(JSON.stringify(checks));process.exitCode=checks.every(c=>c.passed)?0:1;
})();
