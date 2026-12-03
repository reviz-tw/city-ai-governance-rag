"""Read-only cloud evidence collection. No secrets, IAM writes or retention locks.

Run where gcloud is already authenticated, e.g. the project's Cloud Shell.
The report records observed settings; it never claims a restore drill occurred.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess


def run(args):
    command=['gcloud',*args,'--format=json']
    result=subprocess.run(command,capture_output=True,text=True)
    if result.returncode:
        return {'observed':False,'error':'gcloud read failed; inspect command locally','command':command}
    return {'observed':True,'value':json.loads(result.stdout)}


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--project',required=True)
    p.add_argument('--region',default='asia-east1')
    p.add_argument('--service',default='city-rag-backend-dev')
    p.add_argument('--sql-instance',required=True)
    p.add_argument('--archive-bucket')
    p.add_argument('--output',required=True,type=Path)
    a=p.parse_args()
    report={'collected_at':datetime.now(timezone.utc).isoformat(),'project':a.project,'service':a.service,'checks':{}}
    service=run(['run','services','describe',a.service,'--region',a.region,'--project',a.project])
    if service.get('observed'):
        value=service.pop('value')
        env=value.get('spec',{}).get('template',{}).get('spec',{}).get('containers',[{}])[0].get('env',[])
        visible={'REGISTRATION_OPEN','AUDIT_ARCHIVE_BUCKET','AUDIT_RETENTION_DAYS','TRANSLATION_DIAGNOSTIC_RETENTION_DAYS','AUTH_FAILURE_WINDOW_SECONDS','AUTH_FAILURE_ALERT_THRESHOLD'}
        service['value']={'status':value.get('status'), 'settings':{e['name']:e.get('value','secret-reference') for e in env if e.get('name') in visible}}
    report['checks']['service']=service
    sql=run(['sql','instances','describe',a.sql_instance,'--project',a.project])
    if sql.get('observed'):
        value=sql.pop('value');sql['value']={'region':value.get('region'),'state':value.get('state'),
            'backupConfiguration':value.get('settings',{}).get('backupConfiguration'),
            'availabilityType':value.get('settings',{}).get('availabilityType')}
    report['checks']['database_backup_settings']=sql
    report['checks']['backup_runs']=run(['sql','backups','list','--instance',a.sql_instance,'--project',a.project,'--limit','10'])
    report['checks']['cleanup_schedules']=run(['scheduler','jobs','list','--location',a.region,'--project',a.project,
        '--filter','httpTarget.uri~internal/cleanup'])
    # Scheduler results can contain Authorization/custom headers. Keep only nonsecret status fields.
    sched=report['checks']['cleanup_schedules']
    if sched.get('observed'):
        sched['value']=[{k:r.get(k) for k in ['name','schedule','timeZone','state','lastAttemptTime','status']} for r in sched['value']]
    if a.archive_bucket:
        report['checks']['archive']=run(['storage','buckets','describe','gs://'+a.archive_bucket,'--project',a.project])
    report['not_proven_by_this_report']=['Google interactive login and consent','backup restoration drill','TLS scan and penetration test','antimalware and firewall deployment','notification delivery','training and contractual acceptance']
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(a.output)

if __name__=='__main__':main()
