import fs from 'node:fs';
import {spawnSync} from 'node:child_process';
const W=270,H=300,N=W*H;
const src=Object.fromEntries(fs.readdirSync('source').filter(f=>f.endsWith('.rgba')).map(f=>[f.slice(0,-5),fs.readFileSync('source/'+f)]));
const normal=src.normal;
const order=['hair_back','face','body','nose','cheeks','brows','eyes','mouth','glasses','hair_front','accessory'];
const polygon=(x,y,p)=>{let inside=false;for(let a=0,b=p.length-1;a<p.length;b=a++){let [ax,ay]=p[a],[bx,by]=p[b];if((ay>y)!=(by>y)&&x<(bx-ax)*(y-ay)/(by-ay)+ax)inside=!inside;}return inside;};
const facePoly=[[150,35],[164,46],[173,61],[182,82],[191,99],[202,112],[208,133],[211,142],[204,150],[195,153],[187,165],[174,176],[149,191],[132,188],[112,178],[100,167],[94,157],[85,155],[80,149],[79,139],[84,128],[89,115],[98,103],[108,97],[115,84],[120,66],[127,45],[138,35]];
const torsoPoly=[[0,224],[53,215],[83,207],[100,212],[119,210],[126,192],[169,190],[172,209],[193,211],[215,213],[240,219],[270,223],[270,300],[0,300]];
const leftLock=[[73,177],[82,187],[96,197],[105,204],[108,215],[111,227],[108,236],[101,240],[91,241],[95,234],[98,225],[97,216],[88,210],[76,207],[63,198]];
const rightLock=[[207,180],[202,194],[197,205],[192,213],[187,223],[187,233],[192,240],[201,242],[197,236],[193,228],[196,220],[203,215],[213,209],[226,196]];
const rearL=[[83,150],[101,164],[124,187],[126,205],[116,213],[107,215],[104,203],[92,200],[86,191],[79,181],[78,164]];
const rearR=[[167,188],[194,153],[208,152],[212,167],[205,190],[198,201],[185,213],[178,211],[170,205]];
const flower=[[19,133],[26,113],[39,103],[39,92],[32,85],[31,77],[38,62],[45,58],[47,47],[53,46],[57,37],[65,38],[73,30],[83,26],[91,31],[95,38],[89,47],[84,47],[88,58],[89,67],[83,77],[76,82],[76,92],[76,104],[70,112],[63,113],[57,108],[52,112],[50,130],[52,153],[44,159],[39,151],[30,162],[19,150]];
const glassesPoly1=[[87,130],[90,134],[96,141],[102,145],[110,147],[119,147],[128,143],[133,138],[136,132],[138,132],[136,140],[130,147],[120,150],[109,150],[99,147],[92,141]];
const glassesPoly2=[[153,121],[156,129],[162,136],[169,140],[178,141],[187,138],[195,132],[200,123],[202,123],[201,132],[195,139],[187,143],[177,144],[168,142],[160,138],[154,131]];
const rect=(x,y,l,t,r,b)=>x>=l&&x<=r&&y>=t&&y<=b;
let labels=new Array(N);
for(let y=0;y<H;y++)for(let x=0;x<W;x++){let k;const p=(poly)=>polygon(x+.5,y+.5,poly);
  if(p(flower))k='accessory';
  else if(rect(x,y,143,137,150,146))k='nose';
  else if(rect(x,y,135,119,153,125)||p(glassesPoly1)||p(glassesPoly2))k='glasses';
  else if(rect(x,y,90,73,197,98))k='brows';
  else if(rect(x,y,88,99,204,151))k='eyes';
  else if(rect(x,y,126,149,166,180))k='mouth';
  else if(p(leftLock)||p(rightLock))k='hair_front';
  else if(p(facePoly))k='face';
  else if(p(torsoPoly)||y>=241)k='body';
  else if(p(rearL)||p(rearR))k='hair_back';
  else k='hair_front';
  labels[y*W+x]=k;
}
const layers={};
const paint=(name,label,source=normal,opts={})=>{
 const b=Buffer.alloc(N*4);
 for(let i=0;i<N;i++){
  if(labels[i]!==label)continue;
  let p=i*4,x=i%W,y=Math.floor(i/W);
  let t=opts.weight?opts.weight(x,y):1;let q=opts.map?opts.map(x,y):i;
  q=Math.max(0,Math.min(N-1,q));
  for(let c=0;c<4;c++)b[p+c]=Math.round(normal[p+c]*(1-t)+source[q*4+c]*t);
 }
 layers[name]=b;
};
const smooth=(x,y,l,t,r,b,f=4)=>Math.max(0,Math.min(1,(x-l)/f,(r-x)/f,(y-t)/f,(b-y)/f));
const mouthWeight=(x,y)=>smooth(x,y,126,149,166,180,5);
const eyesWeight=(x,y)=>smooth(x,y,88,99,204,151,5);
for(const name of ['hair_back','face','body','nose','brows','glasses','hair_front','accessory'])paint(name,name);
paint('eyes_center','eyes');paint('mouth_closed','mouth');
// Exact original-expression cutouts: variants whose pixels already match the original at boundaries.
for(const [name,source] of Object.entries({eyes_closed:'blink',eyes_half:'sleepy',eyes_right:'thinking',eyes_happy:'blink',eyes_sad:'sad',eyes_angry:'angry',eyes_surprised:'surprised_talk',eyes_thinking:'thinking',eyes_wink:'wink'}))paint(name,'eyes',src[source]);
for(const [name,source] of Object.entries({brows_sad:'sad',brows_angry:'angry',brows_surprised:'surprised_talk',brows_thinking:'thinking'}))paint(name,'brows',src[source]);
for(const [name,source] of Object.entries({mouth_half:'sleepy',mouth_sad:'sad',mouth_sad_open:'sad_talk',mouth_angry:'angry',mouth_angry_open:'angry_talk',mouth_thinking:'thinking',mouth_thinking_open:'thinking_talk',mouth_surprised_open:'surprised_talk'}))paint(name,'mouth',src[source]);
// Old whole-image variations differ slightly in unrelated pixels. Only the mouth patch is used, feathering its boundary into unaltered skin.
for(const [name,source] of Object.entries({mouth_open:'normal_talk',mouth_happy:'happy',mouth_happy_open:'happy_talk',mouth_surprised:'surprised'}))paint(name,'mouth',src[source],{weight:mouthWeight});
// Left glance: mirror ONLY the interior of the two existing thinking eyes, not skin, hair or glasses.
// Feather back to the source before rim/eyelash, keep all other regions as in the existing right-glance sprite.
paint('eyes_left','eyes',src.thinking);
const l=layers.eyes_left;
for(const [x0,y0,x1,y1] of [[94,112,130,136],[159,106,194,131]]) {
 for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
  const i=y*W+x;if(labels[i]!=='eyes')continue;
  const t=smooth(x,y,x0,y0,x1,y1,1.5),sx=x0+x1-x,q=(y*W+sx)*4,p=i*4;
  for(let c=0;c<4;c++)l[p+c]=Math.round(l[p+c]*(1-t)+src.thinking[q+c]*t);
 }
}
// Optional blush, using the original happy sprite in a tiny cheek area; default remains off.
layers.cheeks=Buffer.alloc(N*4);
for(let y=147;y<=158;y++)for(let x=98;x<=193;x++){
 const d=Math.min(Math.hypot((x-113)/9,(y-152)/4),Math.hypot((x-179)/9,(y-150)/4));
 const i=y*W+x,p=i*4;if(d>=1||labels[i]!=='face'||normal[p+3]<255)continue;
 let t=(1-d)*.35;for(let c=0;c<3;c++)layers.cheeks[p+c]=Math.round(normal[p+c]*(1-t)+src.happy[p+c]*t);
 layers.cheeks[p+3]=255;
}
// Shared seams: underpaint 2px from the original, only on fully opaque pixels already covered
// by a later static layer. This preserves exact neutral composition and helps tiny motions.
const padded=['hair_back','face','body'];
for(const name of padded){const idx=order.indexOf(name),b=layers[name],original=Buffer.from(b);
 for(let y=1;y<H-1;y++)for(let x=1;x<W-1;x++){let i=y*W+x,p=i*4;if(b[p+3]||normal[p+3]!==255||order.indexOf(labels[i])<=idx)continue;
 let near=false;for(let dy=-2;dy<=2&&!near;dy++)for(let dx=-2;dx<=2;dx++){const xx=x+dx,yy=y+dy;if(xx>=0&&xx<W&&yy>=0&&yy<H&&original[(yy*W+xx)*4+3]===255){near=true;break;}}
 if(near)normal.copy(b,p,p,p+4);
 }}
