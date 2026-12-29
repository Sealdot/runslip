/* Build the bilingual product tour with Node and no third-party modules.
 * Keep text in the SVG so readers can zoom without losing detail. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const ink = '#092f30', pine = '#095c52', green = '#c2fa85', mist = '#f2f7f2';
const white = '#ffffff', slate = '#44655f', dim = '#b0d3ca', amber = '#ffd187';
const font = 'Arial, Helvetica, PingFang SC, Microsoft YaHei, sans-serif';
const esc = s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
const group = (s, transform, opacity = 1) => '<g transform="' + transform + '" opacity="' + opacity + '">' + s + '</g>';
const rect = (x,y,w,h,r,c) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${c}"/>`;
const dot = (x,y,r,c) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}"/>`;
const line = (d,c,w=2,attr='') => `<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" ${attr}/>`;
const text = (x,y,s,size,c,weight=500,anchor='start',face=font) =>
  `<text x="${x}" y="${y}" fill="${c}" font-family="${face}" font-size="${size}" font-weight="${weight}" text-anchor="${anchor}">${esc(s)}</text>`;
const icons = {
  person:'M0 -13a5.5 5.5 0 1 1 0 11a5.5 5.5 0 1 1 0 -11 M-11 11v-2q0 -6 11 -6t11 6v2z',
  code:'M-6 -8l-8 8 8 8M6 -8l8 8 -8 8M3 -12l-6 24',
  inspect:'M-3 -12a9 9 0 1 1 0 18a9 9 0 1 1 0 -18 M4 4l8 8',
  draft:'M-11 11l2 -7 15 -15q2 -2 5 1t1 4l-16 15zM3 -8l6 6',
  pause:'M-4 -7v14M4 -7v14',
  check:'M-9 0l6 6 12 -13',
  pass:'M-11 -4h20l-5 -5M11 4h-20l5 5',
  receipt:'M-9 -12h13l6 6v18h-19zM-4 -1h8M-4 5h6',
  queue:'M-10 -7h20M-10 0h14M-10 7h8'
};
const icon = (name,x,y,c,w=2.5) => group(line(icons[name],c,w),`translate(${x} ${y})`);
const full = () => 1;
const entry = (s,p) => group(s,`translate(0 ${(1-p)*9})`,p);

// Each picture is also a scene in the film. The optional progress callback
// reveals the same labels and paths in reading order.
function agents(t, progress=full) {
  let s = text(38,47,t('Atlas  /  Offline map','Atlas  /  离线地图'),24,white,700)
    + text(960,46,t('Example assignment','分工示例'),19,dim,500,'end')
    + line('M38 72H962','#32615c',1.5);
  s += dot(93,221,35,green) + icon('person',93,221,ink,3)
    + text(93,291,t('You','你'),23,white,700,'middle')
    + line('M128 221H238',green,3) + line('M229 214l9 7 -9 7',green,3)
    + rect(246,175,192,92,17,'#164c46')
    + text(342,214,'RunSlip',30,white,700,'middle')
    + text(342,245,t('Local plan','本地分工建议'),19,dim,500,'middle');
  const rows = [
    [114,'code','Codex',t('Build the reader','开发地图阅读器')],
    [221,'inspect','Devin',t('Check the frozen legend','核对冻结版图例')],
    [328,'draft','Antigravity',t('Draft release notes','起草更新说明')]
  ];
  rows.forEach(([y,symbol,agent,job], i) => {
    const p = progress(i);
    const d = `M438 221 C500 221 475 ${y} 546 ${y} H574`;
    s += line(d,'#42776c',2) + line(d,green,3,`pathLength="100" stroke-dasharray="${100*p} 105"`);
    s += entry(dot(602,y,27,'#215851') + icon(symbol,602,y,green)
        + text(650,y+8,agent,24,white,700) + text(650,y+36,job,21,dim),p);
  });
  return s;
}

function handoff(t, progress=full) {
  let s = text(38,47,t('Atlas  /  One change, two agents','Atlas  /  同一项改动，跨 AI 接力'),24,ink,700)
    + text(960,46,t('Example handoff','交接示例'),19,slate,500,'end');
  const nodes = [
    ['code',t('Develop','开发'),t('Agent A exports M17','AI 甲导出 M17')],
    ['pause',t('Pause','中断'),t('Check the original run','核对原任务和回执')],
    ['pass',t('Hand off','换人接续'),t('Agent B checks M17','AI 乙接手验证 M17')],
    ['check',t('Review','独立验收'),t('Reviewer checks proof','审阅者核验证据')]
  ];
  nodes.forEach(([symbol,label,note], i) => {
    const x=131+i*246, p=progress(i);
    if (i) s += line(`M${x-217} 124h187`,'#c5d8ce',3)
      + line(`M${x-217} 124h${182*p}`,pine,3)
      + entry(line(`M${x-43} 117l9 7 -9 7`,pine,3),p);
    s += entry(dot(x,124,29,i===1?amber:pine)+icon(symbol,x,124,i===1?ink:white,3)
      + text(x,201,label,25,ink,700,'middle') + text(x,236,note,18,slate,500,'middle'),p);
  });
  s += entry(rect(36,278,928,79,14,ink) + icon('receipt',77,317,green)
    + text(110,325,t('M17 handoff','M17 交接单'),22,green,700)
    + line('M292 299v37','#537a70',2)
    + text(321,325,t('Export confirmed. Can a tablet reopen the file offline?','已确认导出成功。待验证平板断网后能否重新打开。'),21,white),progress(2));
  return s;
}

function resources(t, progress=full) {
  let s = text(38,47,t('Two projects  /  One shared simulator','两个项目  /  一台共享模拟器'),24,ink,700)
    + text(960,46,t('Example schedule','排期示例'),19,slate,500,'end');
  const x=204, split=565;
  s += line('M204 94H954m-10 -7 10 7 -10 7',slate,2)
    + text(38,100,t('Time','时间'),19,slate)
    + line('M565 111V351','#9ebfb4',2,'stroke-dasharray="5 6"');
  const bars = [
    ['Atlas',129,x,355,pine,white,t('Test on simulator','占用模拟器测试')],
    ['Birch',214,split+6,383,pine,white,t('Test after release','归还后接手测试')],
    ['Birch',299,x,750,'#cbead8',ink,t('Draft documentation in parallel','并行撰写文档，无需占用模拟器')]
  ];
  bars.forEach(([name,y,left,w,bg,fg,label],i) => {
    const p=progress(i);
    s += text(38,y+38,name,24,ink,700) + rect(x,y,750,58,10,'#e1ebe5');
    if(i===1) s += entry(icon('queue',237,y+29,slate) + text(268,y+37,t('Waiting for simulator','等待模拟器'),20,slate),progress(0));
    s += rect(left,y,w*p,58,10,bg)
      + entry(text(left+w/2,y+37,label,21,fg,600,'middle'),Math.max(0,(p-.8)*5));
  });
  return s;
}

const scenes = [
  ['agents',agents,ink,'A local proposal for three coding agents','一个人用 RunSlip 协调三个 AI'],
  ['handoff',handoff,mist,'Resume an interrupted task using its evidence','凭原任务的证据接续工作'],
  ['resources',resources,mist,'Queue simulator tests while documentation continues','模拟器测试排队，文档工作并行']
];
function render(lang) {
  const t=(en,zh)=>lang==='zh'?zh:en;
  for (const [name,draw,color,en,zh] of scenes) {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="394" viewBox="0 0 1000 394" role="img" aria-labelledby="title" lang="${lang}"><title id="title">${t(en,zh)}</title>`
      + rect(0,0,1000,394,18,color) + draw(t) + '</svg>';
    fs.writeFileSync(path.join(__dirname,'../docs/assets',lang,name+'.svg'),svg.replaceAll('><','>\n<')+'\n');
  }
}
if (require.main === module) ['en','zh'].forEach(render);
module.exports = {ink,pine,green,mist,white,slate,dim,amber,group,rect,dot,line,text,icon,scenes};
