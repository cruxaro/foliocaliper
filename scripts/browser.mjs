import assert from "node:assert/strict";
import {randomBytes} from "node:crypto";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {mkdir, readFile} from "node:fs/promises";
import path from "node:path";
import readline from "node:readline";
import {chromium} from "playwright";

const password=randomBytes(18).toString("base64url");
const fixture=spawn("uv",["run","--locked","--no-sync","python","-m","scripts.browser_fixture"],{
  env:{...process.env,FOLIOCALIPER_TEST_PASSWORD:password},stdio:["ignore","pipe","inherit"],
});
const out=process.env.FOLIOCALIPER_BROWSER_OUTPUT??"artifacts/browser";
let browser;
try{
  const [line]=await Promise.race([
    once(readline.createInterface({input:fixture.stdout}),"line"),
    once(fixture,"exit").then(()=>{throw new Error("Document fixture exited");}),
    new Promise((_,reject)=>setTimeout(()=>reject(new Error("Document fixture timeout")),14000).unref()),
  ]);
  const {url,bad_total}=JSON.parse(line);
  await mkdir(out,{recursive:true});
  browser=await chromium.launch(process.env.FOLIOCALIPER_CHROME?{executablePath:process.env.FOLIOCALIPER_CHROME}:{});
  const desk={baseURL:url,viewport:{width:1440,height:1050}};
  async function login(name,options={}){
    const ctx=await browser.newContext({...desk,...options});
    const page=await ctx.newPage();
    await page.goto("/signin");
    await page.getByLabel("Username").fill(name);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button",{name:"Sign in"}).click();
    await page.getByRole("heading",{name:"Document desk"}).waitFor();
    return page;
  }
  const author=await login("ana");
  await author.getByLabel("PDF, PNG or JPEG").setInputFiles(bad_total);
  await author.getByRole("button",{name:"Queue document"}).click();
  await author.getByRole("heading",{name:"bad-total.pdf"}).waitFor();
  const doc=author.url();
  for(let i=0;i<28;i++){
    if(await author.getByRole("heading",{name:"Extracted fields"}).isVisible()) break;
    await new Promise(resolve=>setTimeout(resolve,300));
    await author.reload();
  }
  await author.getByText("Subtotal plus tax does not equal the total").waitFor();
  const extracted=author.getByRole("table").getByRole("row",{name:/Total 130.60/u});
  await extracted.getByRole("link").first().click();
  await author.getByText("Selected line",{exact:true}).waitFor();
  await author.screenshot({path:path.join(out,"exception-desktop.png"),fullPage:true});
  await author.getByLabel("Field",{exact:true}).selectOption("total");
  await author.getByLabel("Correct value").fill("129.60");
  const evidence=await extracted.getByRole("link").first().textContent();
  await author.getByLabel("Evidence line").selectOption(evidence.trim());
  await author.getByLabel("Correction note").fill("Reconciled subtotal and tax with the supplier record.");
  await author.getByRole("button",{name:"Save correction"}).click();
  await author.getByText("No matching or arithmetic exceptions.").waitFor();
  const reviewer=await login("dina");
  await reviewer.goto(doc);
  await reviewer.getByLabel("Review note").fill("Confirmed corrected amount in the reconciliation.");
  await reviewer.getByRole("button",{name:"Approve document"}).click();
  await reviewer.getByText("approved",{exact:true}).first().waitFor();
  const exported=await reviewer.request.get("/api/approved");
  assert.equal((await exported.json()).documents[0].fields.total.value,12960);
  const axe=await readFile(new URL("../node_modules/axe-core/axe.min.js",import.meta.url),"utf8");
  const mobile=await login("dina",{bypassCSP:true,viewport:{width:390,height:844}});
  async function audit(){
    await mobile.addScriptTag({content:axe});
    const result=await mobile.evaluate(async()=>window.axe.run({
      runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa"]},
    }));
    assert.deepEqual(result.violations.map(x=>x.id),[]);
  }
  await audit();
  await mobile.goto(doc);
  await audit();
  assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth),390);
  await mobile.screenshot({path:path.join(out,"approved-mobile.png"),fullPage:true});
  console.log("Chromium document ingestion, correction, approval and export passed. Two axe checks passed.");
}finally{
  if(browser) await browser.close();
  fixture.kill("SIGTERM");
  if(fixture.exitCode===null && fixture.signalCode===null) await once(fixture,"exit");
}
