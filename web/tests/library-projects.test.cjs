const test = require('node:test');
const assert = require('node:assert/strict');
const ts = require('typescript');
const source = require('node:fs').readFileSync('src/lib/library-projects.ts','utf8');
const lib = {};
new Function('exports',ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText)(lib);
const indexed = {editable:true,index_status:'indexed',published_version:1};
const docs = [
  {...indexed,title:'report',project:'地方稅',my_review:{version:1},metadata:{source_path:'台中市（甲老師）/文件資料/稅務/report.pdf'}},
  {...indexed,title:'訪談',project:'地方稅',metadata:{source_path:'台中市/甲老師/逐字稿/訪談.docx'}},
  {title:'筆記'},
  {title:'報告',metadata:{source_path:'台南市/逐字稿/報告.docx'}},
  {title:'無路徑',metadata:{city:'臺中市'}},
];
const group=(q,r='all',items=docs)=>lib.libraryTree(items,q,r,'未分類','其他來源');
test('Drive paths retain subfolders and ignore teacher labels, independent of project edits',()=>{
  const {roots,count,keys}=group('');
  assert.equal(count,5);
  assert.equal(roots.get('台中市').count,3);
  assert.ok(keys.includes('/台中市/文件資料/稅務'));
  assert.ok(keys.includes('/台中市/其他來源'));
  assert.ok(!keys.join('').includes('老師'));
  assert.equal(roots.get('其他來源').items[0],docs[2]);
  assert.deepEqual(group('', 'all', docs.map(d=>({...d,project:'變更'}))).keys,keys);
});
test('folder, project, title and review filters compose',()=>{
  assert.equal(group('臺中','pending').count,1);
  assert.equal(group('REPORT','reviewed').count,1);
  assert.equal(group('逐字稿').roots.size,2);
  assert.equal(group('地方稅','pending').count,1);
  assert.equal(group('訪談','reviewed').count,0);
});
test('multiple Drive paths share the original and count only once per parent',()=>{
  const tree=group('', 'all',[{title:'a',metadata:{source_path:'台中市/A/a.pdf',
    drive_locations:[{source_path:'台中市/A/b.pdf'},{source_path:'台中市/B/a.pdf'}]}}]);
  const city=tree.roots.get('台中市');
  assert.equal(city.count,1);
  assert.equal(tree.count,1);
  assert.equal(city.children.size,2);
  assert.equal(city.children.get('A').items.length,1);
});
test('database folders take precedence over imported source paths',()=>{
  const tree=group('','all',[{...docs[0],folder_paths:[['調整','甲'],['調整','乙']]}]);
  assert.deepEqual(tree.keys,['/調整','/調整/甲','/調整/乙']);
  assert.equal(tree.count,1);
});
test('personal review filter applies only to the current editable indexed version',()=>{
  const current={...indexed,title:'current',my_review:{version:1}};
  const stale={...current,title:'stale',published_version:2};
  const items=[current,stale,{...current,editable:false},{...current,index_status:'pending'},
    {...current,index_status:'failed'},{...current,published_version:0}];
  assert.equal(group('','all',items).count,6);
  assert.deepEqual(group('','pending',items).roots.get('其他來源').items,[stale]);
  assert.deepEqual(group('','reviewed',items).roots.get('其他來源').items,[current]);
});
