/** Local Open XML export of user-visible chat material. No external relationships. */
type Source = {id:string; title:string; provider?:string; asof?:string;datasetId?:string};
type Input = {question:string; markdown:string; model:string; sources:Source[]; date?:Date};
const encoder = new TextEncoder();
const escape = (s:string) => s.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g,'')
  .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');

function crc32(bytes:Uint8Array) {
  let value=0xffffffff;
  for(const b of bytes) {
    value^=b;
    for(let j=0;j<8;j++)value=(value>>>1)^((value&1)?0xedb88320:0);
  }
  return (value^0xffffffff)>>>0;
}

function packageParts(parts:Record<string,string>) {
  const files:Uint8Array<ArrayBuffer>[]=[];
  const directory:Uint8Array<ArrayBuffer>[]=[];
  let offset=0;
  // Store UTF-8 parts uncompressed. All filenames are constants in this module.
  for(const [path,xml] of Object.entries(parts)) {
    const name=encoder.encode(path);
    const data=encoder.encode('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'+xml);
    const crc=crc32(data);
    const header=new ArrayBuffer(30);
    const h=new DataView(header);
    h.setUint32(0,0x04034b50,true);h.setUint16(4,20,true);h.setUint16(6,0x800,true);
    h.setUint16(12,33,true);h.setUint32(14,crc,true);
    h.setUint32(18,data.length,true);h.setUint32(22,data.length,true);h.setUint16(26,name.length,true);
    const index=new ArrayBuffer(46);const d=new DataView(index);
    d.setUint32(0,0x02014b50,true);d.setUint16(4,20,true);
    new Uint8Array(index).set(new Uint8Array(header,4),6);
    d.setUint32(42,offset,true);
    files.push(new Uint8Array(header),name,data);
    directory.push(new Uint8Array(index),name);
    offset+=30+name.length+data.length;
  }
  const end=new ArrayBuffer(22);
  const tail=new DataView(end);
  tail.setUint32(0,0x06054b50,true);
  tail.setUint16(8,directory.length/2,true);tail.setUint16(10,directory.length/2,true);
  tail.setUint32(12,directory.reduce((n,part)=>n+part.length,0),true);tail.setUint32(16,offset,true);
  return new Blob([...files,...directory,end],{type:'application/vnd.openxmlformats-officedocument.wordprocessingml.document'});
}

const blue='2D1FD1',ink='16182B',rust='A4432C';
function run(text:string,size:number,color:string,bold=false,cite=false) {
  return '<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:eastAsia="Microsoft YaHei"/>'+
    (bold?'<w:b/>':'')+'<w:color w:val="'+color+'"/><w:sz w:val="'+size+'"/>'+
    (cite?'<w:vertAlign w:val="superscript"/>':'')+'</w:rPr><w:t xml:space="preserve">'+escape(text)+'</w:t></w:r>';
}

