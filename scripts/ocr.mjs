import { createRequire } from "node:module";
import path from "node:path";
import { copyFile, readFile } from "node:fs/promises";
import { createWorker, OEM, PSM } from "tesseract.js";

const require=createRequire(import.meta.url);
const language=path.dirname(require.resolve("@tesseract.js-data/eng/package.json"));
const folder=path.resolve(process.argv[2]);
const manifest=JSON.parse(await readFile(path.join(folder,"render.json"),"utf8"));
const worker=await createWorker("eng",OEM.LSTM_ONLY,{
  langPath:path.join(language,"4.0.0_best_int"),
  cacheMethod:"none",
  gzip:true,
});

function evidence(tsv,page){
  const grouped=new Map();
  for(const entry of tsv.split("\n").slice(1)){
    const [level, , block, para, line, , left, top, width, height, conf, ...rest]=entry.split("\t");
    const word=rest.join(" ").trim();
    if(level!=="5" || !word || Number(conf)<0) continue;
    const key=[block,para,line].join("/");
    const [x,y,w,h]=[left,top,width,height].map(Number);
    const previous=grouped.get(key)??{words:[],x,y,right:x+w,bottom:y+h,confidences:[]};
    previous.words.push(word);
    previous.x=Math.min(previous.x,x); previous.y=Math.min(previous.y,y);
    previous.right=Math.max(previous.right,x+w); previous.bottom=Math.max(previous.bottom,y+h);
    previous.confidences.push(Number(conf));
    grouped.set(key,previous);
  }
  return [...grouped.values()].map(r=>({
    text:r.words.join(" ").slice(0,380),
    confidence:Math.min(...r.confidences)/100,
    x:Math.max(0,r.x)/page.width,y:Math.max(0,r.y)/page.height,
    width:(Math.min(r.right,page.width)-Math.max(0,r.x))/page.width,
    height:(Math.min(r.bottom,page.height)-Math.max(0,r.y))/page.height,
  })).filter(line=>line.width>0&&line.height>0).sort((a,b)=>a.y-b.y||a.x-b.x).slice(0,350);
}

function quality(lines){
  const marker=/\b(invoice|receipt|date|purchase order|currency|subtotal|supplier|total)\b/iu;
  return lines.reduce((sum,row)=>sum+row.confidence+(marker.test(row.text)?4:0),0);
}

try{
  await worker.setParameters({tessedit_pageseg_mode:PSM.SPARSE_TEXT});
  const result=[];
  for(const [index,options] of manifest.entries()){
    let best;
    for(const option of options){
      if(!/^\d+-\d+\.png$/u.test(option.name)) throw new Error("Invalid staged image name.");
      const source=path.join(folder,option.name);
      const response=await worker.recognize(await readFile(source),{},{tsv:true,text:false});
      const lines=evidence(response.data.tsv??"",option);
      const score=quality(lines);
      if(!best||score>best.score) best={score,lines,source,option};
      if(score>=20) break;
    }
    const {width,height,orientation}=best.option;
    await copyFile(best.source,path.join(folder,index+".png"));
    result.push({width,height,orientation,lines:best.lines});
  }
  process.stdout.write(JSON.stringify(result));
} finally{
  await worker.terminate();
}
