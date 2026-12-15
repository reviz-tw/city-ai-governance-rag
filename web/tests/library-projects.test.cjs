const test = require('node:test');
const assert = require('node:assert/strict');
const ts = require('typescript');
const source = require('node:fs').readFileSync('src/lib/library-projects.ts','utf8');
const lib = {};
new Function('exports',ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText)(lib);
const docs = [
  {title:'report',project:'地方稅',my_review:{},metadata:{source_path:'台中市（甲老師）/文件資料/稅務/report.pdf'}},
  {title:'訪談',project:'地方稅',metadata:{source_path:'台中市/甲老師/逐字稿/訪談.docx'}},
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
  assert.equal(group('臺中','pending').count,2);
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
