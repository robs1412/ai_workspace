// Read-only transfer verification: two independent invocations must succeed.
const {chromium}=require('/Users/werkstatt/playwright-scraper/node_modules/playwright');
const session=require('./onpay_session_bootstrap.cjs');
let stage='load_session';
async function verify(){
 const pending=process.argv.includes('--pending');
 const snapshot=pending?session.loadPending():session.loadVerified();
 if(!snapshot)throw Error('No staged session');
 stage='launch_browser';
 const browser=await chromium.launch({headless:true});
 try{
  stage='restore_session';
  const context=await browser.newContext({storageState:snapshot.state});
  const page=await context.newPage();
  stage='load_owner_profile';
  await page.goto('https://app.onpay.com/app/',{waitUntil:'domcontentloaded',timeout:45000});
  await page.waitForFunction(()=>{
   const t=document.body.innerText;
   return !!document.querySelector('#password_box,#verification_code_box')||(t.includes('KOVAL')&&t.includes('Owner'));
  },null,{timeout:20000});
  const text=await page.locator('body').innerText();
  stage=(await page.locator('#password_box').count())?'login_required':(await page.locator('#verification_code_box').count())?'mfa_required':'owner_profile_unverified';
  if(new URL(page.url()).origin!==session.ORIGIN||await page.locator('#password_box,#verification_code_box').count()
   ||!text.toLowerCase().includes(session.ACCOUNT)||!text.includes('KOVAL')||!text.includes('Owner'))throw Error('Owner profile not authenticated');
  session.saveVerified(await context.storageState());
  if(pending)session.consumePending();
  console.log(JSON.stringify({ok:true,account:session.ACCOUNT,company:'KOVAL Inc',owner_profile:true,business_writes:false}));
 }finally{await browser.close();}
}
if(require.main===module)verify().catch(()=>{console.error(JSON.stringify({ok:false,stage,authentication_verified:false,business_writes:false}));process.exitCode=1});
module.exports={verify};
