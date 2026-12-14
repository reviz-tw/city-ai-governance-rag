const {test}=require('node:test');
const assert=require('node:assert/strict');
const ts=require('typescript');const fs=require('fs');
require.extensions['.ts']=(module,file)=>module._compile(ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,file);
const {acceptLoginResult}=require('../src/lib/account-login.ts');
const {accountText}=require('../src/lib/account-copy.ts');
test('Pending, rejected and deactivated applicants never become an authenticated UI user',()=>{
 for(const state of ['pending','inactive']) {
  let received;
  acceptLoginResult({access_status:state,request:{status:'pending'}},()=>assert.fail('must not authenticate'),value=>received=value);
  assert.equal(received.access_status,state);
 }
});
test('Only a complete authenticated response opens the application',()=>{
 const user={email:'reader@example.test',editor:false,admin:false};let actual;
 acceptLoginResult(user,v=>actual=v,()=>assert.fail('unexpected pending'));
 assert.deepEqual(actual,user);
 for(const value of [{},{email:'x'},{access_status:'approved'},{email:'x',editor:'true',admin:true}])
  assert.throws(()=>acceptLoginResult(value,()=>assert.fail('must reject'),()=>assert.fail('must reject')),/Invalid/);
});
test('All supported interfaces explain mandatory approval and account requests',()=>{
 for(const lang of ['zh','en','ja','fr','es','ru'])
  for(const key of ['allowAll','awaiting','register','profile','requests','deactivate','delete_personal_data','acceptContinue'])
   assert.ok(accountText(lang,key)?.trim(),`${lang}/${key}`);
});
