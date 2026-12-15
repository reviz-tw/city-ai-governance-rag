const test = require('node:test');
const assert = require('node:assert/strict');
const ts = require('typescript');
const source = require('node:fs').readFileSync('src/lib/library-projects.ts','utf8');
const lib = {};
new Function('exports',ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText)(lib);
const docs = [{title:'report',project:'臺北市',my_review:{}},{title:'訪談',project:'臺北市'},{title:'筆記'}];
test('folders retain unassigned documents and combine project, title and review filters',()=>{
  const group=(q,r='all')=>lib.groupProjects(docs,q,r,'未分類');
  assert.deepEqual(group(''),[['臺北市',docs.slice(0,2)],['',[docs[2]]]]);
  assert.deepEqual(group('台北','pending'),[['臺北市',[docs[1]]]]);
  assert.deepEqual(group('REPORT','reviewed'),[['臺北市',[docs[0]]]]);
  assert.deepEqual(group('未分類'),[['',[docs[2]]]]);
  assert.deepEqual(group('訪談','reviewed'),[]);
});