function paragraph(text:string,size=21,color=ink,bold=false,background='',level=-1) {
  const props=(level<0?'':'<w:keepNext/>')+
    (background?'<w:shd w:fill="'+background+'"/>':'')+
    '<w:spacing w:before="'+(level<0?45:225)+'" w:after="100" w:line="330" w:lineRule="auto"/>'+
    (level<0?'':'<w:outlineLvl w:val="'+level+'"/>');
  const items=text.replace(/\[([^\]]+)\]\((?:https?:\/\/|#)[^)]*\)/g,'$1').split(/(\[S\d+\]|\*\*[^*]+\*\*)/);
  return '<w:p><w:pPr>'+props+'</w:pPr>'+items.map(part=>{
    if(/^\[S\d+\]$/.test(part))return run(part.replace('S',''),16,blue,true,true);
    return run(part.replace(/\*\*/g,''),size,color,bold||part.startsWith('**'));
  }).join('')+'</w:p>';
}

const cells=(line:string)=>line.trim().replace(/^\||\|$/g,'').split('|').map(v=>v.trim());
function table(rows:string[][]) {
  const n=Math.max(...rows.map(row=>row.length));
  const width=Math.floor(9000/n);
  return '<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/></w:tblPr><w:tblGrid>'+
    '<w:gridCol w:w="'.concat(String(width),'"/>').repeat(n)+'</w:tblGrid>'+
    rows.map((row,i)=>'<w:tr><w:trPr><w:cantSplit/>'+(i===0?'<w:tblHeader/>':'')+'</w:trPr>'+
      Array.from({length:n},(_,j)=>'<w:tc><w:tcPr><w:tcW w:w="'+width+'" w:type="dxa"/><w:shd w:fill="'+
        (i===0?ink:i%2?'FFFFFF':'F6F6F3')+'"/></w:tcPr>'+paragraph(row[j]||'',18,i===0?'FFFFFF':ink,!i)+'</w:tc>').join('')+
        '</w:tr>').join('')+'</w:tbl>';
}

export function wordDocument(input:Input) {
  const title=(input.markdown.match(/^#\s+(.+)$/m)?.[1]||input.question).replace(/\*\*/g,'');
  const date=(input.date||new Date()).toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'});
  let md=input.markdown.replace(/^#\s+.+$/m,'').trim();
  input.sources.forEach((s,i)=>{
    const n=/^S\d+$/.test(s.id)?s.id:'S'+(i+1);
    for(const key of [s.id,s.datasetId?'dataset:'+s.datasetId:''])if(key)md=md.replaceAll('['+key+']','['+n+']');
  });
  const body=[paragraph('FinGPT   ·   金融工程分析工作台',22,blue,true),
    paragraph('RESEARCH REPORT    研究报告',18,blue,true),paragraph(title,42,ink,true)];
  if(input.question!==title)body.push(paragraph(input.question,22,'4A4D63'));
  body.push(paragraph([date,input.model,'FinGPT 投研 Agent'].filter(Boolean).join('     '),19,'6B6E80'),
    '<w:p><w:r><w:br w:type="page"/></w:r></w:p>');
  let tint='';
  const lines=md.split(/\r?\n/);
  for(let i=0;i<lines.length;i++){
    const line=lines[i].trim();
    if(!line)continue;
    if(line.includes('|') && /^\|?\s*:?-{3,}/.test(lines[i+1]||'') && lines[i+1].includes('|')){
      const rows=[cells(line)];i++;
      while(i+1<lines.length && lines[i+1].includes('|'))rows.push(cells(lines[++i]));
      body.push(table(rows));continue;
    }
    const h=line.match(/^(#{1,4})\s+(.+)/);
    if(h){
      const lvl=Math.max(0,h[1].length-2);
      if(!lvl)tint=/风险/.test(h[2])?'FBF3F0':/核心|投资建议/.test(h[2])?'F1F0FC':'';
      body.push(paragraph(h[2],lvl?23:29,tint==='FBF3F0'?rust:lvl?blue:ink,true,tint,lvl));
    } else if(line!=='---')body.push(paragraph(line.replace(/^[-*] /,'• '),21,ink,false,tint));
  }
  if(input.sources.length && !/^##\s+.*(?:来源|参考)/m.test(md)){
    body.push(paragraph('参考来源',28,ink,true,'',0));
    input.sources.forEach((s,i)=>body.push(paragraph('['+(/^S\d+$/.test(s.id)?s.id:'S'+(i+1))+'] '+
      [s.title,s.provider,s.asof].filter(Boolean).join(' · '),18,'4A4D63')));
  }
  const word='http://schemas.openxmlformats.org/wordprocessingml/2006/main';
  const rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
  const rels=(type:string,target:string)=>'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="'+rel+'/'+type+'" Target="'+target+'"/></Relationships>';
  const types='application/vnd.openxmlformats-officedocument.wordprocessingml.';
  return packageParts({
    '[Content_Types].xml':'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="'+types+'document.main+xml"/><Override PartName="/word/footer1.xml" ContentType="'+types+'footer+xml"/></Types>',
    '_rels/.rels':rels('officeDocument','word/document.xml'),
    'word/_rels/document.xml.rels':rels('footer','footer1.xml'),
    'word/footer1.xml':'<w:ftr xmlns:w="'+word+'"><w:p>'+run('FinGPT  ·  研究报告     ',17,'6B6E80')+'<w:fldSimple w:instr="PAGE"/></w:p></w:ftr>',
    'word/document.xml':'<w:document xmlns:w="'+word+'" xmlns:r="'+rel+'"><w:body>'+body.join('')+
      '<w:sectPr><w:footerReference w:type="default" r:id="rId1"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1248" w:bottom="1134" w:left="1248" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr></w:body></w:document>',
  });
}
