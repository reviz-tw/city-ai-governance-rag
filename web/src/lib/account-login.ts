/** Pending applications must never enter the authenticated application shell. */
export function acceptLoginResult(value:any, onLogin:(user:any)=>void, onAdmission:(state:any)=>void) {
  if(value?.access_status==='pending'||value?.access_status==='inactive') {
    onAdmission(value);
    return;
  }
  if(typeof value?.email!=='string'||typeof value?.editor!=='boolean'||typeof value?.admin!=='boolean') {
    throw new Error('Invalid sign-in response');
  }
  onLogin(value);
}