for(const [name,b] of Object.entries(layers)){
 const p=spawnSync('magick',['-size',W+'x'+H,'-depth','8','rgba:-','-define','png:color-type=6','-define','png:compression-level=9','layers/'+name+'.png'],{input:b});if(p.status!==0)throw Error(name+': '+p.stderr);
}
const defaultOrder=['hair_back','face','body','nose','brows','eyes_center','mouth_closed','glasses','hair_front','accessory'];
function compose(names,path){
 const p=spawnSync('magick',[...names.map(n=>'layers/'+n+'.png'),'-background','none','-flatten','-depth','8','-define','png:color-type=6',path]);if(p.status!==0)throw Error(p.stderr);
}
compose(defaultOrder,'preview/neutral.png');
const variations=[
 ['closed','brows','eyes_closed','mouth_closed'],['half','brows','eyes_center','mouth_half'],['open','brows','eyes_center','mouth_open'],['left','brows','eyes_left','mouth_closed'],['right','brows','eyes_right','mouth_closed'],
 ['happy','brows','eyes_happy','mouth_happy'],['happy_open','brows','eyes_center','mouth_happy_open'],['sad','brows_sad','eyes_sad','mouth_sad'],['sad_open','brows_sad','eyes_sad','mouth_sad_open'],['angry','brows_angry','eyes_angry','mouth_angry'],['angry_open','brows_angry','eyes_angry','mouth_angry_open'],['surprised','brows_surprised','eyes_surprised','mouth_surprised'],['thinking','brows_thinking','eyes_thinking','mouth_thinking']
];
for(const [name,b,e,m]of variations)compose(['hair_back','face','body','nose',b,e,m,'glasses','hair_front','accessory'],'preview/'+name+'.png');
console.log('PNG layers',Object.keys(layers).length);
